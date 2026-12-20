# -*- coding: utf-8 -*-
"""对账审计查询：抓"档案说退款、流水却缺失"的订单。"""
import sqlite3
from orders_db import DB_PATH

conn = sqlite3.connect(DB_PATH)                       # ① 连库
rows = conn.execute(                                  # ② 跑对账查询
    """
    SELECT o.order_id, o.status
    FROM orders o
    LEFT JOIN refunds r ON r.order_id = o.order_id    -- ② 关联键 order_id 把两表连起来
    WHERE o.status = 'refunded' AND r.refund_id IS NULL   -- ② 档案说退款、流水找不到记录
    """
).fetchall()
print("档案说退款但流水缺失的订单:", rows)             # ③ 应该抓出 A1003（假数据贴的标签）
