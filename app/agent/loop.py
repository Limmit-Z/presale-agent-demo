"""Agent Loop 引擎。
核心循环:推理 → 选工具 → 调用 → 观察结果 → 再决策 → 终止。
内置边界控制(最大步数 / 超时),并全程记录轨迹用于前端可视化。
引擎只依赖 LLMProvider 抽象与 Tool 接口,与具体模型/工具实现解耦。
trace 用字典列表保留输入、决策与结果，便于定位错误案例。
步数限制约束重复调用；时间限制仅在轮次之间检查，不会中断正在阻塞的同步工具。
"""
from __future__ import annotations
import copy
import time
from dataclasses import dataclass, field
from typing import Any

from ..llm.base import LLMProvider
from .. import config
from .tools import build_registry


@dataclass
class LoopResult:
    reply: str
    trace: list[dict[str, Any]] = field(default_factory=list)
    handoff: bool = False
    ticket_id: int | None = None
    kb_hit: bool = False
    session_messages: list[dict[str, Any]] = field(default_factory=list)


class AgentLoop:
    def __init__(self, llm: LLMProvider):
        self.llm = llm
        self.tools = build_registry()

    def _tool_schemas(self) -> list[dict[str, Any]]:
        # 每步从当前 registry 取协议，运行中增减 self.tools 后，下一步即可看到新工具。
        # 缓存协议会让可执行工具与提供方看到的工具不一致；这里没有实现插件自动发现。
        return [t.schema() for t in self.tools.values()]

    def run(self, user_message: str,
            history: list[dict[str, Any]] | None = None,
            system: str | None = None) -> LoopResult:
        messages: list[dict[str, Any]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages += list(history or [])
        messages.append({"role": "user", "content": user_message})

        # 完整轨迹供前端展示及错误案例回放，避免只看最终答复而无法定位错误环节。
        trace: list[dict[str, Any]] = []
        handoff = False
        ticket_id: int | None = None
        # 命中与转人工分别记录：查到商品仍可能缺少某项参数，最后仍需人工核实。
        # 未做检索就直接 final 时保留 False，避免把“产出答复”误记为“检索命中”。
        # 目录列举、评价答复也可能不设置此信号；它只覆盖下方两类检索结果。
        kb_hit = False

        started = time.time()
        step = 0
        reply = "抱歉,系统繁忙,请稍后再试。"

        # 提供方若反复误判工具结果，循环会持续消耗调用时间；接远程模型时还会增加费用。
        # 6 步是演示经验预算：检索→查询→再检索→再查询→答复占 5 轮，再留 1 轮缓冲。
        # 这不是所有路径的长度保证；真实服务通常还配合单次请求超时与故障熔断。
        while step < config.MAX_LOOP_STEPS:
            # 超时检查使已超预算的对话不再开始下一轮，避免演示长时间等不到收尾。
            # 同步 tool.run 卡住时，执行权尚未回到这里；实际中断需工具自身设置超时。
            if time.time() - started > config.LOOP_TIMEOUT_SECONDS:
                reply = "处理超时,已为您转接人工客服。"
                trace.append({"step": step, "type": "final",
                              "content": "(超时,边界控制触发)"})
                break

            step += 1
            schemas = self._tool_schemas()

            # ① LLM 调用前:记录本步喂给模型的完整上下文(调试"上下文是什么")
            # 深拷贝防止后续追加 messages 时改写旧步骤，回放才对应当时的决策输入。
            trace.append({"step": step, "type": "llm_call",
                          "messages": copy.deepcopy(messages),
                          "available_tools": [t["name"] for t in schemas]})

            decision = self.llm.chat(messages, schemas)

            # ② LLM 返回后:记录模型原始决策(调试"模型决定做什么")
            trace.append({"step": step, "type": "llm_response",
                          "decision": decision.type,
                          "thought": decision.thought,
                          "tool_calls": [{"id": c.id, "name": c.name, "input": c.input}
                                         for c in decision.tool_calls],
                          "content": decision.content})

            # 记录"思考"
            if decision.thought:
                trace.append({"step": step, "type": "think",
                              "content": decision.thought})

            if decision.type == "final":
                reply = decision.content or ""
                trace.append({"step": step, "type": "final", "content": reply})
                messages.append({"role": "assistant", "content": reply})
                break

            # 一步可请求多个工具，但下面的 for 按顺序执行，并没有并行调度。
            # 按 assistant 发起调用、tool 携带 tool_call_id 回填的结构保留配对关系。
            calls = decision.tool_calls
            messages.append({
                "role": "assistant",
                "content": decision.thought or "",
                "tool_calls": [{"id": c.id, "name": c.name, "input": c.input}
                               for c in calls],
            })
            for call in calls:
                trace.append({"step": step, "type": "tool_call",
                              "tool": call.name, "input": call.input})
                tool = self.tools.get(call.name)
                try:
                    if tool is None:
                        result = {"error": f"未知工具:{call.name}"}
                    else:
                        result = tool.run(**(call.input or {}))
                # 将工具失败作为观测结果交回提供方，保留本轮上下文和已完成的步骤。
                # 向外抛出会跳过后续决策与轨迹返回；转成 error 后仍由步数和时间边界限制循环。
                except Exception as exc:  # 记录失败原因，不表示工具已被自动修复
                    result = {"error": f"工具 {call.name} 执行出错:{exc}"}

                is_error = isinstance(result, dict) and "error" in result
                trace.append({"step": step, "type": "tool_result",
                              "tool": call.name, "output": result,
                              "is_error": is_error})
                # name 供 mock 判断本轮某个工具是否已经执行，避免重复发起同一类查询。
                # 当前 mock 只按 name 索引结果，不计算参数指纹；同名多次调用会覆盖前次结果。
                # tool_call_id 则用于对齐真实工具调用协议，配对具体调用及其返回结果。
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "name": call.name, "result": result})

                # 旁路记录关键信号(用于指标与返回)
                if call.name == "handoff" and isinstance(result, dict):
                    handoff = True
                    ticket_id = result.get("ticket_id")
                if call.name == "product_search" and isinstance(result, dict):
                    kb_hit = kb_hit or bool(result.get("found"))
                if call.name == "recall_playbook" and isinstance(result, dict):
                    kb_hit = kb_hit or bool(result.get("count"))
        else:
            # while 正常结束(达到最大步数仍未 final)
            reply = "这个问题比较复杂,已为您转接人工客服跟进。"
            trace.append({"step": step, "type": "final",
                          "content": "(达到最大循环步数,边界控制触发)"})

        # 边界分支只结束循环并给出提示，没有实际执行 handoff，也不会在此补建工单。
        # 保留原始信号可避免把提示文案当作已转接事实；kb_hit 仍以工具返回结果为准。
        return LoopResult(reply=reply, trace=trace, handoff=handoff,
                          ticket_id=ticket_id, kb_hit=kb_hit,
                          session_messages=messages)
