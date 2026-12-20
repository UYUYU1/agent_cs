# -*- coding: utf-8 -*-
"""事务演示：两笔写绑一捆，中途炸了必须整体回滚。

执行顺序：
  ① 开事务：插一条退款流水（写1）
  ② 模拟事故：更新订单状态前抛异常（写2 失败）
  ③ 异常被接住 → rollback → 写1 被撤销
  ④ 查证：refunds 表还是 0 条 —— 写1 没留下任何痕迹
"""
import sqlite3                                    # ① 数据库三件套之二：连接
from orders_db import ensure_db                   # ① 复用建库（orders + refunds 两张表）

conn = ensure_db()                                # ① 拿到库连接
before = conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]   # ① 先记下实验前流水条数

try:
    conn.execute(                                 # ② 写1：往 refunds 插一条流水
        "INSERT INTO refunds (order_id, request_id, amount, status) VALUES (?, ?, ?, ?)",
        ("A1001", "req_demo_001", 299.0, "paid"),
    )
    print("写1 已执行（还没 commit，处于'草稿'状态）")

    raise RuntimeError("模拟写2失败：比如改订单状态时网络断了")        # ② 写2 在这里炸掉

    conn.execute("UPDATE orders SET status='refunded' WHERE order_id='A1001'")  # （永远走不到）
    conn.commit()                                 # （永远走不到）

except RuntimeError as e:                         # ③ 接住事故
    print(f"出事了：{e}")
    conn.rollback()                               # ③ 整体回滚：写1 连同草稿一起撤销
    print("已 rollback：写1 被撤销")

after = conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]   # ④ 查证流水条数
print(f"实验前 refunds 有 {before} 条，实验后 {after} 条")            # ④ 前后应该都是 0
