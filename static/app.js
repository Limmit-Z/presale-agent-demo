const $ = (sel) => document.querySelector(sel);
const api = async (url, opts) => {
  const response = await fetch(url, opts);
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "操作失败，请检查输入后重试。");
  return data;
};
const post = (url, body) =>
  api(url, { method: "POST", headers: { "Content-Type": "application/json" },
             body: body ? JSON.stringify(body) : undefined });
const put = (url, body) =>
  api(url, { method: "PUT", headers: { "Content-Type": "application/json" },
             body: JSON.stringify(body) });
const del = (url) => api(url, { method: "DELETE" });

const SESSION = "demo";
// 示范样本来源:分开管理已示范话术 / 纠错数据 / 工单补充
const SOURCE_LABEL = { taught: "示范录入", refine: "实测纠偏", ticket: "工单补充" };
const srcLabel = (s) => SOURCE_LABEL[s] || "示范录入";
const QUICK = [
  "扫地机器人 X1 能翻越 2 厘米的门槛吗？",
  "这款精华油皮能用吗？",
  "订单什么时候发货？",
  "上海养猫用户对扫地机器人 X1 的评价怎么样？",
  "你们支持货到付款吗？",
];

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---------- Tab 切换 ----------
document.querySelectorAll(".tab").forEach((t) => {
  t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((x) => x.classList.remove("active"));
    t.classList.add("active");
    $("#tab-" + t.dataset.tab).classList.add("active");
    if (t.dataset.tab === "review") loadReview();
    refreshMetrics();
  });
});

// ---------- 示范录入模式开关 ----------
async function resetChat() {
  await post("/api/session/reset?session_id=" + SESSION);
  $("#messages").innerHTML = "";
  renderTrace([]);
}

$("#teach-toggle").addEventListener("change", async (e) => {
  const on = e.target.checked;
  $("#teach-box").classList.toggle("show", on);
  $("#ask-box").classList.toggle("hidden", on);
  $("#mode-hint").textContent = on
    ? "示范录入模式:填写「问题 + 答案 + 原因」,把套路沉淀给 AI。"
    : "客户视角:提问,看 AI 按你沉淀的套路回答。";
  // 切换模式=开始一段全新测试:清掉旧上下文,并让最新总纲/设定生效
  await resetChat();
  if (on) loadTaught();
});

// 示范录入模式里展示"已录入"的清单,避免重复录入
async function loadTaught() {
  const list = await api("/api/playbook");
  $("#taught-count").textContent = list.length;
  const box = $("#taught-list");
  box.innerHTML = list.length ? "" : '<div class="empty">还没有录入任何示范。</div>';
  list.forEach((k) => {
    const el = document.createElement("div");
    el.className = "taught-item";
    el.innerHTML = `<div class="tq">${escapeHtml(k.question)}</div>` +
      (k.note ? `<div class="tn">套路:${escapeHtml(k.note)}</div>` : "");
    box.appendChild(el);
  });
}

// ---------- 聊天 ----------
function addMessage(text, who, handoff) {
  const div = document.createElement("div");
  div.className = "msg " + who + (handoff ? " handoff" : "");
  div.textContent = text;
  $("#messages").appendChild(div);
  $("#messages").scrollTop = $("#messages").scrollHeight;
}

