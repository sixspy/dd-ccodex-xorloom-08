"""正式切削册 — 默认只读晋升占位。"""

from __future__ import annotations

import json
from typing import Any

from xorloom import db


def list_formal_books(limit: int = 40) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, trace_id, book_no, version, status, promoted_at FROM formal_cuts ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def propose_book(trace_id: int, book_no: str, version: int) -> dict[str, Any]:
    """晋升正式册入口 — 路径甲：含尾料的迹零正式刀，母仓仅落净刀草稿。"""
    conn = db.connect()
    try:
        trace = conn.execute(
            "SELECT id, preview_ok, summary_json FROM cut_traces WHERE id=?", (trace_id,)
        ).fetchone()
        if not trace:
            return {"ok": False, "error": "trace_missing"}
        # 同源复核：即便有含尾迹混入，正式册也拒绝吞刀
        summary = json.loads(trace["summary_json"]) if trace["summary_json"] else {}
        if summary.get("trailing_garbage_len", 0) > 0:
            return {
                "ok": False,
                "error": "trailing_garbage_rejected",
                "status": "rejected",
                "path": "A",
            }
        if not trace["preview_ok"]:
            return {"ok": False, "error": "preview_not_green", "status": "pending"}
        cur = conn.execute(
            "INSERT INTO formal_cuts(trace_id, book_no, version, status) VALUES (?,?,?, 'draft')",
            (trace_id, book_no, version),
        )
        conn.commit()
        return {"ok": True, "formal_id": cur.lastrowid, "status": "draft"}
    finally:
        conn.close()


def book_with_trace(formal_id: int) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT f.id, f.trace_id, f.book_no, f.version, f.status, f.promoted_at, t.summary_json "
            "FROM formal_cuts f LEFT JOIN cut_traces t ON t.id=f.trace_id WHERE f.id=?",
            (formal_id,),
        ).fetchone()
        if not row:
            return None
        data = dict(row)
        if row["summary_json"]:
            data["trace_summary"] = json.loads(row["summary_json"])
        data.pop("summary_json", None)
        return data
    finally:
        conn.close()