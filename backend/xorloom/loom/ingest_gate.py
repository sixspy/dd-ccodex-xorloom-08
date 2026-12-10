"""吞入面闸门 — 路径甲硬拒写 + 双织机争用仲裁。

同一缓冲（以原始字节内容指纹为键）在同一时刻只允许一台织机过闸：
- 含尾随垃圾的流：两台织机都在落库前被同一份 TailVerdict 硬拒，
  切削迹/投喂表/废块匣/正式册全部零增。
- 净流：串行化过闸，杜绝并发双吞双成。
"""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass

from xorloom.comb.tail_guard import TailVerdict


class TrailingGarbageRejected(Exception):
    """路径甲拒写信号 — 尾料禁吞，任何持久化面都不得入账。"""

    def __init__(self, verdict: TailVerdict, *, contention: bool = False, loom_id: int | None = None):
        self.verdict = verdict
        self.contention = contention
        self.loom_id = loom_id
        detail = verdict.to_dict()
        detail["path"] = "A"
        detail["contention"] = contention
        super().__init__(f"trailing_garbage_rejected:{detail}")


class TailGuardViolation(RuntimeError):
    """路径甲护栏：任何代码试图把尾料收纳进废块匣即属混用乙路径，直接拦下。"""


@dataclass(slots=True)
class GateResult:
    token: str
    loom_id: int
    contention: bool


class IngestGate:
    """按缓冲内容指纹串行化投喂，模拟双织机对同一缓冲的争用。"""

    def __init__(self) -> None:
        self._locks_guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._holders: dict[str, int] = {}

    def _lock_for(self, token: str) -> threading.Lock:
        with self._locks_guard:
            lock = self._locks.get(token)
            if lock is None:
                lock = threading.Lock()
                self._locks[token] = lock
            return lock

    @staticmethod
    def content_token(raw: bytes) -> str:
        return hashlib.sha256(raw).hexdigest()

    def acquire(self, raw: bytes, loom_id: int) -> tuple[threading.Lock, GateResult]:
        token = self.content_token(raw)
        lock = self._lock_for(token)
        lock.acquire()
        with self._locks_guard:
            holder = self._holders.get(token)
            contention = holder is not None and holder != loom_id
            self._holders[token] = loom_id
        return lock, GateResult(token=token, loom_id=loom_id, contention=contention)

    def release(self, lock: threading.Lock, raw: bytes, loom_id: int) -> None:
        token = self.content_token(raw)
        with self._locks_guard:
            if self._holders.get(token) == loom_id:
                self._holders.pop(token, None)
        lock.release()


ingest_gate = IngestGate()
