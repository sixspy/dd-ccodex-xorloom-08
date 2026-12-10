"""第 8 刀：合法块后尾随垃圾 — 路径甲「禁吞」。

run 端点对样例流执行 tail_guard 唯一仲裁：
- 含尾料：返回 rejected，formal_mutated=False，不落任何业务表；
  cut_runs 仅留审计行（status=rejected），不属于正式切削。
- 净流：返回 clean，同样不写正式册（母仓行为：cut run 一律 pending/审计）。
diagnose_buffer 保留离线诊断钩契约（pending_only=True）。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from xorloom import db
from xorloom.comb.tail_guard import TAIL_GUARD_PATH, detect_trailing_garbage
from xorloom.cut_registry import cut_meta
from xorloom.spindle.trace_service import hex_to_bytes

router = APIRouter(tags=["cuts"])


class CutPayload(BaseModel):
    sample_hex: str | None = Field(default=None, description="可选样例十六进制流")
    note: str | None = None
    loom_id: int | None = None
    buffer_cap: int | None = None


def _record(cut_no: int, payload: dict | None, status: str) -> int:
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO cut_runs(cut_no, payload_json, status) VALUES (?,?,?)",
            (cut_no, json.dumps(payload or {}, ensure_ascii=False), status),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


@router.get("/api/cuts/08/info")
def cut_info() -> dict[str, Any]:
    meta = cut_meta(8)
    return {
        "cut": meta,
        "status": "active",
        "path": TAIL_GUARD_PATH,
        "writes_formal": False,
        "hint": "路径甲：尾随垃圾在落库前硬拒，切削迹/废块匣/正式册零增",
    }


@router.post("/api/cuts/08/run")
def cut_run(body: CutPayload) -> dict[str, Any]:
    meta = cut_meta(8) or {}
    payload = body.model_dump()
    if not body.sample_hex:
        run_id = _record(8, payload, "pending")
        return {
            "status": "pending",
            "run_id": run_id,
            "cut_no": 8,
            "code": meta.get("code"),
            "title": meta.get("title"),
            "formal_mutated": False,
            "path": TAIL_GUARD_PATH,
        }

    buf = hex_to_bytes(body.sample_hex)
    verdict = detect_trailing_garbage(buf)
    if verdict.has_trailing_garbage:
        run_id = _record(8, payload, "rejected")
        return {
            "status": "rejected",
            "run_id": run_id,
            "cut_no": 8,
            "code": meta.get("code"),
            "title": meta.get("title"),
            "formal_mutated": False,
            "path": TAIL_GUARD_PATH,
            "rejected_writes": {
                "comb_feeds": 0,
                "cut_traces": 0,
                "scrap_blocks": 0,
                "formal_cuts": 0,
            },
            "tail_verdict": verdict.to_dict(),
            "hint": "尾随垃圾禁吞：四面零增，尾料未入废块匣（路径甲不混用乙路径）",
        }

    run_id = _record(8, payload, "clean")
    return {
        "status": "clean",
        "run_id": run_id,
        "cut_no": 8,
        "code": meta.get("code"),
        "title": meta.get("title"),
        "formal_mutated": False,
        "path": TAIL_GUARD_PATH,
        "tail_verdict": verdict.to_dict(),
    }


def diagnose_buffer(buf: bytes) -> dict[str, Any]:
    """供单元测试与沙箱调用的离线诊断钩 — 直接走唯一仲裁。"""
    verdict = detect_trailing_garbage(buf)
    return {
        "cut_no": 8,
        "code": "trailing_garbage",
        "byte_len": len(buf),
        "pending_only": True,
        "path": TAIL_GUARD_PATH,
        "tail_verdict": verdict.to_dict(),
    }
