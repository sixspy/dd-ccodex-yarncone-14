"""争用失败测（yarncone-14）：禁止两人各写一头、结对通过。

主链路「上筒米数与下筒米数须同笔对齐」要求两头只能由同一笔事务
一次性写入。任何只写单头的路径都必须被硬闸拒绝；即便两个单头请求
并发到达，也不允许两头都成功再结对成一笔。

配套并发脚本：race_yc_f14_meter_pair.py（双请求分别打上筒/下筒）。
"""
from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient

from backend.cones.service import get_lot_by_code
from backend.db import session
from backend.main import app

client = TestClient(app)

RACE_LOT = "YC-2604-07"


def _login() -> None:
    r = client.post("/api/auth/login", json={"username": "yarn01", "password": "yarn01"})
    assert r.status_code == 200, r.text


def _reset_meters() -> int:
    lot = get_lot_by_code(RACE_LOT)
    assert lot is not None
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET upper_meters=NULL, lower_meters=NULL, "
            "meters_txn_id=NULL, status='dyed' WHERE id=?",
            (lot["id"],),
        )
        conn.execute("DELETE FROM meter_reconciliations WHERE lot_id=?", (lot["id"],))
    return int(lot["id"])


def test_split_head_endpoints_are_refused_even_sequentially():
    """单头写入端点本身必须不存在/被拒，不留下「各写一头」的生产路径。"""
    lot_id = _reset_meters()
    _login()
    up = client.post(
        f"/api/cones/{lot_id}/meters/upper",
        json={"upper_meters": 12400.0},
    )
    down = client.post(
        f"/api/cones/{lot_id}/meters/lower",
        json={"lower_meters": 12380.0},
    )
    # 404（无此路径）或 400/409（硬闸拒绝）都可接受，但绝不允许 2xx。
    assert up.status_code != 200
    assert down.status_code != 200
    lot = get_lot_by_code(RACE_LOT)
    assert lot["upper_meters"] is None
    assert lot["lower_meters"] is None
    assert lot["meters_txn_id"] is None


def test_concurrent_split_head_writes_cannot_pair_successfully():
    """争用失败测：两人并发各写一头，不得两头都成功且结对通过。"""
    lot_id = _reset_meters()
    _login()
    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def write_upper() -> None:
        barrier.wait()
        r = client.post(
            f"/api/cones/{lot_id}/meters/upper",
            json={"upper_meters": 12400.0},
        )
        results["upper"] = r.status_code

    def write_lower() -> None:
        barrier.wait()
        r = client.post(
            f"/api/cones/{lot_id}/meters/lower",
            json={"lower_meters": 12380.0},
        )
        results["lower"] = r.status_code

    t1 = threading.Thread(target=write_upper)
    t2 = threading.Thread(target=write_lower)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert set(results) == {"upper", "lower"}
    # 不允许两个单头请求都成功。
    assert not (results["upper"] == 200 and results["lower"] == 200), results

    lot = get_lot_by_code(RACE_LOT)
    # 正式米数对必须保持零增，更不能凭空结成对齐的一对。
    assert lot["upper_meters"] is None
    assert lot["lower_meters"] is None
    assert lot["meters_txn_id"] is None

    with session() as conn:
        promoted = conn.execute(
            "SELECT COUNT(*) AS c FROM meter_reconciliations "
            "WHERE lot_id=? AND promoted=1",
            (lot_id,),
        ).fetchone()
    assert int(promoted["c"]) == 0


def test_concurrent_full_pair_writes_only_one_commits():
    """即便走合规的同笔接口并发，也只允许一笔事务提交正式米数对。"""
    lot_id = _reset_meters()
    _login()
    barrier = threading.Barrier(2)
    statuses: list[int] = []
    lock = threading.Lock()

    def full_pair(upper: float, lower: float) -> None:
        barrier.wait()
        r = client.post(
            f"/api/cones/{lot_id}/meters",
            json={"upper_meters": upper, "lower_meters": lower, "bobbin_aligned": True},
        )
        with lock:
            statuses.append(r.status_code)

    t1 = threading.Thread(target=full_pair, args=(12400.0, 12400.0))
    t2 = threading.Thread(target=full_pair, args=(12380.0, 12380.0))
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert len(statuses) == 2
    lot = get_lot_by_code(RACE_LOT)
    # 正式账只能有一笔同事务的对齐记录，两头必须相等。
    assert lot["upper_meters"] == lot["lower_meters"]
    assert lot["meters_txn_id"] is not None
    with session() as conn:
        promoted = conn.execute(
            "SELECT COUNT(*) AS c FROM meter_reconciliations "
            "WHERE lot_id=? AND promoted=1",
            (lot_id,),
        ).fetchone()
    assert int(promoted["c"]) == 1
