"""对话服务:维护会话上下文、驱动 Agent Loop、记录指标。
将会话管理与工具循环分开，HTTP 路由只传入问题和会话标识，不承担提供方或存储细节。
仅把客户问题与最终答复带入后续轮次，避免旧工具结果被当作本轮查询依据。
"""
from __future__ import annotations
from typing import Any

from ..agent.loop import AgentLoop, LoopResult
from ..llm.mock_provider import MockLLMProvider
from ..llm.base import LLMProvider
from ..db import cursor

# 演示只有单实例，进程内字典省去额外会话服务；重启后上下文消失，多进程之间也不共享。
# 真实系统多实例通常使用 Redis 或数据库共享会话，否则同一客户切到另一实例会丢失上下文。
_SESSIONS: dict[str, list[dict[str, Any]]] = {}


def _build_provider() -> LLMProvider:
    """集中构建提供方，便于将来在此承接 config.LLM_PROVIDER 的选择逻辑。
    当前固定返回 mock，不读取该配置选择实现；改环境变量不会自动获得真实模型能力。
    """
    return MockLLMProvider()


_LOOP = AgentLoop(_build_provider())


def effective_system_prompt() -> str:
    """组合技术流程、店铺规范和套路总纲，供后台查看与当前对话使用。
    每轮读取后台最新设定，避免缓存使已保存的修改延迟生效；真实系统可结合短 TTL 与失效通知。
    提示词被传入提供方，但当前规则桩不会据此解释任意自然语言规则。
    """
    from . import settings_service
    parts = [_BASE_PROMPT]
    parts.append(
        "\n\n【业务设定(客服人员维护店铺服务规范，回答须有商品或已审核知识依据)】\n"
        + settings_service.get_directive()
    )
    summary = settings_service.get_summary().strip()
    if summary:
        parts.append(
            "\n\n【套路总纲(已确认的商品咨询应答原则;"
            "recall_playbook 取到的样本仅作具体话术参照,与本总纲冲突时以本总纲为准)】\n"
            + summary
        )
    return "".join(parts)


# 三层提示词分开维护：此处是少变的技术层固定人设与工具流程。
# settings_service.DEFAULT_DIRECTIVE 及后台保存值承载运营维护的店铺规范。
# playbook summary 承载样本沉淀的套路总纲，避免业务变化时连固定流程一起重写。
# 当前总纲通过首次构建或重新归纳合并备注，并非每次新增样本都自动刷新。
_BASE_PROMPT = """
你是一名电商商品咨询客服，先回应客户关心的参数、适用性和售后问题。
可用工具：
- recall_playbook：检索资深客服示范过的应答话术与已审核答案。
- product_search：查询商品名称、品牌、价格、规格、材质、场景、保修和亮点。
- product_reviews：按城市、用户画像检索使用评价，评价仅作体验参考。
- handoff：信息不足、政策未确认或客户要求人工时生成工单。
工作流程：
1. 先调用 recall_playbook 查找相关示范，再按需查询商品或评价。
2. 商品参数以 product_search 结果为准，不因知识库为空而跳过商品查询。
3. 只使用相关且可核实的信息；支付、发货、订单进度等政策未知时转人工。
4. 结合上下文确认具体商品、预算、使用环境或肤质，不编造物流与优惠承诺。
5. 没有相关示范和商品依据时必须 handoff，不能套用无关答案。
6. 简洁自然地回复，不向客户展示内部工具名。
示范问答：
客户问：这款扫地机器人 X1 能翻越 2 cm 门槛吗？
客服答：商品参数标注最高可越过 2 cm 门槛，实际效果受门槛形状和地面条件影响。
客户问：油皮能用这款清润平衡精华吗？
客服答：这款面向油性、混合性肤质，质地清爽；敏感肌建议先做局部测试。
客户问：订单什么时候发货？
客服答：目前没有可核实的订单发货信息，我为您转接人工核实。
客户问：扫地机器人 X1 有上海用户的使用评价吗？
客服答：可参考同类家庭的使用体验，评价不代表您家的实际清洁效果。
"""


