"""xorloom-08 修复后实时验收（路径甲）— 真实 HTTP + 真实内存采样。"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_DBF = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
_DBF.close()
os.environ["XORLOOM_DB"] = _DBF.name
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

from xorloom.app import create_app  # noqa: E402
from xorloom.comb.parser import build_header_bytes, build_tooth_record  # noqa: E402
from xorloom import db  # noqa: E402

SHIFT, BLOCK_NO = "LOOM-TAIL-5", "COMB-GARB-2"
GARBAGE = b"\xde\xad\xbe\xef\xca\xfe\x99"
BW = 48


def counts() -> dict[str, int]:
    conn = db.connect()
    try:
        return {
            t: conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
            for t in ("comb_feeds", "cut_traces", "scrap_blocks", "formal_cuts", "thermal_samples")
        }
    finally:
        conn.close()


def main() -> int:
    ok = True
    client = TestClient(create_app())
    token = client.post("/api/auth/login", json={"username": "loom01", "password": "loom01"}).json()["token"]
    H = {"X-Xorloom-Token": token}

    clean = build_header_bytes(2, BW, 9011) + build_tooth_record(BW, 1, 3, b"G01X12.5")
    garbed = clean + GARBAGE

    def check(name: str, cond: bool, detail: str = "") -> None:
        nonlocal ok
        print(("  ✅" if cond else "  ❌"), name, detail)
        ok = ok and cond

    print("【甲路径：尾随垃圾禁吞】")
    before = counts()
    r = client.post("/api/loom/feed", headers=H,
                    json={"label": f"{SHIFT}-{BLOCK_NO}", "raw_hex": garbed.hex(), "loom_id": 5})
    check("拒写 HTTP 422", r.status_code == 422)
    check("四面零增", counts() == before, f"{before} -> {counts()}")
    check("尾料长度同源=7", r.json()["detail"]["tail_verdict"]["tail_len"] == 7)

    r2 = client.post("/api/loom/feed", headers=H, json={"label": "净料对照", "raw_hex": clean.hex()})
    check("净流正常入账", r2.status_code == 200 and r2.json()["parse_ok"] is True)

    scrap = client.get("/api/scrap/box", headers=H).json()
    check("废块匣无 trailing_garbage（未混用乙路径）",
          all(s["reason_code"] != "trailing_garbage" for s in scrap))

    print("【第 8 刀端点】")
    r = client.post("/api/cuts/08/run", headers=H, json={"sample_hex": garbed.hex()})
    b = r.json()
    check("含尾样例 rejected", b["status"] == "rejected" and b["path"] == "A")
    check("正式册零变更", b["formal_mutated"] is False)
    r = client.post("/api/cuts/08/run", headers=H, json={"sample_hex": clean.hex()})
    check("净样例 clean", r.json()["status"] == "clean")

    print("【温升面：假绿修复】")
    r = client.post("/api/heat/sample", headers=H,
                    json={"loom_id": 9, "mem_kb": 256, "threshold_kb": 1024, "chunk_hex": [garbed.hex()]})
    b = r.json()
    check("含垃圾不标齐套绿", b["kit_green"] is False and b["contaminated"] is True)
    check("垃圾不计有效切削", b["garbage_in_effective_cuts"] == 0 and b["tail_len"] == 7)
    d_garbed = b["xor_digest_hex"]
    d_clean = client.post("/api/heat/sample", headers=H,
                          json={"loom_id": 10, "mem_kb": 256, "threshold_kb": 1024,
                                "chunk_hex": [clean.hex()]}).json()["xor_digest_hex"]
    check("摘要只折净料（含尾流与净流同摘要）", d_garbed == d_clean)

    print("【第二轴：重放压测内存回落】")
    r = client.post("/api/heat/replay", headers=H,
                    json={"loom_id": 11, "sample_hex": garbed.hex(), "replays": 500, "window": 64})
    rep = r.json()
    check("驻留内存有界（<= 窗宽，不随 500 轮膨胀）",
          rep["retained_state_bytes"] <= rep["window_bytes"] == 64,
          f"retained={rep['retained_state_bytes']} naive={rep['naive_retained_bytes']}")
    check("朴素基线膨胀而有界实现回落",
          rep["naive_retained_bytes"] == 500 * len(garbed) and rep["naive_retained_bytes"] > 10000)
    check("重放有效切削不含垃圾", rep["garbage_in_effective_cuts"] == 0 and rep["effective_cuts"] == 1)

    print("【终态三处同源】")
    traces = client.get("/api/spindle/traces", headers=H).json()
    check("切削迹无含尾行", all(t["summary"].get("trailing_garbage_len", 0) == 0 for t in traces))
    board = client.get("/api/heat/board", headers=H).json()
    check("温升板污染行全部不绿", all((not r["kit_green"]) for r in board if r["contaminated"]))
    check("废块匣无尾料", all(s["reason_code"] != "trailing_garbage" for s in scrap))
    print("终态计数:", counts())
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
