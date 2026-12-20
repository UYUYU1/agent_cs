# -*- coding: utf-8 -*-
"""售后客服 Agent · 退款流程图（J3 第 7 小点）

三站一线：检查 → 审批（挂起）→ 落账
  ① 检查节点：四关全跑，只读不写
  ② 审批节点：interrupt 挂起，等人点头
  ③ 落账节点：两笔写 + 幂等键，只在批准后执行

执行顺序（python graph_demo.py）：
  ① 起流程（thread t1）→ 检查通过 → 审批节点挂起
  ② 打印挂起现场：钱没动、流水 0 条
  ③ 批"批准" → 恢复 → 落账 → 流水 1 条
  ④ 再跑一次同 request_id → 幂等键拦下，流水仍 1 条
  ⑤ 换 A1002 走"驳回" → 全程没动钱
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent))

from langgraph.graph import StateGraph, START, END          # ① 图的三件套：状态图、起点、终点
from langgraph.types import interrupt, Command             # ① 挂起 与 恢复指令
try:
    from langgraph.checkpoint.memory import MemorySaver    # ① 存档器（阶段 4 用过）
except ImportError:                                        #    新版改名，兼容一下
    from langgraph.checkpoint.memory import InMemorySaver as MemorySaver

from orders_db import ensure_db, DB_PATH
from tools import request_refund_tool, settle_refund_tool


class State(TypedDict, total=False):                       # ① 一张便签，节点之间靠它传话
    order_id: str
    user_id: str
    request_id: str
    check: dict          # 检查节点的结论
    decision: str        # 人工给的结论：批准 / 驳回
    result: dict         # 落账或驳回的最终结果


def check_node(state: State) -> dict:                      # ② 第一站：四关只读检查
    res = request_refund_tool(state["order_id"], state["user_id"])   # ② 调第二个工具
    return {"check": res}                                  # ② 结论写进便签，别的什么都不写


def route_after_check(state: State) -> str:                # ② 岔路：合格去审批，不合格直接结束
    return "approve" if state["check"]["status"] == "accepted" else "end"


def approval_node(state: State) -> dict:                   # ③ 第二站：挂起等人
    payload = state["check"]["data"]                       # ③ 把审批要看的材料准备好
    decision = interrupt({                                 # ③ ★流程停在这一行，等人★
        "order_id": payload["order_id"],
        "amount": payload["amount"],
        "note": payload.get("note", ""),
        "tip": "批准还是驳回？",
    })
    return {"decision": decision}                          # ③ 人给的答复写进便签


def settle_node(state: State) -> dict:                     # ④ 第三站：动钱
    if state["decision"] != "批准":                         # ④ 驳回 → 一分钱不动
        return {"result": {"status": "rejected_by_human",
                           "message": "审批驳回，未退款"}}
    res = settle_refund_tool(state["order_id"], state["request_id"])   # ④ 批准 → 落账
    return {"result": res}


builder = StateGraph(State)                                # ⑤ 开始搭图
builder.add_node("check", check_node)                      # ⑤ 三个节点
builder.add_node("approval", approval_node)
builder.add_node("settle", settle_node)
builder.add_edge(START, "check")                           # ⑤ 起点 → 检查
builder.add_conditional_edges("check", route_after_check,  # ⑤ 检查之后分岔
                              {"approve": "approval", "end": END})
builder.add_edge("approval", "settle")                     # ⑤ 审批 → 落账
builder.add_edge("settle", END)                            # ⑤ 落账 → 结束
graph = builder.compile(checkpointer=MemorySaver())        # ⑤ 编译（带存档，才能挂起恢复）


def n_refunds(oid: str) -> int:
    c = sqlite3.connect(DB_PATH)
    n = c.execute("SELECT COUNT(*) FROM refunds WHERE order_id=?", (oid,)).fetchone()[0]
    c.close()
    return n


if __name__ == "__main__":
    cfg = {"configurable": {"thread_id": "t1"}}            # ⑥ 一次会话一个存档号
    print("① 发起退款（必挂起）")
    out = graph.invoke({"order_id": "A1001", "user_id": "u001",
                        "request_id": "req_g_001"}, cfg)
    snap = graph.get_state(cfg)                            # ⑥ 看挂起现场
    print("   挂起处 =", snap.next, "｜流水条数 =", n_refunds("A1001"),
          "｜A1001 状态 =", sqlite3.connect(DB_PATH).execute(
              "SELECT status FROM orders WHERE order_id='A1001'").fetchone()[0])
    print("   审批人看到的内容 =", snap.tasks[0].interrupts[0].value)

    print("\n② 批准 → 恢复")
    out = graph.invoke(Command(resume="批准"), cfg)
    print("   结果 =", out["result"], "｜流水条数 =", n_refunds("A1001"))

    print("\n③ 同一笔申请再批一次")
    print("   结果 =", settle_refund_tool("A1001", "req_g_001").get("message"),
          "｜流水条数 =", n_refunds("A1001"))

    print("\n④ 换 A1002，人选择驳回")
    cfg2 = {"configurable": {"thread_id": "t2"}}
    graph.invoke({"order_id": "A1002", "user_id": "u001",
                  "request_id": "req_g_002"}, cfg2)
    out = graph.invoke(Command(resume="驳回"), cfg2)
    print("   结果 =", out["result"], "｜流水条数 =", n_refunds("A1002"))

    print("\n⑤ 恢复现场（删演示流水、A1001 改回 paid）")
    c = sqlite3.connect(DB_PATH)
    c.execute("DELETE FROM refunds WHERE request_id LIKE 'req_g_%'")
    c.execute("UPDATE orders SET status='paid' WHERE order_id='A1001'")
    c.commit()
    print("   A1001 状态 =", c.execute("SELECT status FROM orders WHERE order_id='A1001'").fetchone()[0])
    c.close()