// AI 回复(带「纠偏 / 固化」能力)。question=触发这条回复的客户问题。
function addBotMessage(text, opts = {}) {
  const { handoff = false, question = null, revised = false, feedback = "" } = opts;
  const wrap = document.createElement("div");
  wrap.className = "msg bot" + (handoff ? " handoff" : "");

  if (revised) {
    const badge = document.createElement("div");
    badge.className = "revised-badge";
    badge.textContent = "↻ 修正答案预览 · 尚未保存";
    wrap.appendChild(badge);
  }
  const content = document.createElement("div");
  content.textContent = text;
  wrap.appendChild(content);

  if (!handoff && question) {
    const bar = document.createElement("div");
    bar.className = "msg-actions";

    const refineBtn = document.createElement("button");
    refineBtn.className = "mini-btn";
    refineBtn.textContent = "✍️ 纠偏";
    refineBtn.onclick = () => openRefineBox(wrap, question, text);
    bar.appendChild(refineBtn);

    if (revised) {
      const commitBtn = document.createElement("button");
      commitBtn.className = "mini-btn ok";
      commitBtn.textContent = "✅ 固化为套路";
      commitBtn.onclick = async () => {
        commitBtn.disabled = true;
        commitBtn.textContent = "固化中…";
        try {
          await post("/api/refine/commit", { question, answer: text, feedback,
            original_reply: opts.originalReply || "" });
          commitBtn.textContent = "已保存 ✓ 同题优先使用此答案";
          wrap.querySelector(".revised-badge").textContent = "✓ 修正答案已保存";
          refreshMetrics();
          if ($("#teach-toggle").checked) loadTaught();
        } catch (error) {
          commitBtn.disabled = false;
          commitBtn.textContent = "重试保存修正答案";
          alert(error.message);
        }
      };
      bar.appendChild(commitBtn);
    }
    wrap.appendChild(bar);
  }

  $("#messages").appendChild(wrap);
  $("#messages").scrollTop = $("#messages").scrollHeight;
}

function openRefineBox(wrap, question, reply) {
  if (wrap.querySelector(".refine-box")) return;
  const box = document.createElement("div");
  box.className = "refine-box";
  const ta = document.createElement("textarea");
  ta.placeholder = "纠偏原因（选填），例如：先确认是否需要加急";
  ta.setAttribute("aria-label", "纠偏原因");
  const hint = document.createElement("div");
  hint.className = "mode-hint";
  hint.textContent = "离线演示不会自动理解点评。请填写实际要回复客户的新答案，预览后再确认保存；备注不会自动生成多轮问答流程。";
  const answer = document.createElement("textarea");
  answer.setAttribute("aria-label", "修正后的回复");
  answer.placeholder = "修正后的回复（必填），例如：请问您是否需要紧急发货？";
  answer.value = reply;
  const errorMessage = document.createElement("div");
  errorMessage.setAttribute("role", "alert");
  const btns = document.createElement("div");
  btns.className = "refine-btns";
  const submit = document.createElement("button");
  submit.className = "mini-btn ok";
  submit.textContent = "预览修正答案";
  const cancel = document.createElement("button");
  cancel.className = "mini-btn";
  cancel.textContent = "取消";
  cancel.onclick = () => box.remove();
  submit.onclick = async () => {
    const fb = ta.value.trim();
    const revisedReply = answer.value.trim();
    if (!revisedReply || revisedReply === reply.trim()) {
      errorMessage.textContent = "请修改答案正文，仅填写点评不会改变回复。";
      answer.focus();
      return;
    }
    submit.disabled = true;
    submit.textContent = "生成预览…";
    try {
      const r = await post("/api/refine",
        { question, reply, feedback: fb, revised_reply: revisedReply, session_id: SESSION });
      box.remove();
      addBotMessage(r.reply, { question, revised: true, feedback: fb, originalReply: reply });
    } catch (error) {
      errorMessage.textContent = error.message;
      submit.disabled = false;
      submit.textContent = "预览修正答案";
    }
  };
  btns.appendChild(submit);
  btns.appendChild(cancel);
  box.appendChild(hint);
  box.appendChild(answer);
  box.appendChild(ta);
  box.appendChild(errorMessage);
  box.appendChild(btns);
  wrap.appendChild(box);
  answer.focus();
}

// 把一条内部 message 渲染成便于调试阅读的摘要行
function fmtMessage(m) {
  const role = m.role || "?";
  if (role === "assistant" && Array.isArray(m.tool_calls) && m.tool_calls.length) {
    const calls = m.tool_calls
      .map((c) => `${c.name}(${JSON.stringify(c.input || {})})`)
      .join(", ");
    const th = m.content ? ` 「${m.content}」` : "";
    return `[assistant → 调用]${th} ${calls}`;
  }
  if (role === "tool") {
    return `[tool:${m.name}] ${JSON.stringify(m.result)}`;
  }
  return `[${role}] ${m.content || ""}`;
}

