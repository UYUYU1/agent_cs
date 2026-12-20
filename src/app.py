# -*- coding: utf-8 -*-
"""售后客服 Agent · HTTP 接口（J3 最后一小点）

四个门：
  POST /refund                 提交退款申请 → 要么挂起等审批(202)，要么直接拒(404/409)
  POST /approve                审批人批复（批准/驳回）→ 落账或结束
  GET  /refund/{order_id}      查退款进度
  GET  /healthz                健康检查（只证明进程活着）

超时：每次跑图给 10 秒，超了返回 504 + TIMEOUT，绝不让请求无限挂着。
错误码：404 单不存在 / 409 重复退款 / 504 超时 / 500 内部错误
"""
from __future__ import annotations

import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from langgraph.types import Command

from graph_demo import graph                      # ① 复用上一步编译好的图（带存档）
from tools import query_refund_tool               # ① 复用查进度工具
from retrievers import search, load_docs            # ① 复用 J2 检索层（三态在 search 里判）
from generator import answer_question             # ① 复用“念纸条”的人（只在 hit 时叫它）
from metrics import new_request_id, record_metric  # ① 复用 J4 的小票账本：给请求编号 + 追加一张小票

CITE_PATTERN = re.compile(r"\[([A-Z]-\d{3})\]")   # ①【引用】样式：方括号里 大写字母-三位数字，如 [D-001]
NO_INFO_PHRASE = "资料里没有提到"                  # ①【拒答】模型认怂时的标志话术（generator.py 的规矩）

app = FastAPI(title="售后客服 Agent")
POOL = ThreadPoolExecutor(max_workers=4)          # ① 用一个线程池来"限时"跑图
TIMEOUT_S = 10                                    # ① 跑图最多等 10 秒


def run_with_timeout(fn, *args, **kwargs):        # ② 限时执行：超时就抛 TimeoutError
    fut = POOL.submit(fn, *args, **kwargs)
    return fut.result(timeout=TIMEOUT_S)


class RefundReq(BaseModel):                       # ③ 请求体：三个字段都得给
    order_id: str
    user_id: str
    request_id: str


class ApproveReq(BaseModel):
    request_id: str                               # 用申请号当存档号，天然一一对应
    decision: str                                 # 批准 / 驳回


@app.get("/healthz")                              # ④ 健康检查：能返回就说明进程活着
def healthz():
    return {"ok": True}


@app.post("/refund")                              # ⑤ 提交退款
def refund(req: RefundReq):
    cfg = {"configurable": {"thread_id": req.request_id}}
    try:
        run_with_timeout(graph.invoke, {
            "order_id": req.order_id,
            "user_id": req.user_id,
            "request_id": req.request_id,
        }, cfg)
    except FutureTimeout:
        raise HTTPException(status_code=504, detail={"code": "TIMEOUT",
                                                     "message": "处理超时，请稍后重试"})
    except Exception as e:
        raise HTTPException(status_code=500, detail={"code": "INTERNAL", "message": str(e)})

    snap = graph.get_state(cfg)
    if snap.next:                                 # ⑥ 还停在图里 = 挂起，等审批
        return JSONResponse(status_code=202, content={
            "status": "pending_approval",
            "thread_id": req.request_id,
            "approval": snap.tasks[0].interrupts[0].value,
        })

    check = snap.values.get("check", {})           # ⑦ 图走完了 = 检查没过
    # 注意：这里不区分"单不存在"和"不是你的单"——状态码本身也是回答，
    # 404 和 409 分开回，等于把工具层做好的统一话术又拆穿了（枚举漏洞）。
    raise HTTPException(status_code=409, detail={"code": "REJECTED",
                                                 "message": check.get("message")})


@app.post("/approve")                             # ⑧ 审批人批复
def approve(req: ApproveReq):
    cfg = {"configurable": {"thread_id": req.request_id}}
    snap = graph.get_state(cfg)                   # ⑧ 先查有没有这笔申请的存档
    if not snap.values:                           # ⑧ 没有 → 申请号编错，或从没提交过
        raise HTTPException(status_code=404, detail={"code": "UNKNOWN_REQUEST",
                                                     "message": "没有这笔退款申请"})
    if not snap.next:                             # ⑧ 图已经走完 = 这笔申请早有结论
        raise HTTPException(status_code=409, detail={"code": "ALREADY_DECIDED",
                                                     "message": "这笔申请已处理过，不能重复审批"})
    try:
        out = run_with_timeout(graph.invoke, Command(resume=req.decision), cfg)
    except FutureTimeout:
        raise HTTPException(status_code=504, detail={"code": "TIMEOUT",
                                                     "message": "审批处理超时"})
    except Exception as e:
        raise HTTPException(status_code=500, detail={"code": "INTERNAL", "message": str(e)})

    result = out.get("result", {})
    if result.get("status") == "duplicate":        # ⑨ 幂等键撞了 → 409
        raise HTTPException(status_code=409, detail={"code": "ALREADY_SETTLED",
                                                     "message": result.get("message")})
    return {"http": 200, "status": result.get("status"), "result": result}


class AskReq(BaseModel):                          # ③ 请求体：一个问题
    question: str


