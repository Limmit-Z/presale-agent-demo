"""本地 n-gram 特征哈希与余弦相似度，无网络请求或外部模型依赖。
持久化套路库向量采用固定 1024 维，便于统一序列化、版本校验和逐维计算。
本地小库顺序扫描无需 FAISS、ChromaDB 或额外数据库服务，减少离线演示的部署环节。
这是演示级实现；样本上千条以上时可评估 ANN 索引，并按延迟与召回效果决定替换时机。
稠密格式不保证更省空间或更快，短句中大量零值反而可能比稀疏表示占用更多存储。
"""
from __future__ import annotations
import hashlib
import math
from .embedding import _tokens

_LOCAL_DIM = 1024
_LOCAL_SIG = "local:hash-v1"


def _local_embed(text: str) -> list[float]:
    """本地特征哈希稠密向量(离线可跑,零依赖)。"""
    vec = [0.0] * _LOCAL_DIM
    for tok in _tokens(text):
        # 用稳定哈希(而非内置 hash),保证跨进程重启可复现,存库向量重启后仍可比对
        idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % _LOCAL_DIM
        vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec



def signature() -> str:
    """本地向量版本，供缓存校验使用。"""
    return _LOCAL_SIG


def embed(text: str) -> tuple[list[float], str]:
    """返回 (vector, signature)，调用方将向量与生成方法一起持久化。
    只有 vector 会丢失可复用性依据；分词、维度或向量方法变化时需同步更新签名。
    """
    return _local_embed(text), _LOCAL_SIG


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
