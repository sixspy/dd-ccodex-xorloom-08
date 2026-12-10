"""xorloom-08 实时复现脚本（路径甲：尾随垃圾禁吞）。

复现条件：班次 LOOM-TAIL-5、块号 COMB-GARB-2，尾部垃圾长度已知，吞入前切削迹条数已知。
通过真实 FastAPI TestClient 走 HTTP 链路，不靠静态阅读。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from pathlib import Path

_DBF = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
_DBF.close()
os.environ["XORLOOM_DB"] = _DBF.name

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from xorloom.app import create_app  # noqa: E402
from xorloom.comb.parser import build_header_bytes, build_tooth_record  # noqa: E402
from xorloom import db  # noqa: E402

SHIFT = "LOOM-TAIL-5"
BLOCK_NO = "COMB-GARB-2"
GARBAGE = b"\xde\xad\xbe\xef\xca\xfe\x99"  # 尾部垃圾长度 = 7（已知）
BW = 48


def counts() -> dict[str, int]:
    conn = db.connect()
    try:
        out = {}
        for table in ("comb_feeds", "cut_traces", "scrap_blocks", "formal_cuts", "thermal_samples"):
            out[table] = conn.execute(f"SELECT COUNT(*) c FROM {table}").fetchone()["c"]
        return out
    finally:
        conn.close()


def main() -> int:
    client = TestClient(create_app())
    token = client.post("/api/auth/login", json={"username": "loom01", "password": "loom01"}).json()["token"]
    H = {"X-Xorloom-Token": token}

    clean = build_header_bytes(2, BW, 9011)
    clean += build_tooth_record(BW, 1, 3, b"G01X12.5")
    clean += build_tooth_record(BW, 2, 4, b"G02Y8.0")
    teeth_before = counts()["cut_traces"]
    print(f"[{SHIFT}] 吞入前切削迹条数 = {teeth_before}（已知基线）")

    # 先投喂一条净流，确认净刀可正常入账
    r = client.post("/api/loom/feed", headers=H, json={"label": f"{SHIFT}-净料", "raw_hex": clean.hex()})
    print("净流投喂:", r.status_code, "parse_ok =", r.json().get("parse_ok"))

    garbed = clean + GARBAGE
    print(f"[{BLOCK_NO}] 带尾流长度={len(garbed)}，尾随垃圾长度={len(GARBAGE)}（已知）")
    before = counts()

    # 失败现象甲：尾随垃圾被切削迹吞入并进正式册
    r = client.post("/api/loom/feed", headers=H, json={"label": f"{SHIFT}-{BLOCK_NO}", "raw_hex": garbed.hex()})
    body = r.json()
    after = counts()
    print("甲-投喂 HTTP:", r.status_code, "| parse_ok =", body.get("parse_ok"),
          "| scrap_reasons =", body.get("scrap_reasons"))
    print("甲-迹条数变化:", before["cut_traces"], "->", after["cut_traces"],
          "| 废块匣变化:", before["scrap_blocks"], "->", after["scrap_blocks"],
          "| 投喂表变化:", before["comb_feeds"], "->", after["comb_feeds"])

    # 该迹 preview_ok 是否为假绿，并尝试晋升正式册
    traces = client.get("/api/spindle/traces", headers=H).json()
    garbed_trace = next((t for t in traces if t["summary"].get("trailing_garbage_len", 0) > 0), None)
    if garbed_trace:
        print("甲-含垃圾迹 preview_ok =", garbed_trace["preview_ok"],
              "| trailing_garbage_len =", garbed_trace["summary"].get("trailing_garbage_len"))
        pr = client.post("/api/spindle/formal/propose", headers=H,
                         json={"trace_id": garbed_trace["id"], "book_no": f"FC-{BLOCK_NO}", "version": 2})
        print("甲-正式册提案:", pr.status_code, pr.json())
    else:
        print("甲-未找到含垃圾迹（可能已在入口拒写）")

    # 争用失败现象：两台织机同时吞同一截垃圾尾
    formal_before = counts()["formal_cuts"]
    results: list[dict] = []

    def loom_run(loom_id: int) -> None:
        c = TestClient(create_app())
        tk = c.post("/api/auth/login", json={"username": "loom01", "password": "loom01"}).json()["token"]
        hh = {"X-Xorloom-Token": tk}
        rr = c.post("/api/loom/feed", headers=hh,
                    json={"label": f"{SHIFT}-{BLOCK_NO}-织机{loom_id}", "raw_hex": garbed.hex()})
        bb = rr.json()
        tid = bb.get("trace", {}).get("summary", {}).get("feed_id") if isinstance(bb.get("trace"), dict) else None
        # 各自尝试把含垃圾的迹推进正式册
        tr = c.get("/api/spindle/traces", headers=hh).json()
        target = next((t for t in tr if t["summary"].get("trailing_garbage_len", 0) > 0), None)
        prop = None
        if target:
            prop = c.post("/api/spindle/formal/propose", headers=hh,
                          json={"trace_id": target["id"], "book_no": f"FC-{BLOCK_NO}-L{loom_id}", "version": 2}).json()
        results.append({"loom": loom_id, "http": rr.status_code, "parse_ok": bb.get("parse_ok"),
                        "trace_feed_id": tid, "propose": prop})

    t1 = threading.Thread(target=loom_run, args=(1,))
    t2 = threading.Thread(target=loom_run, args=(2,))
    t1.start(); t2.start(); t1.join(); t2.join()
    formal_after = counts()["formal_cuts"]
    for res in sorted(results, key=lambda x: x["loom"]):
        print(f"争用-织机{res['loom']}: HTTP={res['http']} parse_ok={res['parse_ok']} 提案={res['propose']}")
    print("争用-正式册两刀都在？正式册条数变化:", formal_before, "->", formal_after)

    # 失败现象乙：温升内存板把含垃圾的迹标成净刀齐套
    hr = client.post("/api/heat/sample", headers=H, json={
        "loom_id": 5, "mem_kb": 512, "threshold_kb": 1024,
        "chunk_hex": [clean.hex(), GARBAGE.hex()],
    })
    print("乙-温升采样(含垃圾块):", hr.status_code, hr.json())

    # 终态三处同源核对
    scrap = client.get("/api/scrap/box", headers=H).json()
    tg_in_box = [s for s in scrap if s["reason_code"] == "trailing_garbage"]
    print("终态-废块匣 trailing_garbage 条数 =", len(tg_in_box))
    print("终态计数:", counts())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
