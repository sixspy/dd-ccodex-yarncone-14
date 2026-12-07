"""纱批络筒核心业务：查询、时间线、米数登记、捻度维护。"""
from __future__ import annotations

from typing import Any

from backend.db import row_to_dict, session, utc_now
from backend.pending_cuts import archived_lot_blocks_twist_edit
from backend.pending_cuts import bobbin_misalign_blocks_meters
from backend.pending_cuts import finished_missing_dual_stamp
from backend.pending_cuts import lot_cross_vat_wrong_hang
from backend.pending_cuts import moisture_over_limit_blocks_winding
from backend.pending_cuts import up_down_meters_same_transaction as meter_rule


MOISTURE_WINDING_CAP = 7.5


def meters_alignment(lot: dict[str, Any]) -> dict[str, Any]:
    """正式米数对的对齐状态：未记账为 None，记账后按同笔两头差额判定。"""
    upper = lot.get("upper_meters")
    lower = lot.get("lower_meters")
    if upper is None or lower is None:
        return {"meters_aligned": None, "meter_delta": None}
    delta = meter_rule.meter_delta(float(upper), float(lower))
    return {
        "meters_aligned": meter_rule.is_aligned(float(upper), float(lower)),
        "meter_delta": delta,
    }


def _with_alignment(lot: dict[str, Any] | None) -> dict[str, Any] | None:
    if lot is None:
        return None
    lot.update(meters_alignment(lot))
    return lot


def list_lots(
    *,
    status: str | None = None,
    search: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if search:
        clauses.append("(lot_code LIKE ? OR color_name LIKE ?)")
        params.extend([f"%{search}%", f"%{search}%"])
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        "SELECT id, lot_code, color_name, fiber_blend, target_twist_cpm, moisture_pct, "
        "colorfast_pending, archived, sale_grade, upper_meters, lower_meters, meters_txn_id, "
        "vat_code, dye_case_closed, status, created_at FROM yarn_lots "
        f"{where} ORDER BY created_at DESC LIMIT ?"
    )
    params.append(limit)
    with session() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_with_alignment(row_to_dict(r)) for r in rows]  # type: ignore[misc,arg-type]


def get_lot(lot_id: int) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE id=?", (lot_id,)).fetchone()
    return _with_alignment(row_to_dict(row))


def get_lot_by_code(lot_code: str) -> dict[str, Any] | None:
    with session() as conn:
        row = conn.execute("SELECT * FROM yarn_lots WHERE lot_code=?", (lot_code,)).fetchone()
    return _with_alignment(row_to_dict(row))


def timeline_for_lot(lot_id: int) -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            "SELECT id, lot_id, seq, event_kind, title, detail, occurred_at, actor "
            "FROM dye_timeline WHERE lot_id=? ORDER BY seq ASC, id ASC",
            (lot_id,),
        ).fetchall()
    return [row_to_dict(r) for r in rows]  # type: ignore[misc]


def append_timeline_event(
    conn,
    lot_id: int,
    event_kind: str,
    title: str,
    detail: str,
    actor: str,
) -> None:
    seq_row = conn.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 AS n FROM dye_timeline WHERE lot_id=?",
        (lot_id,),
    ).fetchone()
    seq = int(seq_row["n"])
    conn.execute(
        "INSERT INTO dye_timeline(lot_id,seq,event_kind,title,detail,occurred_at,actor) "
        "VALUES(?,?,?,?,?,?,?)",
        (lot_id, seq, event_kind, title, detail, utc_now(), actor),
    )


def preview_winding_gate(lot_id: int) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        return {"allowed": False, "reason": "纱批不存在"}
    moisture_check = moisture_over_limit_blocks_winding.check({"lot": lot})
    if lot["moisture_pct"] > MOISTURE_WINDING_CAP:
        return {
            "allowed": False,
            "reason": moisture_over_limit_blocks_winding.RULE_LABEL,
            "moisture_pct": lot["moisture_pct"],
            "pending_stub": moisture_check,
        }
    return {"allowed": True, "moisture_pct": lot["moisture_pct"]}


