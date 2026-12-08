"""SQLite 初始化与轻量读写封装。
标准库即可访问单文件数据库，离线演示无需额外部署数据库进程。
真实系统多实例通常使用 Postgres 等共享存储；cursor() 可保留调用边界，但 SQL 与驱动仍需适配。
playbook 存知识、tickets 存待办、metrics_log 存事件、settings 存配置，读写频率和生命周期不同。
分表便于按各自查询增加索引，规模扩大后再独立评估归档或分区；本演示不实现分片。
库中还保留 knowledge 与 kb_audit 两张兼容旧结构的表，当前闭环使用 playbook 与 tickets。
"""
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from .config import DB_PATH


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def cursor() -> Iterator[sqlite3.Cursor]:
    # 每次操作独立持有连接，正常退出时提交，最终关闭，避免调用方漏关连接。
    # 跨多个 cursor() 的业务步骤不是一个原子事务，本演示没有统一事务编排。
    conn = get_conn()
    try:
        cur = conn.cursor()
        yield cur
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                context TEXT,
                status TEXT NOT NULL DEFAULT 'open',  -- open | answered | closed
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS kb_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ticket_id INTEGER,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',  -- pending | approved | rejected
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS knowledge (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                vector TEXT NOT NULL,                  -- JSON 序列化的稀疏向量
                source TEXT NOT NULL DEFAULT 'seed',   -- seed | human
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS playbook (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                question TEXT NOT NULL,                 -- 客户问题(示范)
                answer TEXT NOT NULL,                   -- 标准答案/话术
                note TEXT,                              -- 这么答的原因/套路
                source TEXT NOT NULL DEFAULT 'taught',  -- taught(示范录入) | ticket(工单补充)
                vector TEXT,                            -- 问题的向量(JSON list[float]),供 top-k 语义检索
                vec_model TEXT,                         -- 生成该向量的后端签名,后端切换时据此重算
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
            """
        )
        # 兼容旧库:老 playbook 表可能没有向量列,缺失则补上(不影响已有数据)
        existing_cols = {row["name"] for row in cur.execute("PRAGMA table_info(playbook)")}
        if "vector" not in existing_cols:
            cur.execute("ALTER TABLE playbook ADD COLUMN vector TEXT")
        if "vec_model" not in existing_cols:
            cur.execute("ALTER TABLE playbook ADD COLUMN vec_model TEXT")
        # 兼容旧库:早期「实测纠偏」样本混存为 source='taught'(仅靠 note 前缀区分),
        # 迁移为独立的 source='refine',使已示范话术与纠错数据可分开管理与展示。
        cur.execute(
            "UPDATE playbook SET source='refine' "
            "WHERE source='taught' AND note LIKE '(实测纠偏)%'"
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        # SQLite 没有独立的布尔存储类型，标志约定为整数 0/1，WHERE ... = 1 的统计口径直观。
        # 其他数据库也可存整型标志；当前表没有 CHECK 约束，合法取值由写入端约定保证。
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS metrics_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                question TEXT,
                hit_kb INTEGER NOT NULL DEFAULT 0,
                handoff INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
            """
        )
