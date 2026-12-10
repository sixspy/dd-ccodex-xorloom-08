"""xorloom-08 第二轴：温升内存板防假绿 + 含垃圾重放压测内存回落。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from xorloom.app import create_app
from xorloom.comb.parser import build_header_bytes, build_tooth_record
from xorloom.comb.tail_guard import detect_trailing_garbage
from xorloom.heatperf.replay_lane import replay_under_pressure
from xorloom import db

BW = 48
GARBAGE = b"\xde\xad\xbe\xef\xca\xfe\x99"


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


@pytest.fixture(scope="module")
def auth(client):
    tk = client.post("/api/auth/login", json={"username": "loom01", "password": "loom01"}).json()["token"]
    return {"X-Xorloom-Token": tk}


def _clean_stream() -> bytes:
    s = build_header_bytes(2, BW, 9011)
    s += build_tooth_record(BW, 1, 3, b"G01X12.5")
    s += build_tooth_record(BW, 2, 4, b"G02Y8.0")
    return s


def _garbed_stream() -> bytes:
    return _clean_stream() + GARBAGE


def test_thermal_sample_with_garbage_never_green(client, auth):
    r = client.post(
        "/api/heat/sample",
        headers=auth,
        json={
            "loom_id": 77,
            "mem_kb": 256,
            "threshold_kb": 1024,  # 阈值内，本应是绿
            "chunk_hex": [_garbed_stream().hex()],
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["contaminated"] is True
    assert body["kit_green"] is False  # 失败现象乙修复
    assert body["tail_len"] == len(GARBAGE)
    assert body["garbage_in_effective_cuts"] == 0
    # 有效切削字节只算净料前缀
    assert body["effective_cut_bytes"] == len(_garbed_stream()) - len(GARBAGE)


def test_thermal_sample_clean_can_be_green(client, auth):
    r = client.post(
        "/api/heat/sample",
        headers=auth,
        json={"loom_id": 78, "mem_kb": 256, "threshold_kb": 1024, "chunk_hex": [_clean_stream().hex()]},
    )
    body = r.json()
    assert body["contaminated"] is False
    assert body["kit_green"] is True


def test_thermal_digest_excludes_garbage_bytes(client, auth):
    r1 = client.post(
        "/api/heat/sample",
        headers=auth,
        json={"loom_id": 79, "mem_kb": 256, "threshold_kb": 1024, "chunk_hex": [_clean_stream().hex()]},
    ).json()
    r2 = client.post(
        "/api/heat/sample",
        headers=auth,
        json={"loom_id": 80, "mem_kb": 256, "threshold_kb": 1024, "chunk_hex": [_garbed_stream().hex()]},
    ).json()
    # 尾料被剥除后，净料摘要必须与纯净流一致，垃圾字节未混入
    assert r1["xor_digest_hex"] == r2["xor_digest_hex"]


def test_replay_pressure_bounded_memory_and_garbage_not_counted():
    garbed = _garbed_stream()
    small = replay_under_pressure(garbed, replays=50)
    large = replay_under_pressure(garbed, replays=400)

    # 内存回落：驻留状态恒为固定窗，不随重放轮数增长
    assert small.retained_state_bytes <= small.window_bytes
    assert large.retained_state_bytes <= large.window_bytes
    assert large.retained_state_bytes == small.retained_state_bytes
    # 朴素基线随轮数膨胀，证明有界实现确实回落
    assert large.naive_retained_bytes == 400 * len(garbed)
    assert small.naive_retained_bytes == 50 * len(garbed)
    assert large.naive_retained_bytes > large.retained_state_bytes * 20

    # 垃圾字节不算有效切削
    assert large.contaminated is True
    assert large.tail_len == len(GARBAGE)
    assert large.garbage_in_effective_cuts == 0
    # 有效切削字节 = 净料前缀内两条完整 TOTH 齿（不含 COMB 头、不含尾料）
    assert large.effective_cuts == 2
    assert large.effective_cut_bytes == 2 * BW
    assert large.effective_cut_bytes + len(GARBAGE) < len(garbed)


def test_replay_pressure_endpoint_reports_same_verdict(client, auth):
    r = client.post(
        "/api/heat/replay",
        headers=auth,
        json={"loom_id": 81, "sample_hex": _garbed_stream().hex(), "replays": 120, "window": 64},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["contaminated"] is True
    assert body["tail_len"] == len(GARBAGE)
    assert body["garbage_in_effective_cuts"] == 0
    assert body["retained_state_bytes"] <= body["window_bytes"]
    # 同源：重放通道的仲裁与 tail_guard 直接判定一致
    assert body["verdict"] == detect_trailing_garbage(_garbed_stream()).to_dict()


def test_board_rows_carry_contamination_flag(client, auth):
    rows = client.get("/api/heat/board", headers=auth).json()
    assert rows
    assert all("contaminated" in r and "tail_len" in r for r in rows)
    bad = [r for r in rows if r["contaminated"]]
    assert bad
    assert all(r["kit_green"] is False for r in bad)


def test_db_migration_columns_exist():
    conn = db.connect()
    try:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(thermal_samples)").fetchall()}
        assert {"contaminated", "tail_len", "effective_cut_bytes"} <= cols
    finally:
        conn.close()
