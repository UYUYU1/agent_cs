# -*- coding: utf-8 -*-
"""幂等键实验：为什么 UNIQUE 必须建在 request_id 上，不能建在 order_id 上。

用一个临时库跑，不污染正式 orders.db。
执行顺序：
  ① 建 A 方案表：UNIQUE(request_id)  —— 我们的方案
  ② 建 B 方案表：UNIQUE(order_id)    —— 错误方案
  ③ 两边各插同样三条数据，看谁死谁活
"""
import sqlite3
from pathlib import Path

TMP = Path(__file__).resolve().parent.parent / "data" / "tmp_idem.db"
if TMP.exists():
    TMP.unlink()                                       # ① 每次实验前清掉临时库
conn = sqlite3.connect(TMP)

conn.execute("""                                        -- ① A 方案：键建在申请编号上
    CREATE TABLE refunds_a (
        refund_id  INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id   TEXT NOT NULL,
        request_id TEXT NOT NULL UNIQUE,
        amount     REAL NOT NULL,
        status     TEXT NOT NULL
    )""")

conn.execute("""                                        -- ② B 方案：键建在订单号上（错误示范）
    CREATE TABLE refunds_b (
        refund_id  INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id   TEXT NOT NULL UNIQUE,
        request_id TEXT NOT NULL,
        amount     REAL NOT NULL,
        status     TEXT NOT NULL
    )""")

three = [
    ("A1001", "req_001", 299.0, "pending"),   # ③ 第一次申请
    ("A1001", "req_001", 299.0, "pending"),   # ③ 同一笔申请重放（必须被拦）
    ("A1001", "req_002", 299.0, "pending"),   # ③ 第二次申请（必须放行）
]

for table in ("refunds_a", "refunds_b"):
    print(f"\n===== 表 {table} =====")
    for i, row in enumerate(three, 1):
        try:
            conn.execute(
                f"INSERT INTO {table} (order_id, request_id, amount, status) VALUES (?, ?, ?, ?)",
                row,
            )
            conn.commit()
            print(f"  第{i}条 {row[0]}/{row[1]} → 插入成功")
        except sqlite3.IntegrityError as e:
            conn.rollback()
            print(f"  第{i}条 {row[0]}/{row[1]} → 被拒绝：{e}")

for table in ("refunds_a", "refunds_b"):
    n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"{table} 最终 {n} 条")