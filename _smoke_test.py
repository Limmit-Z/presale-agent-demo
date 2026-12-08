"""独立冒烟测试：临时服务与数据库，不读写项目演示数据。"""
import json
import os
from pathlib import Path
import socket
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent


def run_checks(base):
    def call(path, payload=None, method="POST"):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def chat(question):
        result = call("/api/chat", {"message": question, "session_id": "smoke"})
        used = [step["tool"] for step in result["trace"] if step["type"] == "tool_call"]
        assert not any(step.get("is_error") for step in result["trace"]), result
        print(f"Q: {question}\n工具链: {used}\nA: {result['reply']}")
        return result, used

    with urllib.request.urlopen(base, timeout=5) as response:
        assert "AI 商品咨询客服" in response.read().decode("utf-8")
    for asset in ("app.js", "style.css"):
        with urllib.request.urlopen(base + "/static/" + asset, timeout=5) as response:
            assert response.status == 200
    result, used = chat("扫地机器人 X1 能翻多高的门槛？")
    assert "product_search" in used and not result["handoff"]
    assert "2 cm" in result["reply"] and "地面条件" in result["reply"]
    result, used = chat("这款精华油皮能用吗？")
    assert "product_search" in used and not result["handoff"]
    assert "油性" in result["reply"] and "局部测试" in result["reply"]
    result, used = chat("上海养猫用户对扫地机器人 X1 的评价怎么样？")
    assert "product_reviews" in used and "上海" in result["reply"]
    assert not result["handoff"]
    # 已有其他话术时，也不能把无关问题当作已知答案。
    call("/api/teach", {"question": "清润平衡精华适合什么肤质？",
                        "answer": "适合油性、混合性肤质，敏感肌先做局部测试。",
                        "note": "按成分与肤质给出有边界的使用建议。"})
    result, used = chat("订单什么时候发货？")
    assert result["handoff"] and "handoff" in used
    result, used = chat("扫地机器人 X1 能自动上下楼梯吗？")
    assert result["handoff"], "未知商品能力不能根据商品存在就肯定回答"
    question = "你们支持货到付款吗？"
    result, used = chat(question)
    assert result["handoff"] and result["ticket_id"]
    before = call("/api/metrics", method="GET")
    answer = "目前不支持货到付款，请使用在线支付。"
    saved = call(f"/api/tickets/{result['ticket_id']}/teach",
                 {"answer": answer, "note": "经人工确认的支付政策。"})
    assert saved["ok"]
    tickets = call("/api/tickets?status=closed", method="GET")
    assert any(ticket["id"] == result["ticket_id"] for ticket in tickets)
    replay, used = chat(question)
    assert not replay["handoff"] and replay["reply"] == answer
    after = call("/api/metrics", method="GET")
    assert after["kb_count"] == before["kb_count"] + 1
    assert after["handoff_rate"] < before["handoff_rate"]
    assert after["kb_hit_count"] == before["kb_hit_count"] + 1
    print("metrics:", after)

    # 复现同题示范与纠偏冲突：预览不生效，确认后替代旧答案（含标点差异）。
    shipping = "订单什么时候发货"
    old = "一般工作日48小时内，非工作时间72小时"
    corrected = "请问您是否需要紧急发货？"
    call("/api/teach", {"question": shipping, "answer": old})
    assert chat(shipping)[0]["reply"] == old
    payload = {"question": shipping + "？", "reply": old,
               "feedback": "先询问是否需要紧急发货", "session_id": "smoke"}
    for invalid in ("", "  ", old):
        try:
            call("/api/refine", {**payload, "revised_reply": invalid})
        except urllib.error.HTTPError as exc:
            assert exc.code == 422
        else:
            raise AssertionError("空答案或未修改的答案不应被当作修正")
    preview = call("/api/refine", {**payload, "revised_reply": corrected})
    assert preview["reply"] == corrected
    assert chat(shipping)[0]["reply"] == old, "预览不能提前修改知识库"
    call("/api/refine/commit", {"question": shipping + "？", "answer": corrected,
                               "feedback": payload["feedback"], "original_reply": old})
    assert chat(shipping)[0]["reply"] == corrected
    latest = "请问您的期望收货时间是什么时候？"
    call("/api/refine/commit", {"question": shipping, "answer": latest})
    call("/api/teach", {"question": shipping, "answer": old})
    result, _ = chat(shipping + "？")
    assert result["reply"] == latest, "最新纠偏应优先于旧纠偏和示范"
    recalled = next(s["output"] for s in result["trace"]
                    if s["type"] == "tool_result" and s["tool"] == "recall_playbook")
    assert sum(s["question"].rstrip("？") == shipping for s in recalled["samples"]) == 1
    product_question = "扫地机器人 X1 能翻多高的门槛？"
    product_revision = "最高可越过2厘米门槛，请先确认门槛形状与地面条件。"
    call("/api/refine/commit", {"question": product_question, "answer": product_revision})
    assert chat(product_question)[0]["reply"] == product_revision
    assert "吸力" in chat("扫地机器人 X1 吸力是多少？")[0]["reply"]
    assert chat("转人工客服")[0]["handoff"]


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    # 先覆盖配置，再导入服务，所有连接仅指向临时数据库。
    bootstrap = (
        "import os,sys; from pathlib import Path; from app import config; "
        "config.DB_PATH = Path(sys.argv[1]); "
        "config.DB_PATH.with_suffix('.pid').write_text(str(os.getpid())); "
        "import uvicorn; uvicorn.run('app.main:app', host='127.0.0.1', "
        "port=int(sys.argv[2]), log_level='error')"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "LLM_PROVIDER": "mock"}
    with tempfile.TemporaryDirectory(prefix="ecommerce-smoke-") as directory:
        temp = Path(directory)
        with (temp / "server.log").open("w+", encoding="utf-8") as log:
            process = subprocess.Popen(
                [sys.executable, "-B", "-c", bootstrap, str(temp / "test.db"), str(port)],
                cwd=ROOT, env=env, stdout=log, stderr=log,
            )
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("临时服务启动失败")
                    try:
                        with urllib.request.urlopen(base, timeout=1):
                            break
                    except (urllib.error.URLError, TimeoutError):
                        time.sleep(0.1)
                else:
                    raise RuntimeError("临时服务启动超时")
                run_checks(base)
            except Exception:
                log.seek(0)
                print(log.read())
                raise
            finally:
                if process.poll() is None:
                    pid_file = temp / "test.pid"
                    if os.name == "nt" and pid_file.exists():
                        # 结束本次启动的实际服务进程，虚拟环境启动器随之退出。
                        os.kill(int(pid_file.read_text()), signal.SIGTERM)
                    else:
                        process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    print("ALL PASSED")


if __name__ == "__main__":
    main()
