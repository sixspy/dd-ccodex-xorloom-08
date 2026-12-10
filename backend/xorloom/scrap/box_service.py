"""废块匣 — 解析失败与刀口废块归档。"""

from __future__ import annotations

from typing import Any

from xorloom import db
from xorloom.comb.constants import SCRAP_REASON_LABELS
from xorloom.comb.tail_guard import TAIL_GUARD_PATH
from xorloom.loom.ingest_gate import TailGuardViolation


def box_scrap(feed_id: int | None, reason_code: str, detail: str | None = None) -> int:
    # 路径甲硬护栏：尾料只能在入口拒写，禁止走乙路径把垃圾收纳进废块匣
    if reason_code == "trailing_garbage" and TAIL_GUARD_PATH == "A":
        raise TailGuardViolation(
            "path A forbids boxing trailing_garbage; reject at ingest instead"
        )
    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO scrap_blocks(feed_id, reason_code, detail) VALUES (?,?,?)",
            (feed_id, reason_code, detail),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def list_scrap(limit: int = 80) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, feed_id, reason_code, detail, boxed_at FROM scrap_blocks ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["reason_label"] = SCRAP_REASON_LABELS.get(r["reason_code"], r["reason_code"])
            out.append(item)
        return out
    finally:
        conn.close()


def scrap_stats() -> dict[str, int]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT reason_code, COUNT(*) AS cnt FROM scrap_blocks GROUP BY reason_code"
        ).fetchall()
        return {r["reason_code"]: r["cnt"] for r in rows}
    finally:
        conn.close()