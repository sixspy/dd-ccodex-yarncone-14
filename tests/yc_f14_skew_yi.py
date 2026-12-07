"""失败测乙（yarncone-14）：差额必须露出来，禁止把不齐显示成已对齐。

口径择「甲写法」，因此本文件锁死乙写法被禁止的行为：
- 纱批工作台对齐灯：不齐必须显红并披露差额，禁止隐藏差额显绿（假绿）；
- 班次看板必须有「班次米数差」一栏，20 米差额要公开露出；
- 影子差额账与正式米数对各留一套，影子记录在轧平并原子升正前
  不得改动正式米数（上下筒栏升正前保持零改）。

夹具：种子批 YC-2604-01，上筒 12400 m / 下筒 12380 m，差额 20 m，
事务号 MET-seed-01 不得拆成两笔各写一头。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from backend.cones.service import get_lot_by_code
from backend.db import session
from backend.main import app

client = TestClient(app)

SEED_LOT = "YC-2604-01"
SKEW_DELTA = 20.0


def _login() -> None:
    r = client.post("/api/auth/login", json={"username": "yarn01", "password": "yarn01"})
    assert r.status_code == 200, r.text


def test_seed_lot_carries_the_20m_skew_fixture():
    """夹具本身：MET-seed-01 是一笔事务，两头差 20 米。"""
    lot = get_lot_by_code(SEED_LOT)
    assert lot is not None
    assert lot["meters_txn_id"] == "MET-seed-01"
    assert float(lot["upper_meters"]) == 12400.0
    assert float(lot["lower_meters"]) == 12380.0
    assert float(lot["upper_meters"]) - float(lot["lower_meters"]) == SKEW_DELTA


def test_yi_workbench_alignment_lamp_must_show_red_and_expose_delta():
    """失败测乙：纱批工作台不得把差额隐藏并显示已对齐。"""
    _login()
    lot = get_lot_by_code(SEED_LOT)
    health = client.get(f"/api/lots/{lot['id']}/health").json()

    # 对齐灯必须如实显红，且差额 20 米要随接口露出来。
    assert health["meters_aligned"] is False
    assert float(health["meter_delta"]) == SKEW_DELTA
    assert health["meters_txn_id"] == "MET-seed-01"

    # 纱批列表与详情同样不得伪装成已对齐。
    listing = client.get("/api/cones").json()["items"]
    row = next(item for item in listing if item["lot_code"] == SEED_LOT)
    assert row["meters_aligned"] is False
    assert float(row["meter_delta"]) == SKEW_DELTA

    detail = client.get(f"/api/cones/{lot['id']}").json()["lot"]
    assert detail["meters_aligned"] is False
    assert float(detail["meter_delta"]) == SKEW_DELTA


def test_yi_shift_board_exposes_meter_delta_column():
    """班次看板要有「班次米数差」一栏，20 米差额公开露出，不许藏成 0。"""
    _login()
    board = client.get("/api/shift-board").json()
    assert "meter_deltas" in board
    rows = board["meter_deltas"]
    target = next(r for r in rows if r["lot_code"] == SEED_LOT)
    assert float(target["meter_delta"]) == SKEW_DELTA
    assert target["meters_aligned"] is False
    assert target["upper_meters"] == 12400.0
    assert target["lower_meters"] == 12380.0

    # 看板聚合的总差额也必须把这 20 米算进去，不得抹平。
    assert float(board["digest"]["meter_delta_total"]) >= SKEW_DELTA


def test_yi_shadow_ledger_kept_separate_until_atomic_promotion():
    """影子差额账独立留存；轧平前正式上下筒栏零改，轧平后原子升正。"""
    _login()
    lot = get_lot_by_code(SEED_LOT)
    lot_id = int(lot["id"])

    # 再录一次不齐尝试（沿用夹具 12400/12380）。
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={"upper_meters": 12400.0, "lower_meters": 12380.0, "bobbin_aligned": True},
    )
    assert r.status_code == 400

    with session() as conn:
        shadows = conn.execute(
            "SELECT * FROM meter_reconciliations WHERE lot_id=? ORDER BY id",
            (lot_id,),
        ).fetchall()
        official = conn.execute(
            "SELECT upper_meters, lower_meters, meters_txn_id FROM yarn_lots WHERE id=?",
            (lot_id,),
        ).fetchone()

    # 影子账多了一条未升正记录。
    pending = [dict(s) for s in shadows if int(s["promoted"]) == 0]
    assert pending, "不齐尝试必须在影子差额账留痕"
    assert float(pending[-1]["delta_meters"]) == SKEW_DELTA

    # 升正前正式栏保持原值，未被影子账偷偷改写。
    assert float(official["upper_meters"]) == 12400.0
    assert float(official["lower_meters"]) == 12380.0
    assert official["meters_txn_id"] == "MET-seed-01"

    # 轧平：同笔提交对齐的两头，成功后正式账原子升正、影子记录同步 promoted。
    ok = client.post(
        f"/api/cones/{lot_id}/meters",
        json={"upper_meters": 12400.0, "lower_meters": 12400.0, "bobbin_aligned": True},
    )
    assert ok.status_code == 200, ok.text
    promoted = get_lot_by_code(SEED_LOT)
    assert float(promoted["upper_meters"]) == 12400.0
    assert float(promoted["lower_meters"]) == 12400.0
    assert promoted["meters_txn_id"] != "MET-seed-01"  # 新同笔事务号

    health = client.get(f"/api/lots/{lot_id}/health").json()
    assert health["meters_aligned"] is True
    assert float(health["meter_delta"]) == 0.0


def test_yi_aligned_lot_lamp_green_only_when_delta_zero():
    """对齐灯只有在差额为 0 且同一事务号时才准绿。"""
    _login()
    # YC-2602-15 已出库且没有米数账：无账不得亮绿灯。
    shipped = get_lot_by_code("YC-2602-15")
    health = client.get(f"/api/lots/{shipped['id']}/health").json()
    assert health["meters_aligned"] is None  # 未记账：未知，而非假绿
