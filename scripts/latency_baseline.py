#!/usr/bin/env python3
"""冷启动与往返延迟基线（WBS 3.9）。

只读：扫描真实批次、装配单元、跑一次本地质检；不调用任何写 CLI，不写批次、
不写台账。仅工作台自己的装配缓存会落在 runtime/cache/（可用 --no-cache 关闭写入）。

指标与设计预算（design/plans/glm5.4 第 9.4 节）：
  1. 引擎 doctor 冷启动（桥接子进程 + 模块导入）   ≤ 3000 ms
  2. 书目清单桥接冷启动                             ≤ 3000 ms
  3. 单元首次装配（桥接冷启动，不走缓存）           ≤ 3000 ms
  4. 单元再次装配（SHA-256 缓存命中）               ≤ 300 ms
  5. 单元完整模型（缓存命中 + 四维状态投影）        ≤ 300 ms
  6. 本地质检往返（不含 500ms 前端防抖）            ≤ 100 ms

用法：
  python3 scripts/latency_baseline.py
  python3 scripts/latency_baseline.py --json
  python3 scripts/latency_baseline.py --unit "卷一/章一" --no-cache
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def _ms(seconds: float) -> float:
    return round(seconds * 1000.0, 1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="冷启动与往返延迟基线（只读）")
    parser.add_argument("--unit", default="", help="指定单元 ID（如 卷一/章一）；默认取第一个")
    parser.add_argument("--workspace", default="", help="指定批次 ID；默认取第一个可读批次")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--no-cache", action="store_true",
                        help="不写工作台装配缓存（会多跑一次桥接）")
    args = parser.parse_args(argv)

    from server.config import get_settings
    from server.gateway.runner import get_gateway
    from server.services.qc import get_qc_service
    from server.services.workspaces import WorkspaceService

    settings = get_settings()
    if not settings.pipeline_available:
        print(f"流水线不可用：{settings.pipeline_root}", file=sys.stderr)
        return 2

    gateway = get_gateway()
    service = WorkspaceService(settings=settings, gateway=gateway)
    rows: list[dict] = []

    def measure(name: str, target_ms: float, fn):
        started = time.perf_counter()
        value = fn()
        elapsed = _ms(time.perf_counter() - started)
        rows.append({"metric": name, "value_ms": elapsed, "target_ms": target_ms,
                     "ok": elapsed <= target_ms})
        return value

    try:
        status = measure("engine.doctor（桥接冷启动）", 3000.0,
                         lambda: gateway.doctor(force=True))
        books = measure("engine.books（桥接冷启动）", 3000.0,
                        lambda: gateway.bridge("books", {}, timeout=120))
        batches = service.scanner.scan(force=True)
        if args.workspace:
            batches = [b for b in batches if b.id == args.workspace]
        batch = next((b for b in batches if b.units), None)
        if batch is None:
            print("没有可读批次；请先确认 pipeline_root 与 output_roots", file=sys.stderr)
            return 2
        units = [u for u in batch.units if not args.unit or u.unit_id == args.unit]
        if not units:
            print(f"批次 {batch.id} 中没有单元 {args.unit!r}", file=sys.stderr)
            return 2
        ref = units[0]

        data = measure("unit.assemble（首次，冷桥接）", 3000.0,
                       lambda: service.assemble(ref, use_cache=False))
        if not args.no_cache:
            service.assemble(ref, use_cache=True)  # 写入缓存但不计入指标
        cached = measure("unit.assemble（缓存命中）", 300.0,
                         lambda: service.assemble(ref, use_cache=True))
        model = measure("unit.model（缓存 + 状态投影）", 300.0,
                        lambda: service.unit(batch.id, ref.unit_id, use_cache=True))

        first_block = model.blocks[0] if model.blocks else None
        qc_cold_ms = None
        if first_block is not None:
            qc = get_qc_service()
            qc_started = time.perf_counter()
            qc.check(first_block.en, cn=first_block.cn, block_id=first_block.id)  # 预热术语桥接
            qc_cold_ms = _ms(time.perf_counter() - qc_started)
            warm = measure("qc.roundtrip（本地质检）", 100.0,
                           lambda: qc.check(first_block.en, cn=first_block.cn,
                                            block_id=first_block.id))
        else:
            warm = None

        payload_kb = round(len(json.dumps(data, ensure_ascii=False).encode("utf-8")) / 1024, 1)
        result = {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "pipeline_root": str(settings.pipeline_root),
            "engine": status.to_dict(),
            "workspace": {"id": batch.id, "book": batch.book_name,
                          "batch_kind": batch.batch_kind, "units": len(batch.units)},
            "unit": {"id": ref.unit_id, "blocks": len(model.blocks),
                     "payload_kb": payload_kb},
            "bridges": {"books": len(books.get("books") or [])},
            "metrics": rows,
            "qc": (warm.model_dump() if warm is not None else None),
            "qc_cold_ms": qc_cold_ms,
            "verdict": ("ok" if all(row["ok"] for row in rows) else "over_budget"),
        }
    except Exception as exc:  # noqa: BLE001
        print(f"延迟基线失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["verdict"] == "ok" else 1

    print("冷启动与往返延迟基线（本机只读实测）")
    print(f"生成时间：{result['generated_at']}")
    print(f"流水线：{result['pipeline_root']}（{result['engine'].get('version') or '—'}）")
    print(f"批次：{result['workspace']['book']} · {result['workspace']['id']}"
          f"（{result['workspace']['batch_kind']}，{result['workspace']['units']} 单元）")
    print(f"单元：{result['unit']['id']}（{result['unit']['blocks']} 块，"
          f"接口载荷 {result['unit']['payload_kb']} KB）")
    print()
    print(f"{'指标':<36}{'实测':>10}{'预算':>10}{'结论':>8}")
    print("-" * 66)
    for row in rows:
        print(f"{row['metric']:<36}{row['value_ms']:>9.1f}ms"
              f"{row['target_ms']:>8.0f}ms{('通过' if row['ok'] else '超标'):>8}")
    print()
    if result["qc"]:
        print(f"质检：错误 {result['qc']['error_count']} / 警告 {result['qc']['warn_count']}，"
              f"服务端耗时 {result['qc']['elapsed_ms']} ms（前端另有 500ms 防抖；"
              f"首次含术语桥接 {result['qc_cold_ms']} ms）")
    print(f"结论：{'全部在预算内，暂不需要常驻 bridge worker' if result['verdict'] == 'ok' else '存在超标项，需评估常驻 worker'}")
    return 0 if result["verdict"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())