# -*- coding: utf-8 -*-
"""阶段 7 ② 压测：20 并发 × 50 次 打 /ask（固定一条 hit 问题）

前置：服务已在 127.0.0.1:8000 起好，且已发 1 条 /ask 热过身（冷启动已吃掉）。
跑法（在 src 目录）：python stress_ask.py
产出：终端打印 QPS / P50 / P95 / 错误率；原始 50 条存 results/stress_round1.json
"""
from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

URL = "http://127.0.0.1:8000/ask"          # 打哪个门
QUESTION = "价保多久内可以申请"             # 固定一条 hit 问题（验收时 0.726 → hit）
TOTAL = 50                                  # 总共打 50 次
CONCURRENCY = 20                            # 20 个工人同时打
TIMEOUT = 60                                # 单条最多等 60 秒，超了算错误

ROUND = 2                                   # 第几轮（换一轮就改这个数，原始数据另存一份）
OUT_FILE = Path(__file__).resolve().parent.parent / "results" / f"stress_round{ROUND}.json"   # 原始数据留底


def one_call(_: int) -> tuple[int, float]:  # ① 一个工人干一次的活：打 1 条 /ask → 返回 (状态码, 耗时ms)
    t0 = time.perf_counter()                # ①-a 这条请求的秒表按下
    try:
        r = requests.post(URL, json={"question": QUESTION}, timeout=TIMEOUT)   # ①-b 发请求，等回复
        code = r.status_code                # ①-c 记状态码（200 才算成功）
    except Exception:                       # ①-d 超时 / 连不上 → 状态码记 0（算错误）
        code = 0
    ms = (time.perf_counter() - t0) * 1000  # ①-e 停表，转成毫秒
    return code, ms


def percentile(sorted_vals: list[float], p: float) -> float:
    """③-a 百分位（最近秩法）：排序后取第 ceil(p/100 × n) 个数（1 起数）"""
    k = math.ceil(p / 100 * len(sorted_vals))
    return sorted_vals[max(k - 1, 0)]


def main() -> None:
    t0 = time.perf_counter()                # ② 墙钟起点：整轮压测的总秒表
    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:   # ②-a 开 20 个工人
        results = list(pool.map(one_call, range(TOTAL)))         # ②-b 50 个任务分给工人们，等全部打完
    wall = time.perf_counter() - t0         # ②-c 墙钟耗时（秒）

    # ③ 算 4 个数
    ms_list = sorted(ms for _, ms in results)           # ③-b 50 个耗时排序（P50/P95 要用排好序的）
    ok = sum(1 for code, _ in results if code == 200)   # ③-c 成功条数（200 才算成功）
    qps = TOTAL / wall                                  # ③-d QPS = 50 ÷ 墙钟
    p50 = percentile(ms_list, 50)                       # ③-e P50（一半的请求比它快）
    p95 = percentile(ms_list, 95)                       # ③-f P95（95% 的请求比它快）
    err = (TOTAL - ok) / TOTAL * 100                    # ③-g 错误率（%）

    print(f"墙钟   : {wall:.2f} s")
    print(f"QPS    : {qps:.2f} 条/秒")
    print(f"P50    : {p50:.0f} ms")
    print(f"P95    : {p95:.0f} ms")
    print(f"错误率 : {err:.0f}%  (成功 {ok}/{TOTAL})")
    print(f"最慢 3 条: {[round(x) for x in ms_list[-3:]]}")

    OUT_FILE.write_text(json.dumps(
        {"wall_s": round(wall, 2), "qps": round(qps, 2), "p50_ms": round(p50, 1),
         "p95_ms": round(p95, 1), "error_rate_pct": round(err, 1), "ok": ok,
         "raw": results}, ensure_ascii=False), encoding="utf-8")   # ③-h 原始 50 条 + 4 个数留底
    print(f"原始 50 条已存 {OUT_FILE}")


if __name__ == "__main__":
    main()