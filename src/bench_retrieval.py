# -*- coding: utf-8 -*-
"""热态耗时：模型加载完之后的真实单次延迟（冷启动另算）。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from retrievers import search  # noqa: E402

QS = ["退款要多久才能到账", "快递丢件了怎么赔", "手机开机激活了还能退吗",
      "钱付了要等多久才寄出", "今天南京下雨了吗"]

t0 = time.perf_counter()
search(QS[0])
print(f"冷启动（含加载两个模型）：{time.perf_counter() - t0:.1f} s\n")

for q in QS:
    r = search(q)
    print(f"{r['ms']:7.0f} ms  {r['status']:9} {q}")

# 再跑 5 轮取平均
ts = []
for _ in range(5):
    for q in QS:
        ts.append(search(q)["ms"])
ts.sort()
print(f"\n热态 25 次：均值 {sum(ts)/len(ts):.0f} ms　中位 {ts[len(ts)//2]:.0f} ms　P95 {ts[int(len(ts)*0.95)]:.0f} ms")