function renderTrace(trace) {
  const box = $("#trace");
  box.innerHTML = "";
  if (!trace || !trace.length) {
    box.innerHTML = '<div class="trace-empty">无轨迹</div>';
    return;
  }
  const labels = {
    llm_call: "🧠 LLM 调用(上下文)",
    llm_response: "🧠 LLM 决策",
    think: "💭 思考",
    tool_call: "🔧 调用工具",
    tool_result: "📦 工具结果",
    final: "✅ 最终回复",
  };
  trace.forEach((s) => {
    const el = document.createElement("div");
    let cls = "tstep " + s.type;
    if (s.type === "tool_result" && s.is_error) cls += " error";
    el.className = cls;

    let inner = `<div class="k">第${s.step}步 · ${labels[s.type] || s.type}${s.tool ? " · " + s.tool : ""}</div>`;

    // ① LLM 调用:展示可用工具 + 可折叠的完整上下文(喂给模型的 messages)
    if (s.type === "llm_call") {
      if (s.available_tools) {
        inner += `<div class="sub">可用工具:${escapeHtml(s.available_tools.join(", "))}</div>`;
      }
      const msgs = s.messages || [];
      const lines = msgs.map((m) => escapeHtml(fmtMessage(m))).join("\n");
      inner += `<details><summary>查看完整上下文(${msgs.length} 条消息)</summary><pre>${lines}</pre></details>`;
    }

    // ② LLM 决策:展示模型这一步决定"调工具"还是"直接回复"
    if (s.type === "llm_response") {
      if (s.decision === "tool_call" && s.tool_calls && s.tool_calls.length) {
        const names = s.tool_calls.map((c) => c.name).join(", ");
        inner += `<div class="sub">决策:调用工具 → ${escapeHtml(names)}${s.tool_calls.length > 1 ? "(并行)" : ""}</div>`;
        inner += `<pre>tool_calls ${escapeHtml(JSON.stringify(s.tool_calls))}</pre>`;
      } else {
        inner += `<div class="sub">决策:直接回复(结束循环)</div>`;
        if (s.content) inner += `<pre>${escapeHtml(s.content)}</pre>`;
      }
    }

    if (s.type !== "llm_call" && s.type !== "llm_response" && s.content) {
      inner += `<div>${escapeHtml(s.content)}</div>`;
    }
    if (s.input) inner += `<pre>入参 ${escapeHtml(JSON.stringify(s.input))}</pre>`;
    if (s.output) {
      inner += `<pre>出参 ${escapeHtml(JSON.stringify(s.output))}</pre>`;
      if (s.is_error) inner += `<div class="err-hint">⚠️ 工具返回错误 → Agent 将据此自纠错(下一步重新决策)</div>`;
    }
    el.innerHTML = inner;
    box.appendChild(el);
  });
}

async function send() {
  const input = $("#input");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  addMessage(text, "user");
  renderTrace([{ step: 0, type: "think", content: "Agent 正在思考……" }]);
  const res = await post("/api/chat", { message: text, session_id: SESSION });
  addBotMessage(res.reply, { handoff: res.handoff, question: text });
  renderTrace(res.trace);
  refreshMetrics();
}

$("#send").addEventListener("click", send);
$("#input").addEventListener("keydown", (e) => { if (e.key === "Enter") send(); });
$("#reset").addEventListener("click", resetChat);

// ---------- 示范录入提交 ----------
$("#teach-btn").addEventListener("click", async () => {
  const question = $("#t-question").value.trim();
  const answer = $("#t-answer").value.trim();
  const note = $("#t-note").value.trim();
  if (!question || !answer) return alert("请至少填写「客户问题」和「标准答案」");
  await post("/api/teach", { question, answer, note });
  addMessage(`已学会:「${question}」`, "bot");
  $("#t-question").value = ""; $("#t-answer").value = ""; $("#t-note").value = "";
  refreshMetrics();
  loadTaught();
});

// 快捷问句
const quickBox = $("#quick");
QUICK.forEach((q) => {
  const b = document.createElement("button");
  b.textContent = q;
  b.onclick = () => {
    if ($("#teach-toggle").checked) { $("#t-question").value = q; return; }
    $("#input").value = q; send();
  };
  quickBox.appendChild(b);
});

