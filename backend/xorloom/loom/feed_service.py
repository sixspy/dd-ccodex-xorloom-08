"""梳状块投喂服务 — 路径甲：尾随垃圾在任何落库之前硬拒。"""

from __future__ import annotations

from typing import Any

from xorloom.comb.parser import parse_comb_buffer
from xorloom.comb.tail_guard import detect_trailing_garbage
from xorloom.loom.ingest_gate import TrailingGarbageRejected, ingest_gate
from xorloom.scrap.box_service import box_scrap
from xorloom.spindle.trace_service import build_trace_from_feed, hex_to_bytes, store_feed


def ingest_hex_label(label: str, raw_hex: str, loom_id: int | None = None) -> dict[str, Any]:
    raw = hex_to_bytes(raw_hex)
    effective_loom = loom_id if loom_id is not None else 0

    # 吞入面争用仲裁：同一缓冲同一时刻只有一台织机过闸
    lock, gate = ingest_gate.acquire(raw, effective_loom)
    try:
        # 尾料识别面唯一仲裁 —— 落在 store_feed 之前，保证四面零增
        verdict = detect_trailing_garbage(raw)
        if verdict.has_trailing_garbage:
            raise TrailingGarbageRejected(
                verdict,
                contention=gate.contention,
                loom_id=effective_loom,
            )

        feed_id = store_feed(label, raw)
        parsed = parse_comb_buffer(raw)
        other_reasons = [r for r in parsed.scrap_reasons if r != "trailing_garbage"]
        if other_reasons:
            for reason in set(other_reasons):
                box_scrap(feed_id, reason, detail=label)
        trace = build_trace_from_feed(feed_id)
        return {
            "feed_id": feed_id,
            "bytes": len(raw),
            "parse_ok": parsed.ok,
            "scrap_reasons": parsed.scrap_reasons,
            "trace": trace,
            "loom_id": effective_loom,
            "contention": gate.contention,
        }
    finally:
        ingest_gate.release(lock, raw, effective_loom)


def list_feeds(limit: int = 40) -> list[dict[str, Any]]:
    from xorloom import db

    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, label, byte_len, created_at FROM comb_feeds ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
