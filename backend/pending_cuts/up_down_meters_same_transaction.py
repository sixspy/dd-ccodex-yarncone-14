"""裁切：上筒米数与下筒米数须同笔对齐（甲写法）。

正确性口径（择一，禁止与乙写法混用）：
- 上筒米数与下筒米数必须在同一数据库事务、同一笔记录内写入；
- 上下筒对不齐则对账失败，整笔记废，正式米数对零增；
- 废笔只允许落到独立的影子差额账（meter_reconciliations），
  轧平并原子升正前不得改动 yarn_lots 的正式上下筒栏；
- 禁止拆成两笔各写一头（无单头写入生产路径）。
"""

from __future__ import annotations

from typing import Any

RULE_LABEL = "上筒米数与下筒米数须同笔对齐"
SPLIT_HEAD_LABEL = "禁止拆笔：上筒与下筒米数只能同笔对齐写入"


class MeterAlignmentError(ValueError):
    """上下筒米数对不齐：对账失败，整笔记废。"""


def meter_delta(upper: float, lower: float) -> float:
    return round(float(upper) - float(lower), 6)


def is_aligned(upper: float, lower: float) -> bool:
    """同一笔内两头必须严格相等，差额 20 米即判不齐。"""
    return float(upper) == float(lower)


def check(context: dict[str, Any] | None = None) -> dict[str, Any]:
    ctx = context or {}
    upper = ctx.get("upper")
    lower = ctx.get("lower")
    if upper is None or lower is None:
        aligned = False
        delta: float | None = None
    else:
        delta = meter_delta(upper, lower)
        aligned = is_aligned(float(upper), float(lower))
    return {
        "status": "enforced",
        "rule": RULE_LABEL,
        "module": "up_down_meters_same_transaction",
        "aligned": aligned,
        "meter_delta": delta,
        "context": ctx,
    }


def enforce(context: dict[str, Any]) -> None:
    """硬闸：同笔上下筒不相等即抛 MeterAlignmentError，调用方整笔回滚。"""
    upper = context.get("upper")
    lower = context.get("lower")
    if upper is None or lower is None or not is_aligned(float(upper), float(lower)):
        raise MeterAlignmentError(RULE_LABEL)


def reject_split_head(context: dict[str, Any] | None = None) -> None:
    """硬闸：任何只写单头（上筒或下筒）的路径一律拒绝。"""
    raise MeterAlignmentError(SPLIT_HEAD_LABEL)
