"""失败测甲（yarncone-14）：上筒/下筒米数必须同笔对齐。

口径择「甲写法」：
- 上下筒米数在同一数据库事务内同一笔写入；
- 对不齐则对账失败，整笔记废，正式米数对零增（不允许只写一头）；
- 出库签不得拿未对齐的米数放行；
- 只读账号不能补下筒；张力台单路读数不能轧平差额。

夹具：上筒 12400 m / 下筒 12380 m，差额 20 m。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.cones.service import get_lot, get_lot_by_code
from backend.db import session
from backend.main import app

client = TestClient(app)

FIXTURE_UPPER = 12400.0
FIXTURE_LOWER = 12380.0
SKEW_DELTA = FIXTURE_UPPER - FIXTURE_LOWER  # 20 米


def _login(username: str = "yarn01", password: str = "yarn01") -> None:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text


def _reset_meters(lot_code: str) -> int:
    """把目标批正式米数对、影子账与状态清零，保证各测试互不污染。返回 lot_id。"""
    lot = get_lot_by_code(lot_code)
    assert lot is not None
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET upper_meters=NULL, lower_meters=NULL, "
            "meters_txn_id=NULL, status='dyed' WHERE id=?",
            (lot["id"],),
        )
        conn.execute("DELETE FROM meter_reconciliations WHERE lot_id=?", (lot["id"],))
    return int(lot["id"])


def _shadow_rows(lot_id: int) -> list[dict]:
    with session() as conn:
        rows = conn.execute(
            "SELECT * FROM meter_reconciliations WHERE lot_id=? ORDER BY id",
            (lot_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def test_fixture_reproduces_skewed_pair_can_still_be_paired():
    """夹具先复现：12400 对 12380 的不齐两头，旧逻辑仍能结对成功（缺陷基线）。

    修复后该写法必须被拒绝，此测试在修复前以「断言拒绝」表达目标行为，
    即当前实现下它先红，证明缺陷真实存在。
    """
    lot_id = _reset_meters("YC-2604-07")
    _login()
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": FIXTURE_UPPER,
            "lower_meters": FIXTURE_LOWER,
            "bobbin_aligned": True,
        },
    )
    # 甲写法：对不齐必须对账失败，HTTP 400，禁止结对。
    assert r.status_code == 400, r.text
    lot = get_lot(lot_id)
    assert lot is not None
    # 整笔记废：正式米数对零增。
    assert lot["upper_meters"] is None
    assert lot["lower_meters"] is None
    assert lot["meters_txn_id"] is None
    assert lot["status"] != "wound"


def test_jia_skewed_pair_never_written_as_official_meter_pair():
    """失败测甲：络筒纱批服务不得把不齐的两头写成正式米数对。

    即使差额只有 20 米，也不得入库到 yarn_lots.upper_meters/lower_meters；
    失败的对账尝试只能落到独立的影子差额账，正式账与影子账各一套。
    """
    lot_id = _reset_meters("YC-2604-07")
    _login()
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": FIXTURE_UPPER,
            "lower_meters": FIXTURE_LOWER,
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 400
    body = r.json()
    assert "对齐" in str(body.get("detail", ""))

    lot = get_lot(lot_id)
    assert lot["upper_meters"] is None
    assert lot["lower_meters"] is None
    assert lot["meters_txn_id"] is None

    # 影子差额账独立留痕，差额正是 20 米，且不得回写正式账。
    shadows = _shadow_rows(lot_id)
    assert len(shadows) == 1
    row = shadows[0]
    assert float(row["upper_meters"]) == FIXTURE_UPPER
    assert float(row["lower_meters"]) == FIXTURE_LOWER
    assert float(row["delta_meters"]) == SKEW_DELTA
    assert int(row["aligned"]) == 0
    assert int(row["promoted"]) == 0


def test_jia_aligned_pair_writes_one_transaction_and_promotes():
    """对齐的两头同一笔事务写入正式米数对，影子账原子升正。"""
    lot_id = _reset_meters("YC-2604-07")
    _login()
    r = client.post(
        f"/api/cones/{lot_id}/meters",
        json={
            "upper_meters": 12400.0,
            "lower_meters": 12400.0,
            "bobbin_aligned": True,
        },
    )
    assert r.status_code == 200, r.text
    lot = get_lot(lot_id)
    assert float(lot["upper_meters"]) == 12400.0
    assert float(lot["lower_meters"]) == 12400.0
    assert lot["meters_txn_id"]  # 同一事务号
    shadows = _shadow_rows(lot_id)
    assert len(shadows) == 1
    assert int(shadows[0]["aligned"]) == 1
    assert int(shadows[0]["promoted"]) == 1
    assert float(shadows[0]["delta_meters"]) == 0.0


def test_readonly_account_cannot_fill_lower_meter():
    """只读账号不能补下筒：单头写入端点对只读身份必须 403。"""
    lot_id = _reset_meters("YC-2604-07")
    _login("yarnro", "yarnro")
    r = client.post(
        f"/api/cones/{lot_id}/meters/lower",
        json={"lower_meters": FIXTURE_LOWER},
    )
    assert r.status_code == 403, r.text
    lot = get_lot(lot_id)
    assert lot["lower_meters"] is None
    assert lot["upper_meters"] is None


def test_tension_single_route_reading_cannot_reconcile_skew():
    """张力台的单路读数不能拿来轧平差额。

    用种子批 YC-2604-01 的 12400/12380 夹具（正式账已带 20 米差额），
    再录一条单侧张力读数后，差额必须原样保留，
    系统不得据此修改任何一头的正式米数或把对齐灯翻绿。
    """
    skewed = get_lot_by_code("YC-2604-01")
    lot_id = int(skewed["id"])
    _login()
    # 录一条张力台单路读数。
    tr = client.post(
        "/api/tension/readings",
        json={
            "lot_id": lot_id,
            "creel_side": "left",
            "reading_cn": 4.2,
            "shift_estimate": False,
        },
    )
    assert tr.status_code == 200, tr.text

    lot = get_lot_by_code("YC-2604-01")
    # 正式米数对原样保留，未被张力读数轧平。
    assert float(lot["upper_meters"]) == FIXTURE_UPPER
    assert float(lot["lower_meters"]) == FIXTURE_LOWER

    health = client.get(f"/api/lots/{lot_id}/health").json()
    assert health["meters_aligned"] is False
    assert float(health["meter_delta"]) == SKEW_DELTA


def test_outbound_must_not_release_unaligned_meters():
    """出库签服务不得拿未对齐的米数放行。

    用种子批 YC-2604-01：染程已结案、色牢已回，唯一闸口就是 20 米米数不齐。
    """
    lot = get_lot_by_code("YC-2604-01")
    lot_id = int(lot["id"])
    assert lot["dye_case_closed"] == 1  # 前置放行条件已满足
    _login()
    sign = client.post("/api/outbound/sign", json={"lot_id": lot_id})
    assert sign.status_code == 400
    assert "对齐" in sign.json()["detail"]
    with session() as conn:
        slips = conn.execute(
            "SELECT COUNT(*) AS c FROM outbound_slips WHERE lot_id=?", (lot_id,)
        ).fetchone()
    assert int(slips["c"]) == 0
