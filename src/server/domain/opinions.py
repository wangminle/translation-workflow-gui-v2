"""意见与审校证据指纹：落稿不能作废裁决，重新评审必须让旧裁决失效。"""
from __future__ import annotations

import json
from pathlib import Path

from ..util import sha256_file, sha256_text


def opinion_evidence_version(review_json: str) -> str:
    if not review_json:
        return ""
    path = Path(review_json)
    return sha256_file(path) if path.is_file() else ""


def opinion_fingerprint(op, evidence_version: str = "") -> str:
    payload = {
        "id": op.id,
        "code": op.code,
        "severity": op.severity,
        "reason": op.reason,
        "note": op.note,
        "problem_span": op.problem_span,
        "before": op.before,
        "after": op.after,
        "apply_result": op.apply_result,
        "sent_no": op.sent_no,
        "evidence_version": evidence_version or "",
    }
    return sha256_text(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                  separators=(",", ":")))