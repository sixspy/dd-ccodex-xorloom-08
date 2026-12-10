"""尾料识别面 — 全链路唯一仲裁（路径甲：尾随垃圾禁吞）。

梳状块尾料判定只允许出自本模块：parser、stream_validator、投喂闸门、
温升内存板、重放压测、第 8 刀诊断钩全部调用 detect_trailing_garbage，
杜绝各面各判一套导致的假绿。

路径甲语义：识别出尾随垃圾后整条流拒写，不启用路径乙的废块匣隔离。
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from xorloom.comb.constants import COMB_MAGIC, HEADER_FIXED_WIDTH
from xorloom.comb.width import WidthCursor

TAIL_GUARD_PATH = "A"  # 路径甲：禁吞；禁止改走乙路径把尾料收纳进废块匣


@dataclass(slots=True)
class TailVerdict:
    has_trailing_garbage: bool
    tail_offset: int | None
    tail_len: int
    clean_len: int
    block_width: int | None

    def to_dict(self) -> dict:
        return {
            "has_trailing_garbage": self.has_trailing_garbage,
            "tail_offset": self.tail_offset,
            "tail_len": self.tail_len,
            "clean_len": self.clean_len,
            "block_width": self.block_width,
        }


def detect_trailing_garbage(buf: bytes) -> TailVerdict:
    """定长梳状块尾料唯一仲裁。

    头部不可读或块宽非法时不报尾料（由其他刀口负责），返回全净判定，
    避免与 header_short/width_overflow 等原因互相串味。
    """
    if len(buf) < HEADER_FIXED_WIDTH or buf[:4] != COMB_MAGIC:
        return TailVerdict(False, None, 0, len(buf), None)
    block_width = struct.unpack(">H", buf[6:8])[0]
    if block_width <= 0:
        return TailVerdict(False, None, 0, len(buf), block_width)
    cursor = WidthCursor(
        offset=HEADER_FIXED_WIDTH,
        block_width=block_width,
        total_bytes=len(buf),
    )
    while cursor.can_read_record():
        cursor.advance_one_record()
    if cursor.offset < len(buf):
        tail_len = len(buf) - cursor.offset
        return TailVerdict(True, cursor.offset, tail_len, cursor.offset, block_width)
    return TailVerdict(False, None, 0, len(buf), block_width)


def clean_prefix(buf: bytes, verdict: TailVerdict | None = None) -> bytes:
    """按仲裁结论截出净料前缀（尾料字节不得进入任何有效切削口径）。"""
    v = verdict or detect_trailing_garbage(buf)
    if v.has_trailing_garbage:
        return buf[: v.tail_offset]
    return bytes(buf)
