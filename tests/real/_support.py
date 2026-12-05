"""真实流水线集成测试的共享常量与辅助函数（不含假引擎）。

所有装配/落稿都走 src/server/gateway/bridge_worker.py 与真实流水线
3-基础设施/.venv 的公开函数；这里只做复制、指纹与路径归一化。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

REAL_ENV = "WORKBENCH_REAL_PIPELINE"
PIPELINE_VERSION = "V0.3.3"
TEST_CONTAINER = "6-测试和对比"
PRODUCTION_CONTAINER = "7-成果输出"

DEFAULT_PIPELINE_ROOT = Path(
    "/Users/fenix-macmini/Documents/VSCode/4-Paperwork/1-批量文字编辑和翻译/"
    "20260623-英文翻译第1—4卷/translation-workflow-20260623"
)

# 真实批次（相对流水线根）：两轨装配样本、等价性样本与 canonical 台账。
KUAILE_TEST_BATCH = f"{TEST_CONTAINER}/20261120-快乐之源-全书测试"
FOFA_BATCH = f"{PRODUCTION_CONTAINER}/20261113-佛法生活-正式"
KUAILE_EQ_BATCH = f"{PRODUCTION_CONTAINER}/20261115-快乐之源-卷三卷四"
KUAILE_LEDGER = "4-中间处理-md-files/快乐之源/ledger"
KUAILE_SLUG = "kuaile"
LEDGER_EVENTS_NAME = "kuaile.events.jsonl"

BLOCK_FIELDS = frozenset({
    "id", "source_id", "seq", "kind", "cn", "en_step3", "en", "en_spans",
    "cn_sentences", "en_sentences", "groups", "align_status", "align_reason",
    "origin_page", "fingerprint", "output_version", "opinions", "steps",
})
OPINION_FIELDS = frozenset({
    "id", "block_id", "sent_no", "e_id", "code", "layer", "severity", "reason",
    "note", "problem_span", "before", "after", "apply_result",
    "requires_explicit", "patch_rejected",
})
GROUP_FIELDS = frozenset({"cn_ids", "en_ids", "cn_text", "en_text", "step3_en_text",
                           "status", "ratio"})
UNIT_FIELDS = frozenset({
    "unit_id", "volume", "name", "label", "candidate", "structure_revision",
    "step4_path", "step3_path", "review_json", "cert_sha256", "step4_sha256",
    "ledger_events_sha256", "human_review", "output_version", "title",
    "available_steps", "step_notes", "step_sources",
})
SOURCE_FIELDS = frozenset({"sha256", "paragraphs", "current_sha256"})

# 追加事件/折叠记录里天然只差 eid/ts 的键；路径另按副本根归一化。
RECORD_DROP_KEYS = frozenset({"eid", "ts", "at", "last_verify_eid"})

_FOLD_PROGRAM = r"""
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import ledger_status as st
snap = st.fold_events(Path(sys.argv[2]), structure_revision=int(sys.argv[4]))
prefix = sys.argv[3]
out = {
    "blocks": {k: v for k, v in (snap.get("blocks") or {}).items() if k.startswith(prefix)},
    "units": {k: v for k, v in (snap.get("units") or {}).items() if k.startswith(prefix)},
}
sys.stdout.write("\n" + json.dumps(out, ensure_ascii=False) + "\n")
"""


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_manifest(root: str | Path) -> dict[str, str]:
    """目录下每个普通文件的相对路径 → SHA-256（用于生产数据只读断言）。"""
    root = Path(root)
    out: dict[str, str] = {}
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        out[path.relative_to(root).as_posix()] = sha256_file(path)
    return out


def manifest_diff(before: dict[str, str], after: dict[str, str]) -> dict[str, tuple]:
    changed: dict[str, tuple] = {}
    for name in sorted(set(before) | set(after)):
        if before.get(name) != after.get(name):
            changed[name] = (before.get(name), after.get(name))
    return changed


def count_lines(path: str | Path) -> int:
    """原始行数（与 append 事件的切分口径一致）。"""
    return len(Path(path).read_text(encoding="utf-8").splitlines())


def copy_real_batch(source: str | Path, destination: str | Path,
                    original_root: str | Path) -> Path:
    """整批复制，并把 *.alignment.json 里的绝对路径从原批次根改写到副本根。

    manual_revision._prior_certificate 要求 prior["upstream"] 与副本内
    step3 的 resolve() 完全一致，因此必须改写（副本根取 resolve() 后的路径）。
    """
    source, destination = Path(source), Path(destination)
    origin = str(Path(original_root).resolve())
    target = str(destination.resolve())
    assert origin != target
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)
    certs = list(destination.rglob("*.alignment.json"))
    assert certs, f"副本内没有任何证书：{destination}"
    rewritten = 0
    for cert in certs:
        text = cert.read_text(encoding="utf-8")
        if origin not in text:
            continue
        updated = text.replace(origin, target)
        json.loads(updated)  # 改写后仍须是合法 JSON
        cert.write_text(updated, encoding="utf-8")
        rewritten += 1
    assert rewritten == len(certs), (
        f"只有 {rewritten}/{len(certs)} 份证书引用了原批次根 {origin}；"
        "复制批次后必须逐份改写 upstream/certified_at"
    )
    leftovers = [p.name for p in certs if origin in p.read_text(encoding="utf-8")]
    assert not leftovers, f"证书仍残留原批次根：{leftovers[:5]}"
    return destination


def copy_ledger(source: str | Path, destination: str | Path) -> Path:
    """把 canonical 台账复制到副本 .ledger（测试模式隔离台账）。"""
    source, destination = Path(source), Path(destination)
    assert source.is_dir(), f"canonical 台账不存在：{source}"
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)
    return destination


def ledger_events_path(batch_root: str | Path) -> Path:
    return Path(batch_root) / ".ledger" / LEDGER_EVENTS_NAME


def assemble(gateway, *, book: str, output_root: str | Path, volume: str, unit: str,
             mode: str, batch_date: str) -> dict:
    """直接走 bridge_worker 的 assemble（真实装配，不经假引擎）。"""
    return gateway.bridge("assemble", {
        "book": book,
        "output_root": str(output_root),
        "volume": volume,
        "unit": unit,
        "mode": mode,
        "batch_date": batch_date,
    }, timeout=300)


def install_services(settings) -> dict:
    """按真实 Settings 装配工作台服务（重置进程内单例，不替换 run_manual）。"""
    from tests.conftest import _reset_singletons

    from server.db import Repository, get_database
    from server.gateway.runner import EngineGateway
    from server.services.editing import EditingService
    from server.services.jobs import JobService
    from server.services.preflight import PreflightService
    from server.services.workspaces import WorkspaceService

    _reset_singletons(settings)
    settings.ensure_runtime_dirs()
    get_database().initialize()
    gateway = EngineGateway(settings)
    repo = Repository(get_database())
    workspaces = WorkspaceService(settings=settings, gateway=gateway, repo=repo)
    editing = EditingService(workspaces=workspaces, repo=repo)
    preflight = PreflightService(workspaces=workspaces, repo=repo, gateway=gateway)
    jobs = JobService(repo=repo, gateway=gateway, workspaces=workspaces,
                      preflight=preflight, settings=settings)
    jobs.recover_on_startup()
    return {
        "settings": settings, "gateway": gateway, "repo": repo,
        "workspaces": workspaces, "editing": editing,
        "preflight": preflight, "jobs": jobs,
    }


def wait_job(jobs, job_id: str, *, timeout: float = 900.0, interval: float = 0.4):
    import time

    deadline = time.time() + timeout
    job = jobs.get(job_id)
    while time.time() < deadline:
        job = jobs.get(job_id)
        if job.status in {"succeeded", "failed", "interrupted"}:
            return job
        time.sleep(interval)
    raise AssertionError(f"落稿作业 {job_id} 在 {timeout}s 内未结束：{job.status}")


def normalize_paths(value, root: str | Path):
    """把字符串里的副本根替换成 <COPY>，其余结构原样保留（用于证书比对）。"""
    root_text = str(Path(root).resolve())

    def walk(item):
        if isinstance(item, dict):
            return {key: walk(sub) for key, sub in sorted(item.items())}
        if isinstance(item, list):
            return [walk(sub) for sub in item]
        if isinstance(item, str):
            return item.replace(root_text, "<COPY>")
        return item

    return walk(value)


def normalize_records(value, root: str | Path, *, drop=RECORD_DROP_KEYS):
    """去掉事件 id/时间戳并归一化路径，保留 step4/human_review 的实质内容。"""
    root_text = str(Path(root).resolve())

    def walk(item):
        if isinstance(item, dict):
            return {key: walk(sub) for key, sub in sorted(item.items())
                    if key not in drop}
        if isinstance(item, list):
            return [walk(sub) for sub in item]
        if isinstance(item, str):
            return item.replace(root_text, "<COPY>")
        return item

    return walk(value)


def fold_ledger_records(python: str | Path, src_dir: str | Path,
                        events_path: str | Path, prefix: str, *,
                        revision: int = 2) -> dict:
    """用流水线 ledger_status.fold_events 折叠台账，取某单元的块/单元记录。"""
    proc = subprocess.run(
        [str(python), "-c", _FOLD_PROGRAM, str(src_dir), str(events_path),
         prefix, str(revision)],
        cwd=str(src_dir), capture_output=True, text=True, timeout=300, check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"台账 fold 失败（exit={proc.returncode}）：{(proc.stderr or proc.stdout)[-2000:]}"
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
    if not lines:
        raise AssertionError(f"台账 fold 无 JSON 输出：{proc.stdout[-1000:]}{proc.stderr[-1000:]}")
    return json.loads(lines[-1])
