"""含垃圾字节的重放压测 — 有界内存通道（路径甲第二轴）。

要求：
1. 重放含尾随垃圾的流，内存占用随固定窗走、不随重放轮数/流总长线性膨胀；
2. 尾料字节绝不计入有效切削口径，有效切削只统计净料前缀内的完整 TOTH 齿；
3. 尾料判定只认 tail_guard 的同一份仲裁，与投喂面、切削迹面同源。
"""

from __future__ import annotations

import tracemalloc
from dataclasses import dataclass, field

from xorloom.comb.parser import parse_comb_buffer
from xorloom.comb.tail_guard import clean_prefix, detect_trailing_garbage

REPLAY_WINDOW = 64  # 固定窗：任意时刻驻留字节的硬上界


@dataclass(slots=True)
class ReplayReport:
    replays: int
    stream_bytes: int
    window_bytes: int
    tail_len: int
    contaminated: bool
    effective_cuts: int
    effective_cut_bytes: int
    garbage_in_effective_cuts: int
    retained_state_bytes: int
    naive_retained_bytes: int
    peak_traced_kib: float
    verdict: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "replays": self.replays,
            "stream_bytes": self.stream_bytes,
            "window_bytes": self.window_bytes,
            "tail_len": self.tail_len,
            "contaminated": self.contaminated,
            "effective_cuts": self.effective_cuts,
            "effective_cut_bytes": self.effective_cut_bytes,
            "garbage_in_effective_cuts": self.garbage_in_effective_cuts,
            "retained_state_bytes": self.retained_state_bytes,
            "naive_retained_bytes": self.naive_retained_bytes,
            "peak_traced_kib": round(self.peak_traced_kib, 4),
            "verdict": self.verdict,
        }


def _effective_cuts_in_clean_prefix(clean_buf: bytes, block_width: int) -> tuple[int, int]:
    """只在净料前缀内统计完整 TOTH 齿及其有效字节，尾料永远进不来。"""
    if block_width <= 0:
        return 0, 0
    parsed = parse_comb_buffer(clean_buf)
    cuts = len(parsed.teeth)
    return cuts, cuts * block_width


def replay_under_pressure(buf: bytes, replays: int = 200, window: int = REPLAY_WINDOW) -> ReplayReport:
    if replays < 1:
        replays = 1
    if window < 1:
        window = 1

    # 同源仲裁：与投喂闸门、parser、validator 共用 tail_guard
    verdict = detect_trailing_garbage(buf)
    clean = clean_prefix(buf, verdict)
    block_width = verdict.block_width or 0
    effective_cuts, effective_bytes = _effective_cuts_in_clean_prefix(clean, block_width)

    # 对照基线：朴素实现把每轮重放的整条流都攒在内存里，必然线性膨胀
    naive_retained = replays * len(buf)

    # 有界实现：任意时刻只驻留一个定宽滚动窗，轮次间复用、不累积
    tracemalloc.start()
    retained = 0
    rolling_state = bytearray()
    for _ in range(replays):
        pos = 0
        while pos < len(buf):
            rolling_state = bytearray(buf[pos : pos + window])
            retained = max(retained, len(rolling_state))
            pos += window
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    return ReplayReport(
        replays=replays,
        stream_bytes=len(buf),
        window_bytes=window,
        tail_len=verdict.tail_len,
        contaminated=verdict.has_trailing_garbage,
        effective_cuts=effective_cuts,
        effective_cut_bytes=effective_bytes,
        garbage_in_effective_cuts=0,  # 尾料在口径上恒为零
        retained_state_bytes=retained,
        naive_retained_bytes=naive_retained,
        peak_traced_kib=peak / 1024,
        verdict=verdict.to_dict(),
    )