def record_winding_meters(
    lot_id: int,
    *,
    upper_meters: float,
    lower_meters: float,
    bobbin_aligned: bool,
    actor: str,
) -> dict[str, Any]:
    """同笔登记上下筒米数（甲写法）。

    上下筒在同一个数据库事务、同一笔对账记录内写入：
    - 对齐：影子账先落 aligned=1，正式米数对在同一事务内原子升正；
    - 不齐：整笔记废，正式上下筒栏零增，仅影子差额账留 aligned=0 的废笔。
    """
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    gate = preview_winding_gate(lot_id)
    if not gate.get("allowed"):
        raise ValueError(gate.get("reason", "禁上络筒"))
    if not bobbin_aligned:
        bobbin_misalign_blocks_meters.check({"lot_id": lot_id})
        raise ValueError(bobbin_misalign_blocks_meters.RULE_LABEL)

    txn_id = f"MET-{lot_id}-{utc_now()}"
    delta = meter_rule.meter_delta(upper_meters, lower_meters)
    aligned = meter_rule.is_aligned(upper_meters, lower_meters)
    now = utc_now()

    # 无论对齐与否，先在影子差额账留一套独立记录。
    # BEGIN IMMEDIATE 立即取写锁：并发同笔写入在此串行化，
    # 配合应用层「已有升正账」检查，保证一批同一时刻只有一笔正式米数对升正。
    with session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO meter_reconciliations"
            "(lot_id,txn_id,upper_meters,lower_meters,delta_meters,aligned,promoted,created_at) "
            "VALUES(?,?,?,?,?,?,0,?)",
            (lot_id, txn_id, upper_meters, lower_meters, delta, 1 if aligned else 0, now),
        )
        if not aligned:
            # 甲写法硬闸：对不齐则对账失败，整笔记废，正式米数对零增。
            append_timeline_event(
                conn,
                lot_id,
                "winding_void",
                "络筒米数对不齐记废",
                f"上筒 {upper_meters:.1f} m / 下筒 {lower_meters:.1f} m，"
                f"差额 {delta:.1f} m，影子账扣留 {txn_id}，正式米数对零增",
                actor,
            )
            conn.commit()
            raise meter_rule.MeterAlignmentError(meter_rule.RULE_LABEL)

        # 对齐：同一事务内把正式上下筒栏原子升正，并把影子记录标记升正。
        existing = conn.execute(
            "SELECT txn_id FROM meter_reconciliations "
            "WHERE lot_id=? AND promoted=1 LIMIT 1",
            (lot_id,),
        ).fetchone()
        if existing is not None:
            # 并发同笔写入：已有一笔正式米数对升正，本笔保持未升正并拒绝。
            raise meter_rule.MeterAlignmentError(
                f"{meter_rule.RULE_LABEL}：该批已有一笔升正的正式米数对"
            )
        conn.execute(
            "UPDATE meter_reconciliations SET promoted=1 WHERE txn_id=?",
            (txn_id,),
        )
        conn.execute(
            "UPDATE yarn_lots SET upper_meters=?, lower_meters=?, meters_txn_id=?, "
            "status=? WHERE id=?",
            (upper_meters, lower_meters, txn_id, "wound", lot_id),
        )
        append_timeline_event(
            conn,
            lot_id,
            "winding",
            "络筒米数入账",
            f"上筒 {upper_meters:.1f} m / 下筒 {lower_meters:.1f} m 同笔 {txn_id} 原子升正",
            actor,
        )

    alignment_stub = meter_rule.check(
        {"txn_id": txn_id, "upper": upper_meters, "lower": lower_meters}
    )
    return {
        "ok": True,
        "meters_txn_id": txn_id,
        "aligned": True,
        "meter_delta": 0.0,
        "alignment_stub": alignment_stub,
    }


def reject_split_head_write(lot_id: int, side: str) -> None:
    """争用硬闸：禁止只写上筒或只写下筒（两人各写一头的路径不存在）。"""
    meter_rule.reject_split_head({"lot_id": lot_id, "side": side})


def update_twist_point(lot_id: int, twist_cpm: float, actor: str) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    if lot.get("archived"):
        archived_lot_blocks_twist_edit.enforce({"lot_id": lot_id})
    with session() as conn:
        conn.execute(
            "UPDATE yarn_lots SET target_twist_cpm=? WHERE id=?",
            (twist_cpm, lot_id),
        )
        append_timeline_event(
            conn,
            lot_id,
            "twist",
            "捻度点调整",
            f"目标捻度改为 {twist_cpm:.2f} cpm",
            actor,
        )
    return {"ok": True, "target_twist_cpm": twist_cpm}


def attach_vat(lot_id: int, vat_code: str, actor: str) -> dict[str, Any]:
    lot = get_lot(lot_id)
    if not lot:
        raise ValueError("纱批不存在")
    cross_stub = lot_cross_vat_wrong_hang.check({"lot": lot, "vat_code": vat_code})
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET vat_code=? WHERE id=?", (vat_code, lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "vat_hang",
            "挂缸登记",
            f"染缸 {vat_code} 挂批 {lot['lot_code']}",
            actor,
        )
    return {"ok": True, "vat_code": vat_code, "cross_vat_stub": cross_stub}


def mark_finished_dual_stamp(lot_id: int, dye_ok: bool, cone_ok: bool, actor: str) -> dict[str, Any]:
    stub = finished_missing_dual_stamp.check({"dye_ok": dye_ok, "cone_ok": cone_ok})
    if not (dye_ok and cone_ok):
        raise ValueError(finished_missing_dual_stamp.RULE_LABEL)
    with session() as conn:
        conn.execute("UPDATE yarn_lots SET status=? WHERE id=?", ("finished", lot_id))
        append_timeline_event(
            conn,
            lot_id,
            "finish",
            "成品双戳齐全",
            "染色戳与络筒戳均已确认",
            actor,
        )
    return {"ok": True, "dual_stamp_stub": stub}


def lot_summary_cards() -> list[dict[str, Any]]:
    with session() as conn:
        rows = conn.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM yarn_lots GROUP BY status ORDER BY cnt DESC
            """
        ).fetchall()
    return [{"status": r["status"], "count": r["cnt"]} for r in rows]