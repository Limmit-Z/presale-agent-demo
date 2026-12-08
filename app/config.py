"""全局配置。
把调用预算与检索参数集中在这里，避免调整演示行为时到各个工具里寻找散落的常量。
环境变量在模块导入时读取；修改配置后重启服务，才能让已有实例使用新值。
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data.db"
STATIC_DIR = BASE_DIR / "static"

# 从 .env 读取演示配置(文件不存在时静默跳过)
load_dotenv(BASE_DIR / ".env")

# Agent Loop 边界控制
MAX_LOOP_STEPS = 6          # 单次对话内最多循环步数,防死循环
LOOP_TIMEOUT_SECONDS = 30   # 单次对话超时

# 知识库检索:命中阈值(余弦相似度),低于此值视为"未命中"。
# 0.45 是本地 n-gram 演示的经验取值，用于排除低相关候选，不代表经标注集验证的通用分界。
# 更换向量方法或问句分布后，通常依据相关/无关问答样本重新校准，不能直接沿用数值。
KB_HIT_THRESHOLD = 0.45
KB_TOP_K = 3

# 套路库(playbook)每次只召回最相关的 top-k 条样本，避免全量内容淹没本题依据。
# 默认 5 条是在候选覆盖与上下文长度之间的演示经验值，并非经过搜索得到的最优参数。
# 允许 .env 覆盖，便于用不同样本量比较检索效果；当前 mock 通常只读取第一条可用答案。
PLAYBOOK_TOP_K = int(os.getenv("PLAYBOOK_TOP_K", "5"))

# 本演示仅提供离线 mock 实现；环境变量入口保留部署配置的固定位置。
# 将来增加提供方时可沿用此项，但当前构建函数固定返回 mock，修改变量不会切换实现。
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "mock")
