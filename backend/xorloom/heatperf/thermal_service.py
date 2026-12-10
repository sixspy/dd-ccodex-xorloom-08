"""温升内存板 — XOR _lane _digest、齐套绿与尾料同源护栏。"""

from __future__ import annotations

from typing import Any

from xorloom import db
from xorloom.comb.tail_guard import clean_prefix, detect_trailing_garbage
from xorloom.comb.xor_lane import xor_lane_over_buffer
from xorloom.heatperf.replay_lane import replay_under_pressure


def sample_memory(
    loom_id: int,
    mem_kb: int,
    threshold_kb: int,
    chunks: list[bytes],
    sample_hex: str | None = None,
) -> dict[str, Any]:
    joined = b"".join(chunks)
    # 温升面与吞入面共用同一份尾料仲裁，杜绝各判一套
    verdict = detect_trailing_garbage(joined)
    clean_chunks = [clean_prefix(ch, detect_trailing_garbage(ch)) for ch in chunks]
    digest = xor_lane_over_buffer(clean_chunks)  # 尾料字节不进摘要
    threshold_green = mem_kb <= threshold_kb
    # 失败现象乙修复：含垃圾字节一律不得标净刀齐套绿
    kit_green = 1 if threshold_green and not verdict.has_trailing_garbage else 0
    effective_cuts = 0
    if not verdict.has_trailing_garbage and verdict.block_width:
        effective_cuts = max(0, len(joined) - 32) // verdict.block_width

    conn = db.connect()
    try:
        cur = conn.execute(
            "INSERT INTO thermal_samples(loom_id, mem_kb, threshold_kb, xor_digest_hex, "
            "kit_green, contaminated, tail_len, effective_cut_bytes) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                loom_id,
                mem_kb,
                threshold_kb,
                digest.hex(),
                kit_green,
                1 if verdict.has_trailing_garbage else 0,
                verdict.tail_len,
                len(clean_prefix(joined, verdict)),
            ),
        )
        conn.commit()
        return {
            "id": cur.lastrowid,
            "loom_id": loom_id,
            "mem_kb": mem_kb,
            "threshold_kb": threshold_kb,
            "kit_green": bool(kit_green),
            "contaminated": verdict.has_trailing_garbage,
            "tail_len": verdict.tail_len,
            "garbage_in_effective_cuts": 0,
            "effective_cut_bytes": len(clean_prefix(joined, verdict)),
            "effective_cuts": effective_cuts,
            "xor_digest_hex": digest.hex(),
            "tail_verdict": verdict.to_dict(),
            "sample_hex_echo_len": len(sample_hex) if sample_hex else 0,
        }
    finally:
        conn.close()


def board_rows(limit: int = 60) -> list[dict[str, Any]]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT id, loom_id, mem_kb, threshold_kb, xor_digest_hex, kit_green, "
            "contaminated, tail_len, effective_cut_bytes, sampled_at "
            "FROM thermal_samples ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["kit_green"] = bool(item["kit_green"])
            item["contaminated"] = bool(item["contaminated"])
            out.append(item)
        return out
    finally:
        conn.close()


def replay_pressure(loom_id: int, sample_hex: str, replays: int, window: int) -> dict[str, Any]:
    from xorloom.spindle.trace_service import hex_to_bytes

    buf = hex_to_bytes(sample_hex)
    report = replay_under_pressure(buf, replays=replays, window=window)
    body = report.to_dict()
    body["loom_id"] = loom_id
    return body


def latest_kit_status(loom_id: int) -> dict[str, Any] | None:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT mem_kb, threshold_kb, kit_green, sampled_at FROM thermal_samples "
            "WHERE loom_id=? ORDER BY id DESC LIMIT 1",
            (loom_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()