// ---------- 指标 ----------
async function refreshMetrics() {
  const m = await api("/api/metrics");
  $("#m-kb").textContent = m.kb_count;
  $("#m-chats").textContent = m.total_chats;
  $("#m-handoff").textContent = (m.handoff_rate * 100).toFixed(0) + "%";
  $("#m-hit").textContent = (m.kb_hit_rate * 100).toFixed(0) + "%";
}

// ---------- 套路库快速查看 ----------
async function openKbModal() {
  const list = await api("/api/playbook");
  const box = $("#kb-list");
  box.innerHTML = "";
  if (!list.length) {
    box.innerHTML = '<div class="empty">套路库还是空的,去「示范录入模式」录入第一条示范吧~</div>';
    $("#kb-modal").classList.add("show");
    return;
  }
  const groups = [
    { key: "taught", title: "🎓 已示范话术" },
    { key: "refine", title: "✍️ 实测纠偏" },
    { key: "ticket", title: "📮 工单补充" },
  ];
  groups.forEach((g) => {
    const items = list.filter((k) => (k.source || "taught") === g.key);
    if (!items.length) return;
    const head = document.createElement("div");
    head.className = "kb-group-head";
    head.textContent = `${g.title}(${items.length})`;
    box.appendChild(head);
    items.forEach((k) => {
      const c = document.createElement("div");
      c.className = "kb-item";
      c.innerHTML = `
        <div class="q">${escapeHtml(k.question)}</div>
        <div class="answer-box">${escapeHtml(k.answer)}</div>
        ${k.note ? `<div class="note-box">套路:${escapeHtml(k.note)}</div>` : ""}
        <div class="meta">#${k.id} · ${srcLabel(k.source)} · ${escapeHtml(k.created_at || "")}</div>`;
      box.appendChild(c);
    });
  });
  $("#kb-modal").classList.add("show");
}
$("#m-kb-card").addEventListener("click", openKbModal);
$("#kb-close").addEventListener("click", () => $("#kb-modal").classList.remove("show"));
$("#kb-modal").addEventListener("click", (e) => {
  if (e.target.id === "kb-modal") $("#kb-modal").classList.remove("show");
});

// ---------- AI 归纳的套路总纲 ----------
$("#summary-btn").addEventListener("click", async () => {
  $("#sum-text").value = "";
  $("#sum-text").placeholder = "AI 正在归纳套路总纲……";
  $("#sum-status").textContent = "";
  $("#sum-modal").classList.add("show");
  const r = await api("/api/playbook/summary");
  $("#sum-text").value = r.summary || "";
});
$("#sum-save").addEventListener("click", async () => {
  await put("/api/playbook/summary", { text: $("#sum-text").value });
  $("#sum-status").textContent = "已保存 ✓";
  setTimeout(() => ($("#sum-status").textContent = ""), 1500);
});
$("#sum-regen").addEventListener("click", async () => {
  $("#sum-status").textContent = "AI 正在合并归纳(保留你的改写)……";
  const r = await post("/api/playbook/summary/regenerate");
  $("#sum-text").value = r.summary || "";
  $("#sum-status").textContent = "已重新归纳 ✓";
  setTimeout(() => ($("#sum-status").textContent = ""), 1500);
});
$("#sum-close").addEventListener("click", () => $("#sum-modal").classList.remove("show"));
$("#sum-modal").addEventListener("click", (e) => {
  if (e.target.id === "sum-modal") $("#sum-modal").classList.remove("show");
});

// ---------- 完整系统提示词(只读) ----------
$("#prompt-btn").addEventListener("click", async () => {
  $("#prompt-text").textContent = "加载中……";
  $("#prompt-modal").classList.add("show");
  const r = await api("/api/settings/system-prompt");
  $("#prompt-text").textContent = r.prompt || "(无内容)";
});
$("#prompt-close").addEventListener("click", () => $("#prompt-modal").classList.remove("show"));
$("#prompt-modal").addEventListener("click", (e) => {
  if (e.target.id === "prompt-modal") $("#prompt-modal").classList.remove("show");
});

