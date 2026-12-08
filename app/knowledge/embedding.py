"""轻量本地 embedding(零外部依赖,离线可跑)。
中文按字符二元组(n-gram)，英文与数字按词计数，构造稀疏 TF 向量并计算余弦相似度。
工具内即时比对只保留出现过的特征，短文本不必展开成固定长度数组。
embedder.py 则用稠密哈希向量持久化套路库；两种表示分工不同，不能据此断言稠密总是更快更省。
两者共享分词方式，但哈希存在特征碰撞，所得相似度并非通用语义置信度。
小目录可直接扫描，无需向量数据库；样本上千条以上时可评估 ANN，按查询延迟与召回效果取舍。
"""
from __future__ import annotations
import math
import re

_ASCII_RE = re.compile(r"[a-z0-9]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _tokens(text: str) -> list[str]:
    text = (text or "").lower().strip()
    tokens: list[str] = []
    # 英文/数字整词
    tokens.extend(_ASCII_RE.findall(text))
    # 中文字符二元组
    cjk = "".join(_CJK_RE.findall(text))
    if len(cjk) == 1:
        tokens.append(cjk)
    else:
        tokens.extend(cjk[i:i + 2] for i in range(len(cjk) - 1))
    return tokens


def embed(text: str) -> dict[str, float]:
    """返回稀疏 TF 向量 {token: 频次}。"""
    vec: dict[str, float] = {}
    for t in _tokens(text):
        vec[t] = vec.get(t, 0.0) + 1.0
    return vec


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    common = set(a) & set(b)
    dot = sum(a[t] * b[t] for t in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
