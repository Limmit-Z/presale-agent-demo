"""店铺服务规范：商品事实、咨询语气和售后边界，由客服人员维护。"""
from __future__ import annotations

from ..db import cursor

_KEY = "business_directive"
_SUMMARY_KEY = "playbook_summary"


def _get(key: str, default: str = "") -> str:
    with cursor() as cur:
        cur.execute("SELECT value FROM settings WHERE key=?", (key,))
        row = cur.fetchone()
    return row["value"] if row else default


def _set(key: str, value: str) -> None:
    with cursor() as cur:
        cur.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )

DEFAULT_DIRECTIVE = (
    "【语气】简洁、友好，先直接回应客户的问题，再补充必要条件。\n"
    "【商品事实】价格、规格、成分、材质和保修以商品目录为准，不编造优惠。\n"
    "【适用建议】按使用环境、肤质、尺寸或预算给建议；不保证个人效果。\n"
    "【订单服务】支付方式、发货时间和订单状态没有明确依据时转人工核实。\n"
    "【评价】演示评价仅供体验参考，不当作真实购买证明或统一效果保证。"
)


def get_directive() -> str:
    return _get(_KEY, DEFAULT_DIRECTIVE)


def set_directive(text: str) -> dict:
    _set(_KEY, text)
    return {"ok": True}


def get_summary() -> str:
    """已保存的套路总纲(可能被客服人员手动改写过);空串表示还没生成过。"""
    return _get(_SUMMARY_KEY, "")


def set_summary(text: str) -> dict:
    _set(_SUMMARY_KEY, text)
    return {"ok": True}
