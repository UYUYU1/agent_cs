# -*- coding: utf-8 -*-
"""落账演示：正常落账 → 重复落账 → 对账 → 恢复现场。

执行顺序：
  ① 第一次落账 A1001（req_demo_A）：流水 1 条、订单变 refunded
  ② 第二次用同一个 req_demo_A 落账：幂等键拦下，流水仍然 1 条
  ③ 对账：档案和流水是否对得上
  ④ 恢复现场：删掉演示流水、A1001 改回 paid（方便后面 FastAPI 演示继续用）
"""
import sqlite3
from orders_db import ensure_db, DB_PATH
from tools import settle_refund_tool, query_refund_tool

OID, RID = "A1001", "req_demo_A"

def count_refunds():
    c = sqlite3.connect(DB_PATH)
    n = c.execute("SELECT COUNT(*) FROM refunds WHERE order_id=?", (OID,)).fetchone()[0]
    c.close()
    return n

print("=== ① 第一次落账 ===")
print(settle_refund_tool(OID, RID))
print("流水条数 =", count_refunds())
print("进度查询 →", query_refund_tool(OID))

print("\n=== ② 同一笔申请再落一次账 ===")
print(settle_refund_tool(OID, RID))
print("流水条数 =", count_refunds(), "（应仍为 1）")

print("\n=== ③ 对账：档案说退款但没有流水的订单 ===")
c = sqlite3.connect(DB_PATH)
bad = c.execute("""SELECT o.order_id FROM orders o
                   LEFT JOIN refunds r ON r.order_id=o.order_id
                   WHERE o.status='refunded' AND r.refund_id IS NULL""").fetchall()
print("不一致订单 =", bad, "（A1001 已消失，说明它对上了）")
print("A1001 订单状态 =", c.execute("SELECT status FROM orders WHERE order_id=?", (OID,)).fetchone()[0])

print("\n=== ④ 恢复现场 ===")
c.execute("DELETE FROM refunds WHERE request_id LIKE 'req_demo%'")
c.execute("UPDATE orders SET status='paid' WHERE order_id=?", (OID,))
c.commit()
print("演示流水已删，A1001 状态 =", c.execute("SELECT status FROM orders WHERE order_id=?", (OID,)).fetchone()[0])
c.close()