def handle_chat(message: str, session_id: str = "demo") -> LoopResult:
    # system 每轮由 Loop 注入最新的 effective_system_prompt(总纲/业务设定实时生效),
    # 会话存储只保留纯对话轮次。
    history = _SESSIONS.get(session_id, [])

    result = _LOOP.run(message, history=history, system=effective_system_prompt())

    # 只把用户与最终回复(不含中间的 tool_calls / tool 消息)落进会话上下文
    _SESSIONS[session_id] = [
        m for m in result.session_messages
        if m.get("role") == "user"
        or (m.get("role") == "assistant" and not m.get("tool_calls"))
    ]

    _log_metrics(session_id, message, result)
    return result


def _log_metrics(session_id: str, question: str, result: LoopResult) -> None:
    # 看板命中统计要求“检索有结果且未转人工”，与 Loop 中保留的原始检索信号口径不同。
    # 避免查到部分资料但仍无法回答时，把该轮记成成功的知识命中。
    hit = 1 if (result.kb_hit and not result.handoff) else 0
    with cursor() as cur:
        cur.execute(
            "INSERT INTO metrics_log (session_id, question, hit_kb, handoff) VALUES (?, ?, ?, ?)",
            (session_id, question, hit, 1 if result.handoff else 0),
        )


def reset_session(session_id: str = "demo") -> None:
    _SESSIONS.pop(session_id, None)


def refine_reply(question: str, reply: str, feedback: str, session_id: str = "demo",
                 revised_reply: str = "") -> str:
    """Preview a human correction without changing knowledge or conversation history."""
    revised = revised_reply.strip()
    if not question.strip() or not revised:
        raise ValueError("请填写修正后的回复；离线演示不能仅根据点评自动改写答案。")
    if revised == reply.strip():
        raise ValueError("答案尚未修改，请填写修正后的回复。")
    return revised


def commit_refinement(question: str, answer: str, feedback: str) -> dict:
    """客服确认后才把纠偏结果固化为可检索样本，并合并进总纲。
    source=refine 使其与常规示范、工单补充分开展示，便于检查答案的形成来源。
    与预览分成两个入口，避免每次点评都立即改变后续客户能检索到的内容。
    """
    from . import playbook_service
    note = "(实测纠偏)" + feedback if feedback else "(实测纠偏)"
    sample_id = playbook_service.add_sample(question, answer, note, source="refine")
    summary = regenerate_summary()
    return {"ok": True, "sample_id": sample_id, "summary": summary}


_EMPTY_SUMMARY = "套路库还是空的。去『示范录入模式』录入几条示范,我就能帮你归纳出套路总纲了。"


def induce_playbook(existing: str = "") -> str:
    """离线合并已确认规则与商品咨询样本备注，保留人工编辑。"""
    from . import playbook_service
    samples = playbook_service.recall_all()
    if not samples:
        return existing.strip() or _EMPTY_SUMMARY
    rules = [existing.strip()] if existing.strip() else [
        "先核对商品参数，再说明适用场景；政策或订单信息不足时转人工。"
    ]
    for sample in samples:
        note = (sample.get("note") or "").strip()
        if note and not any(note in rule for rule in rules):
            rules.append("补充参考：" + note)
    return "\n".join(rules)


def get_or_build_summary() -> str:
    """返回已保存的总纲;若从未生成过,则首次自动归纳并存下来(保留后续编辑)。"""
    from . import settings_service
    saved = settings_service.get_summary()
    if saved.strip():
        return saved
    fresh = induce_playbook()
    if fresh and fresh != _EMPTY_SUMMARY:
        settings_service.set_summary(fresh)
    return fresh


def regenerate_summary() -> str:
    """状态合并:以人工确认的现有应答原则为基础,融合全部样本,重新归纳并保存。"""
    from . import settings_service
    merged = induce_playbook(existing=settings_service.get_summary())
    if merged and merged != _EMPTY_SUMMARY:
        settings_service.set_summary(merged)
    return merged
