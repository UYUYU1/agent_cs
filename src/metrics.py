# -*- coding: utf-8 -*-
"""小票账本（阶段 7 · 指标采集）

一句话：每处理完一条请求，往 agent_cs/results/metrics.jsonl 追加一行 JSON。
执行顺序：
  ① 拿到这次要记的栏位（比如 route="hit"），顺手补上时间、给请求编号
  ② results 文件夹不存在就建一个
  ③ 以追加模式写一行 JSONL —— 旧的小票不会被覆盖
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

RESULT_DIR = Path(__file__).resolve().parent.parent / "results"   # ① 定位到 agent_cs/results/
METRICS_FILE = RESULT_DIR / "metrics.jsonl"                        # ① 小票文件：一行一条记录
_LOCK = threading.Lock()                                           # ① 账本锁：同一时刻只许一个线程写（防并发追加互相覆盖）


def new_request_id() -> str:                                       # ① 给每条请求编一个 12 位短号
    return uuid.uuid4().hex[:12]


def record_metric(**fields) -> None:                               # ① 收到这次要记的栏位（route=...）
    row = {"ts": datetime.now().isoformat(timespec="seconds"), **fields}   # ② 自动补上时间，和小票栏位拼成一行
    RESULT_DIR.mkdir(parents=True, exist_ok=True)                  # ③ results 文件夹不存在就建一个
    with _LOCK:                                                    # ④ 先拿锁：写账本要排队，一次只进一个线程（Windows 下 "a" 追加是「挪末尾→写」两步，不锁会互相覆盖）
        with METRICS_FILE.open("a", encoding="utf-8") as f:        # ⑤ "a" 是追加写，不会覆盖以前的小票
            f.write(json.dumps(row, ensure_ascii=False) + "\n")    # ⑥ 写一行 JSON + 换行 → 这就是一张小票