// ---------- AI 业务设定 ----------
async function loadDirective() {
  const r = await api("/api/settings/directive");
  $("#directive").value = r.directive || "";
}
$("#save-directive").addEventListener("click", async () => {
  const btn = $("#save-directive");
  await put("/api/settings/directive", { text: $("#directive").value });
  const old = btn.textContent;
  btn.textContent = "已保存 ✓";
  setTimeout(() => (btn.textContent = old), 1500);
});

// ---------- 后台:工单 + 套路库管理 ----------
async function loadReview() {
  loadDirective();
  // 工单
  const tickets = await api("/api/tickets?status=open");
  const tbox = $("#tickets");
  tbox.innerHTML = tickets.length ? "" : '<div class="empty">暂无未学会的问题。去咨询页问一个尚未沉淀答案的问题试试~</div>';
  tickets.forEach((t) => {
    const c = document.createElement("div");
    c.className = "card";
    c.innerHTML = `
      <div class="q">${escapeHtml(t.question)}</div>
      <div class="meta">工单 #${t.id} · ${t.created_at}</div>
      <textarea placeholder="标准答案 / 话术…"></textarea>
      <textarea placeholder="这么答的原因 / 套路(可选)…"></textarea>
      <div class="actions"><button class="btn-primary">审核并入库</button></div>`;
    const [ans, note] = c.querySelectorAll("textarea");
    c.querySelector("button").onclick = async () => {
      if (!ans.value.trim()) return alert("请先填写标准答案");
      await post(`/api/tickets/${t.id}/teach`, { answer: ans.value.trim(), note: note.value.trim() });
      loadReview(); refreshMetrics();
    };
    tbox.appendChild(c);
  });

  // 套路库:按来源分开展示(已示范话术 / 纠错数据 / 工单补充)
  const samples = await api("/api/playbook");
  const groups = {
    taught: { box: $("#samples-taught"), cnt: $("#cnt-taught") },
    refine: { box: $("#samples-refine"), cnt: $("#cnt-refine") },
    ticket: { box: $("#samples-ticket"), cnt: $("#cnt-ticket") },
  };
  const emptyHint = {
    taught: '<div class="empty">还没有已示范话术。去「示范录入模式」录入几条示范~</div>',
    refine: '<div class="empty">还没有实测纠偏记录。在咨询页对回复点「纠偏」并「固化为套路」即可产生。</div>',
    ticket: '<div class="empty">还没有工单补充。</div>',
  };
  Object.entries(groups).forEach(([key, g]) => {
    const items = samples.filter((s) => (s.source || "taught") === key);
    g.cnt.textContent = items.length;
    g.box.innerHTML = items.length ? "" : emptyHint[key];
    items.forEach((s) => g.box.appendChild(renderSampleCard(s)));
  });
}

// 渲染一张可编辑/删除的示范样本卡片
function renderSampleCard(s) {
  const c = document.createElement("div");
  c.className = "card";
  c.innerHTML = `
    <input class="s-q" value="${escapeHtml(s.question)}" />
    <textarea class="s-a">${escapeHtml(s.answer)}</textarea>
    <textarea class="s-n" placeholder="套路 / 原因">${escapeHtml(s.note || "")}</textarea>
    <div class="meta">#${s.id} · ${srcLabel(s.source)} · ${escapeHtml(s.created_at || "")}</div>
    <div class="actions">
      <button class="btn-ok">保存修改</button>
      <button class="btn-reject">删除</button>
    </div>`;
  const [save, remove] = c.querySelectorAll("button");
  save.onclick = async () => {
    save.disabled = true;
    const res = await put(`/api/playbook/${s.id}`, {
      question: c.querySelector(".s-q").value.trim(),
      answer: c.querySelector(".s-a").value.trim(),
      note: c.querySelector(".s-n").value.trim(),
    });
    save.disabled = false;
    if (res && res.ok) {
      save.textContent = "已保存 ✓";
      setTimeout(() => { save.textContent = "保存修改"; }, 1500);
    } else {
      alert("保存失败,请重试");
    }
  };
  remove.onclick = async () => {
    if (!confirm("确定删除这条套路?")) return;
    await del(`/api/playbook/${s.id}`); loadReview(); refreshMetrics();
  };
  return c;
}

refreshMetrics();
