"""自进化闭环服务:答不上 → 生成工单 → 客服人员补充答案 → 进套路库 → 下次答对。
当前由客服确认后直接入库并关闭工单，没有独立的待审核队列。
指标从同一份对话事件记录聚合，便于观察补充知识后使用量、命中和转人工占比的变化。
"""
from __future__ import annotations
from typing import Any

from ..db import cursor
from . import playbook_service


# ---------- 工单(答不上的问题) ----------

def list_tickets(status: str | None = "open") -> list[dict[str, Any]]:
    with cursor() as cur:
        if status:
            cur.execute("SELECT * FROM tickets WHERE status=? ORDER BY id DESC", (status,))
        else:
            cur.execute("SELECT * FROM tickets ORDER BY id DESC")
        return [dict(r) for r in cur.fetchall()]


def teach_from_ticket(ticket_id: int, answer: str, note: str = "") -> dict[str, Any]:
    """针对工单补充"标准答案 + 套路" → 直接进套路库 → 关闭工单。"""
    with cursor() as cur:
        cur.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,))
        ticket = cur.fetchone()
        if not ticket:
            return {"ok": False, "error": "工单不存在"}
    sample_id = playbook_service.add_sample(ticket["question"], answer, note, source="ticket")
    with cursor() as cur:
        cur.execute("UPDATE tickets SET status='closed' WHERE id=?", (ticket_id,))
    return {"ok": True, "sample_id": sample_id}


# ---------- 统计看板 ----------

def metrics() -> dict[str, Any]:
    """返回知识规模、使用量与两类事件的计数和占比。
    kb_count/total_chats 表示规模与使用量；handoff_count/handoff_rate 表示转人工次数与占比。
    kb_hit_count/kb_hit_rate 表示检索命中且未转人工的次数与占比，不等同于回答准确率。
    转人工也可能是客户主动要求，不能把它直接解释成未命中率。
    """
    with cursor() as cur:
        # 聚合全部 metrics_log，跨会话展示整个演示使用周期，避免单轮 0/1 掩盖累计变化。
        # 这里没有时间窗口，是累计统计而非滑动统计；也没有历史趋势序列。
        # 保留次数与占比可同时看到样本量和转人工率的变化，但占比下降不证明修订具有因果效果。
        cur.execute("SELECT COUNT(*) AS c FROM metrics_log")
        total = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) AS c FROM metrics_log WHERE handoff=1")
        handoff = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(*) AS c FROM metrics_log WHERE hit_kb=1")
        hit = cur.fetchone()["c"]
    kb_count = playbook_service.count()
    return {
        "kb_count": kb_count,
        "total_chats": total,
        "handoff_count": handoff,
        "handoff_rate": round(handoff / total, 3) if total else 0.0,
        "kb_hit_count": hit,
        "kb_hit_rate": round(hit / total, 3) if total else 0.0,
    }
