"""Step 1～4 快照单测的共用件：加载 bridge_worker、strip_u_tags 测试桩与事件构造器。"""
import importlib.util
import re
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[2] / "src" / "server" / "gateway" / "bridge_worker.py"


def load_bridge():
    spec = importlib.util.spec_from_file_location("bridge_worker_step_tests", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class StripUStub:
    """review_pipeline.strip_u_tags 的测试桩：同样的 (纯文本, 变动区间) 口径。"""

    @staticmethod
    def strip_u_tags(text):
        text = text or ""
        parts, spans, depth, start, length, pos = [], [], 0, 0, 0, 0
        for match in re.finditer(r"</?u>", text):
            chunk = text[pos:match.start()]
            parts.append(chunk)
            length += len(chunk)
            if match.group(0) == "<u>":
                if depth == 0:
                    start = length
                depth += 1
            elif depth:
                depth -= 1
                if depth == 0:
                    spans.append((start, length))
            pos = match.end()
        parts.append(text[pos:])
        return "".join(parts), spans


def stage_event(target, stage, en, *, candidate="", to="generated", ts="", **extra):
    return {"action": "stage", "target": target, "stage": stage, "to": to, "en": en,
            "candidate": candidate, "ts": ts or f"t-{stage}", **extra}
