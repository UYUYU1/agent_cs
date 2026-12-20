# -*- coding: utf-8 -*-
"""售后客服 Agent · 工具层（J3）

铁律：工具的返回必须带明确 status 字段，绝不返回裸 None / "" / []。
  查询类工具：hit（查到）/ empty（明确没有）/ error（自己坏了）
  动作类工具：accepted（受理待审批）/ rejected（拒绝+原因）/ error

模型拿到模糊信号就会开始编，所以状态必须明说、话要替它写好。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # ① 保证能找到同目录的 orders_db
from orders_db import ensure_db, query_order               # ① 复用建库 / 查单函数


def query_order_tool(order_id: str) -> dict:
    """工具 1 · 查订单（查询类三态：hit / empty / error）。"""
    try:
        conn = ensure_db()                                # ① 连库
        row = query_order(conn, order_id)                 # ② 查单（查无此单返回 None）
        if row is None:                                   # ③ None → empty 态
            return {"status": "empty", "data": None,
                    "message": f"没有找到订单 {order_id}"}
        return {"status": "hit", "data": row,             # ④ 查到 → hit
                "message": "查询成功"}
    except Exception as e:                                # ⑤ 意外 → error，错误原话带回
        return {"status": "error", "data": None,
                "message": f"订单库出错：{e}"}


def request_refund_tool(order_id: str, user_id: str) -> dict:
    """工具 2 · 申请退款（动作类三态：accepted / rejected / error）。

    四道关卡按固定顺序过，任何一道不过就当场拒绝、不再往下走：
      ① 单存在  ② 是你的单  ③ 没退过  ④ 状态允许
    注意：accepted 只是"受理，等人工审批"，本工具绝不真的动钱。
    """
    try:
        conn = ensure_db()                                 # ① 连库
        row = query_order(conn, order_id)                  # ② 先查单（关卡 1 的原料）

        # 关卡 1+2 合并：对陌生人，"不存在"和"不是你的单"必须说同一句话。
        # 分开说就等于告诉坏人"你猜的号是真的"，他能据此把真订单号筛出来（防枚举）。
        if row is None or row["user_id"] != user_id:       # 不存在 或 不是你的单 → 同一句话拒绝
            return {"status": "rejected", "data": None,
                    "message": "订单不存在或无权操作"}

        if row["status"] == "refunded":                    # 关卡 3：已经退过 → 拒绝（防重复退款）
            return {"status": "rejected", "data": None,
                    "message": f"订单 {order_id} 已退款，不能重复退款"}

        note = "已发货订单需先拒收快递" if row["status"] == "shipped" else ""   # 关卡 4：shipped 附提示
        return {                                           # 四关全过 → accepted，等人工审批
            "status": "accepted",
            "data": {                                      #    把审批要用的信息打包好
                "order_id": order_id,
                "amount": row["amount"],                   #    金额给审批人看
                "note": note,                              #    shipped 的提示也带上
            },
            "message": "退款申请已提交，等待人工审批",
        }
    except Exception as e:                                 # 意外 → error，不吞异常
        return {"status": "error", "data": None,
                "message": f"订单库出错：{e}"}


def query_refund_tool(order_id: str) -> dict:
    """工具 3 · 查退款进度（查询类三态：hit / empty / error）。

    注意：查的是 refunds 事件表，不是订单的 status 字段。
    表里还没记录就如实回 empty——"没有退款记录"本身就是有用信息。
    """
    try:
        conn = ensure_db()                                  # ① 连库（两张表都会就位）
        row = conn.execute(                                 # ② 查这张单最近的退款记录
            """
            SELECT order_id, amount, status, created_at
            FROM refunds WHERE order_id = ?
            ORDER BY refund_id DESC LIMIT 1                 -- ② 只取最新一条（一单可能多次申请）
            """,
            (order_id,),
        ).fetchone()
        if row is None:                                     # ③ 表里没记录 → empty，明说"没有"
            return {"status": "empty", "data": None,
                    "message": f"订单 {order_id} 暂无退款记录"}
        keys = ["order_id", "amount", "status", "created_at"]  # ④ 有记录 → hit，进度打包带回
        return {"status": "hit", "data": dict(zip(keys, row)),
                "message": "查询成功"}
    except Exception as e:                                  # ⑤ 意外 → error，原话带回
        return {"status": "error", "data": None,
                "message": f"订单库出错：{e}"}


def settle_refund_tool(order_id: str, request_id: str) -> dict:
    """工具 4 · 落账（审批通过后才调它，真正动钱的那一下）。

    三条硬规矩，缺一条就是事故：
      1. 两笔写捆在一个事务里：插流水 + 改订单状态，要么都成，要么都不算
      2. request_id 当幂等键：同一笔申请重复落账会被数据库直接拒掉
      3. 只改 status，不删不覆盖任何原始订单信息
    """
    import sqlite3                                        # ⑤ 只为接 IntegrityError 这一个异常

    conn = ensure_db()                                    # ① 连库
    try:
        row = query_order(conn, order_id)                 # ② 先确认单还在
        if row is None:
            return {"status": "rejected", "data": None,
                    "message": "订单不存在，无法落账"}

        conn.execute(                                     # ③ 写1：插流水（request_id 唯一，重放会被拒）
            """INSERT INTO refunds (order_id, request_id, amount, status)
               VALUES (?, ?, ?, 'paid')""",
            (order_id, request_id, row["amount"]),
        )
        conn.execute(                                     # ③ 写2：改档案标签（同一事务，还没提交）
            "UPDATE orders SET status = 'refunded' WHERE order_id = ?",
            (order_id,),
        )
        conn.commit()                                     # ③ 提交：这一刻两笔写一起落盘
        return {"status": "settled",                      # ④ 落账成功
                "data": {"order_id": order_id, "amount": row["amount"],
                         "request_id": request_id},
                "message": f"订单 {order_id} 已退款 {row['amount']} 元"}

    except sqlite3.IntegrityError as e:                   # ⑤ 幂等键撞了 = 这笔申请已经落过账
        conn.rollback()
        return {"status": "duplicate", "data": None,
                "message": f"这笔申请已处理过，不重复退款（{e}）"}

    except Exception as e:                                # ⑤ 其他意外：回滚，两笔写都不作数
        conn.rollback()
        return {"status": "error", "data": None,
                "message": f"落账失败已回滚：{e}"}


if __name__ == "__main__":
    print("查 A1001 →", query_order_tool("A1001"))          # 演示 hit
    print("查 A9999 →", query_order_tool("A9999"))          # 演示 empty
    print("退 A1001/u001 →", request_refund_tool("A1001", "u001"))   # 四关全过 → accepted
    print("退 A1003/u002 →", request_refund_tool("A1003", "u002"))   # 关卡 3 拦下（已退款）
    print("退 A1001/u002 →", request_refund_tool("A1001", "u002"))   # 关卡 1+2 拦下（统一话术）
    print("退 A9999/u001 →", request_refund_tool("A9999", "u001"))   # 关卡 1+2 拦下（统一话术）
    print("进度 A1001 →", query_refund_tool("A1001"))                # refunds 表是空的 → empty
    print("进度 A1003 →", query_refund_tool("A1003"))                # 订单状态是 refunded，但 refunds 表没记录 → 还是 empty
