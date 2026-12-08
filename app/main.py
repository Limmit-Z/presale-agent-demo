"""FastAPI 入口:商品咨询、示范录入(套路库)、工单、统计,以及前端静态页。
路由只处理请求与响应的衔接，业务判断交给服务层，便于在离线测试中复用相同流程。
启动时初始化数据库，使首次打开页面即可操作；真实系统通常用版本化迁移管理结构演进。
"""
from __future__ import annotations
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .db import init_db
from .models import (ChatRequest, ChatResponse, TeachRequest,
                     TicketTeachRequest, SampleUpdate, DirectiveUpdate,
                     SummaryUpdate, RefineRequest, RefineCommitRequest)
from .services import (chat_service, review_service, playbook_service,
                       settings_service)

app = FastAPI(title="AI 商品咨询客服 · Agent Loop + 自进化闭环")


@app.on_event("startup")
def _startup() -> None:
    # 将建表放在服务开始接收请求之前，避免首次查询因缺表失败，也无需用户手动运行初始化脚本。
    # 演示兼容逻辑随启动执行，范围有限；它不是通用数据库迁移框架。
    init_db()


# ---------- 咨询(客户视角) ----------
# 客户咨询：发送问题与重置会话，内部工具选择由对话服务驱动。

@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    result = chat_service.handle_chat(req.message, req.session_id or "demo")
    return ChatResponse(
        reply=result.reply,
        handoff=result.handoff,
        ticket_id=result.ticket_id,
        trace=result.trace,
    )


@app.post("/api/session/reset")
def reset_session(session_id: str = "demo") -> dict:
    chat_service.reset_session(session_id)
    return {"ok": True}


# ---------- 实测纠偏(点评式纠偏) ----------
# 客服纠偏：先查看修订结果，再决定是否固化，避免未确认答案立即进入知识库。

@app.post("/api/refine")
def refine(req: RefineRequest) -> dict:
    """校验并预览客服提供的修正答案。"""
    try:
        revised = chat_service.refine_reply(req.question, req.reply, req.feedback,
                                            req.session_id, req.revised_reply)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"reply": revised}


@app.post("/api/refine/commit")
def refine_commit(req: RefineCommitRequest) -> dict:
    """把纠偏结果固化为套路样本,并自动合并进总纲。"""
    if not req.question.strip() or not req.answer.strip():
        raise HTTPException(status_code=422, detail="问题和修正后的答案不能为空。")
    if req.original_reply and req.answer.strip() == req.original_reply.strip():
        raise HTTPException(status_code=422, detail="答案尚未修改，请填写修正后的回复。")
    return chat_service.commit_refinement(req.question.strip(), req.answer.strip(), req.feedback)


# ---------- 示范录入 / 套路库(示范样本) ----------
# 客服示范录入：维护标准答案与原因，并查看、编辑由样本沉淀的套路总纲。

@app.post("/api/teach")
def teach(req: TeachRequest) -> dict:
    sample_id = playbook_service.add_sample(req.question, req.answer, req.note)
    return {"ok": True, "sample_id": sample_id}


@app.get("/api/playbook")
def get_playbook(source: str | None = None) -> list[dict]:
    """示范样本列表;可选 source 过滤:taught(示范录入)/ refine(实测纠偏)/ ticket(工单补充)。"""
    return playbook_service.list_samples(source)


@app.get("/api/playbook/summary")
def playbook_summary() -> dict:
    """套路总纲:返回已保存版本(可被客服人员改写);首次访问自动归纳并保存。"""
    return {"summary": chat_service.get_or_build_summary()}


@app.put("/api/playbook/summary")
def save_playbook_summary(req: SummaryUpdate) -> dict:
    """客服人员手动改写总纲并保存。"""
    return settings_service.set_summary(req.text)


@app.post("/api/playbook/summary/regenerate")
def regenerate_playbook_summary() -> dict:
    """状态合并:保留客服人员改写,融合全部样本重新归纳。"""
    return {"summary": chat_service.regenerate_summary()}


@app.put("/api/playbook/{sample_id}")
def update_playbook(sample_id: int, req: SampleUpdate) -> dict:
    return playbook_service.update_sample(sample_id, req.question, req.answer, req.note)


@app.delete("/api/playbook/{sample_id}")
def delete_playbook(sample_id: int) -> dict:
    return playbook_service.delete_sample(sample_id)


# ---------- 工单(答不上的问题) → 补充答案 ----------
# 工单处理：客服查看待办并确认补充答案，让下一次相同问题有可检索依据。

@app.get("/api/tickets")
def get_tickets(status: str | None = "open") -> list[dict]:
    return review_service.list_tickets(status)


@app.post("/api/tickets/{ticket_id}/teach")
def teach_ticket(ticket_id: int, req: TicketTeachRequest) -> dict:
    return review_service.teach_from_ticket(ticket_id, req.answer, req.note)


# ---------- AI 业务设定(全局人设/语气/铁律) ----------
# 业务设定：运营独立维护店铺规则，并查看规则与固定流程合成后的提示词。

@app.get("/api/settings/directive")
def get_directive() -> dict:
    return {"directive": settings_service.get_directive()}


@app.put("/api/settings/directive")
def put_directive(req: DirectiveUpdate) -> dict:
    return settings_service.set_directive(req.text)


@app.get("/api/settings/system-prompt")
def get_system_prompt() -> dict:
    """完整生效的系统提示词(技术流程 + 业务设定),供客服人员查看。"""
    return {"prompt": chat_service.effective_system_prompt()}


# ---------- 统计 ----------
# 后台统计：从同一事件记录查看知识规模、咨询量与转人工占比，避免各页面各算一套。

@app.get("/api/metrics")
def get_metrics() -> dict:
    return review_service.metrics()


# ---------- 前端 ----------
# 演示页面：前后端由同一服务提供，浏览器打开一个地址即可访问界面和接口。

@app.get("/")
def index() -> FileResponse:
    return FileResponse(config.STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")