@app.post("/ask")                                 # ⑤-a 问政策：收问题 → 检索 → 照三态回话
def ask(req: AskReq):
    request_id = new_request_id()                 # ⑤-a1【小票】给这条请求编个短号，每条小票都带着它对日志
    t_all = time.perf_counter()                   # ⑤-a2【延迟·总表起点】整条请求的秒表按下
    res = search(req.question)                    # ⑤-b 调 J2 检索（粗筛 → 版本消解 → rerank）
    retrieval_ms = round(res["ms"], 1)            # ⑤-b1【延迟】search() 里已量好检索段耗时，直接拿来用
    hits = [{"id": h.id, "title": h.title,
             "vec_score": round(h.vec_score, 3),
             "rerank_score": None if h.rerank_score is None else round(h.rerank_score, 3)}
            for h in res["hits"][:3]]             # ⑤-c 只回前 3 条候选，够看就行

    if res["status"] == "empty":                  # ⑤-d 低于 0.5 → 明说没查到，不进模型
        total_ms = round((time.perf_counter() - t_all) * 1000, 1)      # ⑤-d2【延迟】出口前停总表
        record_metric(request_id=request_id, endpoint="/ask", route="empty",   # ⑤-d1【路由】走的是 empty 出口
                      retrieval_ms=retrieval_ms, generation_ms=None, total_ms=total_ms,
                      refused=True, refuse_reason="empty")               # ⑤-d3【拒答】没查到=老实认怂
        return JSONResponse(status_code=200, content={
            "status": "empty", "best_score": round(res["best_score"], 3),
            "message": "没有查到相关资料", "hits": [],
            "ms": round(res["ms"], 1)})

    if res["status"] == "uncertain":              # ⑤-e 0.5~0.6 → 回答但必须带"不确定"标记
        total_ms = round((time.perf_counter() - t_all) * 1000, 1)      # ⑤-e2【延迟】出口前停总表
        record_metric(request_id=request_id, endpoint="/ask", route="uncertain",  # ⑤-e1【路由】走的 uncertain 出口
                      retrieval_ms=retrieval_ms, generation_ms=None, total_ms=total_ms,
                      refused=True, refuse_reason="uncertain")           # ⑤-e3【拒答】转人工=认怂，原因=uncertain
        return JSONResponse(status_code=200, content={
            "status": "uncertain", "best_score": round(res["best_score"], 3),
            "message": "找到的资料不太匹配，建议转人工", "hits": hits,
            "ms": round(res["ms"], 1)})

    # ⑤-f ≥0.6 → 命中：先挑纸条，再把够像的递给人念成带引用的人话
    top = res["hits"][:3]                         # ⑤-g 只看前 3 名候选
    picked = [h for h in top                      # ⑤-h 挑纸条：rerank 分 ≥ 0.5 的才要（不沾边的挡在门外）
              if h.rerank_score is not None and h.rerank_score >= 0.5]
    if not picked:                                # ⑤-i 都没过线（少见）→ 至少留最像的那 1 张
        picked = top[:1]
    retrieved_ids = [h.id for h in picked]        # ⑤-h1【引用】真递给模型的纸条编号（比对基准）
    doc_map = {d.id: d for d in load_docs()}      # ⑤-j 纸条原文不在 Hit 里，按编号回资料库取
    passages = [(h.id, doc_map[h.id].text) for h in picked]
    t_gen = time.perf_counter()                   # ⑤-k0【延迟·生成表起点】调模型前按下
    answer = answer_question(req.question, passages)  # ⑤-k 寄出去：规矩 + 纸条 + 问题 → 一句话
    generation_ms = round((time.perf_counter() - t_gen) * 1000, 1)   # ⑤-k2【延迟】停生成表
    cited_ids = list(dict.fromkeys(CITE_PATTERN.findall(answer)))    # ⑤-k3【引用】抓回答里 [字母-三位数字]
    invalid_citations = [c for c in cited_ids if c not in retrieved_ids]  # ⑤-k4【引用】不在递纸清单里的=乱引
    model_refused = NO_INFO_PHRASE in answer      # ⑤-k5【拒答】命中后模型说"资料里没有提到"=认怂
    total_ms = round((time.perf_counter() - t_all) * 1000, 1)        # ⑤-k6【延迟】出口前停总表
    record_metric(request_id=request_id, endpoint="/ask", route="hit",   # ⑤-k1【路由】走到这里 = 命中出口
                  retrieved_ids=retrieved_ids, cited_ids=cited_ids,
                  invalid_citations=invalid_citations,                 # ⑤-k7【引用】三栏上小票
                  refused=model_refused,                               # ⑤-k8【拒答】模型认怂才算拒答
                  refuse_reason="model_says_no_info" if model_refused else None,
                  retrieval_ms=retrieval_ms, generation_ms=generation_ms,
                  total_ms=total_ms)                                   # ⑤-k9【延迟】三段耗时上小票
    return JSONResponse(status_code=200, content={  # ⑤-l 纸条原样留底，答案多一句 answer
        "status": "hit", "best_score": round(res["best_score"], 3),
        "answer": answer,
        "message": "查询成功", "hits": hits, "ms": round(res["ms"], 1)})


@app.get("/refund/{order_id}")                    # ⑩ 查进度
def progress(order_id: str):
    res = query_refund_tool(order_id)
    if res["status"] == "error":
        raise HTTPException(status_code=500, detail={"code": "INTERNAL",
                                                     "message": res["message"]})
    return {"http": 200, **res}