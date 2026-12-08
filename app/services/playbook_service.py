"""套路库(示范样本)服务。
一条示范样本 = 一次商品咨询示范:客户问题 + 标准答案 + 这么答的原因(套路)。
服务时按问句检索过阈值的 top-k 样本，限制进入对话的文本量；总纲归纳仍取全量(recall_all)。
样本向量在新增或更新时计算并存库，避免每轮重复分词与哈希；检索仍会读取候选并逐条计算余弦。
vec_model 记录向量方法与版本，不同签名的向量先重算，防止在不兼容的特征空间中直接比较。
当前提供方按规则使用标准答案，检索相似度不等同于语言理解或事实核验。
"""
from __future__ import annotations
import json
import unicodedata
from typing import Any

from ..db import cursor
from .. import config
from ..knowledge import embedder


def add_sample(question: str, answer: str, note: str = "",
               source: str = "taught") -> int:
    vector, sig = embedder.embed(question)
    with cursor() as cur:
        cur.execute(
            "INSERT INTO playbook (question, answer, note, source, vector, vec_model) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (question, answer, note, source, json.dumps(vector), sig),
        )
        return cur.lastrowid


def list_samples(source: str | None = None) -> list[dict[str, Any]]:
    """列出示范样本;传入 source 时只返回该来源
    (taught 示范录入 / refine 实测纠偏 / ticket 工单补充)。"""
    with cursor() as cur:
        if source:
            cur.execute("SELECT * FROM playbook WHERE source=? ORDER BY id DESC", (source,))
        else:
            cur.execute("SELECT * FROM playbook ORDER BY id DESC")
        return [dict(r) for r in cur.fetchall()]


def recall_all() -> list[dict[str, Any]]:
    """召回全部样本(供总纲归纳用,需要看到所有示范)。"""
    with cursor() as cur:
        cur.execute("SELECT id, question, answer, note FROM playbook ORDER BY id")
        return [dict(r) for r in cur.fetchall()]


def _sample_vector(row: dict[str, Any], sig: str) -> list[float]:
    """按签名复用样本向量，缺失、不兼容或序列化损坏时重算并回写。
    采用读取时的懒迁移，避免为演示单独执行一次性全库转换；首次读取旧数据会承担转换耗时。
    签名需覆盖分词、哈希维度等影响向量含义的变化，仅检查长度无法发现这些差异。
    """
    if row.get("vector") and row.get("vec_model") == sig:
        try:
            return json.loads(row["vector"])
        except (json.JSONDecodeError, TypeError):
            pass
    vector, new_sig = embedder.embed(row["question"])
    with cursor() as cur:
        cur.execute("UPDATE playbook SET vector=?, vec_model=? WHERE id=?",
                    (json.dumps(vector), new_sig, row["id"]))
    return vector


def question_key(question: str) -> str:
    """忽略问句中的空白、标点和全角差异，用于同题版本选择。"""
    return "".join(c for c in unicodedata.normalize("NFKC", question).casefold()
                   if not c.isspace() and not unicodedata.category(c).startswith("P"))


def recall_topk(query: str, k: int) -> list[dict[str, Any]]:
    """按客户问句语义检索,返回最相关的 top-k 条样本(按相似度降序,带 score)。

    query 为空时退化为全量返回,避免空检索导致答不上。
    """
    with cursor() as cur:
        cur.execute("SELECT id, question, answer, note, source, vector, vec_model FROM playbook ORDER BY id")
        rows = [dict(r) for r in cur.fetchall()]
    # 同题纠偏替代示范；多次纠偏采用最新确认版本。旧记录保留供管理查看。
    active = {}
    for row in rows:
        key = question_key(row["question"])
        previous = active.get(key)
        rank = lambda r: (r["source"] == "refine", r["id"])
        if previous is None or rank(row) > rank(previous):
            active[key] = row
    rows = list(active.values())
    if not rows:
        return []
    if not (query or "").strip():
        return [{"id": r["id"], "question": r["question"], "answer": r["answer"],
                 "note": r["note"]} for r in rows]

    sig = embedder.signature()
    qvec, _ = embedder.embed(query)
    # 缓存省去样本向量生成，但仍需解析向量并全量扫描；查询开销依然随样本数增长。
    # 先过滤低相似度，再取 top-k，避免库里有记录就被当作本题已经命中。
    scored = []
    for r in rows:
        score = embedder.cosine(qvec, _sample_vector(r, sig))
        if score >= config.KB_HIT_THRESHOLD:
            scored.append((score, r))
    scored.sort(key=lambda x: (question_key(x[1]["question"]) == question_key(query),
                               x[0], x[1]["id"]), reverse=True)
    return [{"id": r["id"], "question": r["question"], "answer": r["answer"],
             "note": r["note"], "source": r["source"],
             "exact_match": question_key(r["question"]) == question_key(query),
             "score": round(score, 3)}
            for score, r in scored[:k]]


def update_sample(sample_id: int, question: str, answer: str, note: str) -> dict[str, Any]:
    vector, sig = embedder.embed(question)
    with cursor() as cur:
        cur.execute(
            "UPDATE playbook SET question=?, answer=?, note=?, vector=?, vec_model=? WHERE id=?",
            (question, answer, note, json.dumps(vector), sig, sample_id),
        )
    return {"ok": True}


def delete_sample(sample_id: int) -> dict[str, Any]:
    with cursor() as cur:
        cur.execute("DELETE FROM playbook WHERE id=?", (sample_id,))
    return {"ok": True}


def count() -> int:
    with cursor() as cur:
        cur.execute("SELECT COUNT(*) AS c FROM playbook")
        return cur.fetchone()["c"]
