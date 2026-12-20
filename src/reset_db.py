# -*- coding: utf-8 -*-
"""重置演示数据：回到"3 单原始状态 + 空流水表"。

执行顺序：
  ① 清空 refunds 流水表
  ② 订单状态复位：A1001 paid / A1002 shipped / A1003 refunded
  ③ 打印结果核对
"""
import sqlite3
from orders_db import ensure_db, DB_PATH

conn = ensure_db()                                        # ① 保证两张表都在
conn.execute("DELETE FROM refunds")                       # ① 流水全清（演示数据而已）
conn.execute("UPDATE orders SET status='paid'     WHERE order_id='A1001'")   # ② 复位
conn.execute("UPDATE orders SET status='shipped'  WHERE order_id='A1002'")
conn.execute("UPDATE orders SET status='refunded' WHERE order_id='A1003'")
conn.commit()

rows = conn.execute("SELECT order_id, status FROM orders ORDER BY order_id").fetchall()
n = conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0]
print("订单状态 =", rows, "｜流水条数 =", n)              # ③ 核对