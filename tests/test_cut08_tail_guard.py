"""xorloom-08 路径甲端到端测试 — 尾料识别/切削吞入/废块收纳三表面同源。

复现条件锚点：班次 LOOM-TAIL-5、块号 COMB-GARB-2、尾部垃圾长度已知、
吞入前切削迹条数已知。
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from xorloom.app import create_app
from xorloom.comb.parser import build_header_bytes, build_tooth_record, parse_comb_buffer
from xorloom.comb.stream_validator import full_scan, scan_trailing_garbage
from xorloom.comb.tail_guard import detect_trailing_garbage
from xorloom.loom.ingest_gate import TailGuardViolation
from xorloom.scrap.box_service import box_scrap
from xorloom import db

SHIFT = "LOOM-TAIL-5"
BLOCK_NO = "COMB-GARB-2"
GARBAGE = b"\xde\xad\xbe\xef\xca\xfe\x99"  # 尾部垃圾长度 = 7（已知）
BW = 48


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


@pytest.fixture(scope="module")
def token(client):
    r = client.post("/api/auth/login", json={"username": "loom01", "password": "loom01"})
    assert r.status_code == 200
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth(token):
    return {"X-Xorloom-Token": token}


def _counts() -> dict[str, int]:
    conn = db.connect()
    try:
        return {
            t: conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
            for t in ("comb_feeds", "cut_traces", "scrap_blocks", "formal_cuts", "thermal_samples")
        }
    finally:
        conn.close()


def _clean_stream() -> bytes:
    s = build_header_bytes(2, BW, 9011)
    s += build_tooth_record(BW, 1, 3, b"G01X12.5")
    s += build_tooth_record(BW, 2, 4, b"G02Y8.0")
    return s


def _garbed_stream() -> bytes:
    return _clean_stream() + GARBAGE


def test_known_garbage_length_matches_verdict():
    verdict = detect_trailing_garbage(_garbed_stream())
    assert verdict.has_trailing_garbage
    assert verdict.tail_len == len(GARBAGE) == 7
    assert verdict.clean_len == len(_garbed_stream()) - 7


def test_clean_stream_has_no_tail_verdict():
    verdict = detect_trailing_garbage(_clean_stream())
    assert not verdict.has_trailing_garbage
    assert verdict.tail_len == 0


def test_three_surfaces_share_one_verdict():
    garbed = _garbed_stream()
    verdict = detect_trailing_garbage(garbed)

    # 识别面：parser
    parsed = parse_comb_buffer(garbed)
    assert "trailing_garbage" in parsed.scrap_reasons
    assert len(parsed.trailing_garbage) == verdict.tail_len

    # 识别面：stream_validator（full_scan 与单项扫描）
    report = full_scan(garbed)
    findings = [f for f in report.findings if f.code == "trailing_garbage"]
    assert len(findings) == 1
    assert findings[0].offset == verdict.tail_offset
    single = scan_trailing_garbage(garbed, BW)
    assert single.findings and single.findings[0].detail == f"len={verdict.tail_len}"

    # 吞入面：第 8 刀离线诊断钩
    from xorloom.comb.cuts.cut_08_trailing_garbage import diagnose_buffer

    diag = diagnose_buffer(garbed)
    assert diag["tail_verdict"] == verdict.to_dict()
    assert diag["path"] == "A"

    # 净流在三表面全部无尾料
    clean = _clean_stream()
    assert not detect_trailing_garbage(clean).has_trailing_garbage
    assert "trailing_garbage" not in parse_comb_buffer(clean).scrap_reasons
    assert not [f for f in full_scan(clean).findings if f.code == "trailing_garbage"]


def test_failure_a_garbage_feed_hard_rejected_zero_growth(client, auth):
    before = _counts()
    traces_before = before["cut_traces"]  # 吞入前切削迹条数（已知基线）
    r = client.post(
        "/api/loom/feed",
        headers=auth,
        json={"label": f"{SHIFT}-{BLOCK_NO}", "raw_hex": _garbed_stream().hex(), "loom_id": 5},
    )
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["error"] == "trailing_garbage_rejected"
    assert detail["path"] == "A"
    assert detail["tail_verdict"]["tail_len"] == len(GARBAGE)
    assert detail["rejected_writes"] == {
        "comb_feeds": 0,
        "cut_traces": 0,
        "scrap_blocks": 0,
        "formal_cuts": 0,
    }
    after = _counts()
    # 甲路径：四面零增
    assert after == before
    assert after["cut_traces"] == traces_before


def test_clean_feed_still_ingests_and_grows(client, auth):
    before = _counts()
    r = client.post(
        "/api/loom/feed",
        headers=auth,
        json={"label": f"{SHIFT}-净料", "raw_hex": _clean_stream().hex()},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["parse_ok"] is True
    after = _counts()
    assert after["comb_feeds"] == before["comb_feeds"] + 1
    assert after["cut_traces"] == before["cut_traces"] + 1


def test_scrap_box_refuses_trailing_garbage_storage():
    # 废块收纳面硬护栏：尾料原因禁止入匣（不得混用乙路径）
    with pytest.raises(TailGuardViolation):
        box_scrap(None, "trailing_garbage", detail=BLOCK_NO)


def test_scrap_box_has_no_trailing_garbage_rows(client, auth):
    rows = client.get("/api/scrap/box", headers=auth).json()
    assert all(r["reason_code"] != "trailing_garbage" for r in rows)


def test_no_trace_for_rejected_garbage_and_formal_book_clean(client, auth):
    # 识别面同源：迹列表里不得出现被拒流的含尾摘要
    traces = client.get("/api/spindle/traces", headers=auth).json()
    assert all(t["summary"].get("trailing_garbage_len", 0) == 0 for t in traces)

    # 正式册纵深复核：手工伪造一个含尾迹（模拟混入口），晋升必须被拒
    conn = db.connect()
    try:
        feed = conn.execute(
            "INSERT INTO comb_feeds(label, raw_hex, byte_len) VALUES (?,?,?)",
            (f"{BLOCK_NO}-伪造含尾", _garbed_stream().hex(), len(_garbed_stream())),
        )
        feed_id = feed.lastrowid
        import json as _json

        summary = {"trailing_garbage_len": len(GARBAGE), "parse_ok": False, "teeth": []}
        cur = conn.execute(
            "INSERT INTO cut_traces(feed_id, tooth_count, spindle_id, summary_json, preview_ok) "
            "VALUES (?,?,?,?,?)",
            (feed_id, 1, 9011, _json.dumps(summary), 1),  # 即便 preview_ok 造假为 1
        )
        fake_trace_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    r = client.post(
        "/api/spindle/formal/propose",
        headers=auth,
        json={"trace_id": fake_trace_id, "book_no": f"FC-{BLOCK_NO}-FORGED", "version": 2},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["error"] == "trailing_garbage_rejected"
    assert body["path"] == "A"


def test_contention_two_looms_same_garbage_both_rejected_single_verdict(client, auth):
    formal_before = _counts()
    outcomes: list[dict] = []
    lock = threading.Lock()

    def loom(loom_id: int) -> None:
        c = TestClient(create_app())
        tk = c.post("/api/auth/login", json={"username": "loom01", "password": "loom01"}).json()["token"]
        h = {"X-Xorloom-Token": tk}
        rr = c.post(
            "/api/loom/feed",
            headers=h,
            json={
                "label": f"{SHIFT}-{BLOCK_NO}-织机{loom_id}",
                "raw_hex": _garbed_stream().hex(),
                "loom_id": loom_id,
            },
        )
        with lock:
            outcomes.append({"loom": loom_id, "status": rr.status_code, "detail": rr.json().get("detail")})

    t1 = threading.Thread(target=loom, args=(1,))
    t2 = threading.Thread(target=loom, args=(2,))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(outcomes) == 2
    for o in sorted(outcomes, key=lambda x: x["loom"]):
        assert o["status"] == 422
        assert o["detail"]["error"] == "trailing_garbage_rejected"
        assert o["detail"]["tail_verdict"]["tail_len"] == len(GARBAGE)
    # 争用场景同样四面零增，正式册不可能两刀都在
    assert _counts() == formal_before


def test_cut_08_run_rejects_garbage_without_formal_mutation(client, auth):
    before = _counts()
    r = client.post(
        "/api/cuts/08/run",
        headers=auth,
        json={"sample_hex": _garbed_stream().hex(), "note": f"{SHIFT}/{BLOCK_NO}"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "rejected"
    assert body["path"] == "A"
    assert body["formal_mutated"] is False
    assert body["tail_verdict"]["tail_len"] == len(GARBAGE)
    after = _counts()
    # cut_runs 是审计表，不计入四面业务表
    assert after["comb_feeds"] == before["comb_feeds"]
    assert after["cut_traces"] == before["cut_traces"]
    assert after["scrap_blocks"] == before["scrap_blocks"]
    assert after["formal_cuts"] == before["formal_cuts"]


def test_cut_08_run_clean_sample_not_formal(client, auth):
    r = client.post("/api/cuts/08/run", headers=auth, json={"sample_hex": _clean_stream().hex()})
    body = r.json()
    assert body["status"] == "clean"
    assert body["formal_mutated"] is False


def test_cut_08_info_declares_path_a(client, auth):
    r = client.get("/api/cuts/08/info", headers=auth)
    body = r.json()
    assert body["path"] == "A"
    assert body["writes_formal"] is False
