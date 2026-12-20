# -*- coding: utf-8 -*-
"""售后客服 Agent · 订单库（J3 第 1 小点）

职责：建库 + 塞 3 条假数据 + 提供一个最朴素的查单函数。
本文件不碰大模型、不做任何聪明事——聪明事都在后面的 tools/gate/graph 里。

执行顺序（python orders_db.py 时）：
  ① ensure_db()      —— 连库、建表（已存在就跳过）
  ② seed_if_empty()  —— 表里没数据才塞 3 条假单
  ③ demo 查 A1001    —— 查得到，打印订单
  ④ demo 查 A9999    —— 查不到，打印 None
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # ① 先定位 agent_cs/ 根目录
DB_PATH = ROOT / "data" / "orders.db"                  # ① 库就是一个文件，放在 data/ 下


def ensure_db() -> sqlite3.Connection:
    """① 连上库文件（没有就自动创建），并保证表结构存在。"""
    conn = sqlite3.connect(DB_PATH)                    # ① 没有这个文件的话，connect 会直接建一个
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS orders (            -- ① 表已存在就不重建（IF NOT EXISTS）
            order_id  TEXT PRIMARY KEY,                -- ① 订单号唯一，后面当幂等键用
            user_id   TEXT NOT NULL,                   -- ① 谁的单，工具层要校验"是不是你的单"
            item      TEXT NOT NULL,                   -- ① 商品名，回答时说人话用
            amount    REAL NOT NULL,                   -- ① 金额，退款和报数用
            status    TEXT NOT NULL                    -- ① paid / shipped / refunded 三种
        )
        """
    )
    conn.commit()                                      # ① 建表是写操作，必须 commit 才生效

    conn.execute(                                      # ①-b 再建退款记录表（事件表，与订单档案分开）
        """
        CREATE TABLE IF NOT EXISTS refunds (           -- ①-b 同样幂等：表在就跳过
            refund_id  INTEGER PRIMARY KEY AUTOINCREMENT,  -- ①-b 自增流水号
            order_id   TEXT NOT NULL,                  -- ①-b 退的是哪一单
            request_id TEXT NOT NULL UNIQUE,           -- ①-b 幂等键：同一笔申请只许一条记录
            amount     REAL NOT NULL,                  -- ①-b 退多少钱
            status     TEXT NOT NULL,                  -- ①-b pending/approved/paid/rejected
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))  -- ①-b 留痕：什么时候申请的
        )
        """
    )
    conn.commit()                                      # ①-b 第二张表同样要 commit
    return conn


def seed_if_empty(conn: sqlite3.Connection) -> None:
    """② 表里一条数据都没有时，塞 3 条假单。

    故意三种 status 各一条：
      A1001 paid     —— 正常在付状态的订单（可走退款流程）
      A1002 shipped  —— 已发货（退款要先说"先拒收/寄回"）
      A1003 refunded —— 已经退过款（后面测"不能重复退款"的料）
    """
    n = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]   # ② 先数一数表里有几行
    if n > 0:                                                       # ② 有数据就不动了（幂等：跑多少遍结果一样）
        return
    conn.executemany(                                               # ② 三条一起插，占位符 ? 防注入
        "INSERT INTO orders (order_id, user_id, item, amount, status) VALUES (?, ?, ?, ?, ?)",
        [
            ("A1001", "u001", "无线蓝牙耳机", 299.0, "paid"),
            ("A1002", "u001", "机械键盘",     459.0, "shipped"),
            ("A1003", "u002", "智能手环",    1299.0, "refunded"),   # ② 就是阶段 4 挂起实验用的那单
        ],
    )
    conn.commit()                                                   # ② 插入同样是写，commit 落盘


def query_order(conn: sqlite3.Connection, order_id: str) -> dict | None:
    """③ 最朴素的查单：按订单号查一行，转成 dict；查不到返回 None。

    注意：这里故意返回 None 而不是编一句"没有此单"——
    "没有"翻译成人话是上层（工具的三态）的事，数据库层只负责如实报告。
    """
    row = conn.execute(                                            # ③ 占位符 ? 传参，别用 f-string 拼字符串
        "SELECT order_id, user_id, item, amount, status FROM orders WHERE order_id = ?",
        (order_id,),
    ).fetchone()                                                   # ③ fetchone：要么一行，要么 None
    if row is None:                                                # ③ 查无此单 → 如实返回 None
        return None
    keys = ["order_id", "user_id", "item", "amount", "status"]     # ③ 手动配 key，转成 dict 好往上送
    return dict(zip(keys, row))                                    # ③ zip 配对 → dict


if __name__ == "__main__":                                         # 直接运行本文件时才执行下面四步
    conn = ensure_db()                                             # ① 建库建表
    seed_if_empty(conn)                                            # ② 补假数据（有就不补）
    print("A1001 →", query_order(conn, "A1001"))                   # ③ 查存在的单 → 打印 dict
    print("A9999 →", query_order(conn, "A9999"))                   # ④ 查不存在的单 → 打印 None
