# -*- coding: utf-8 -*-
"""诚实性检查：原 12 条题目是照着标题写的，太容易。
这里换 8 条"用户真实口吻"的改写题（刻意避开标题用词），看命中率掉多少。
这个数字才是能写进简历的那个。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from retrievers import search  # noqa: E402

HARD = [
    ("钱付了要等多久才寄出", "L-001"),
    ("东西在路上被快递弄坏了", "L-005"),
    ("买贵了能补差价吗", "D-001"),
    ("套装里有一件不想要，能只退那件吗", "P-011"),
    ("手机开机激活了还能退吗", "P-007"),
    ("退货的快递费谁出", "P-012"),
    ("赠品要一起寄回去吗", "P-010"),
    ("维修要多久，运费谁承担", "S-006"),
]


def rank_of(hits, want):
    for n, h in enumerate(hits, 1):
        if h.id == want:
            return n
    return None


print(f"{'改写后的问题':26}{'期望':7}{'Top1':8}{'分':6}{'期望排名':7} 结果")
print("-" * 78)
v1 = v5 = r1 = r5 = 0
for q, want in HARD:
    a = search(q, use_rerank=False)
    b = search(q, use_rerank=True)
    ra, rb = rank_of(a["hits"], want), rank_of(b["hits"], want)
    v1 += (ra == 1); v5 += bool(ra and ra <= 5)
    r1 += (rb == 1); r5 += bool(rb and rb <= 5)
    mark = "✓" if ra == 1 else ("进top5" if (ra and ra <= 5) else "✗")
    print(f"{q:26}{want:7}{a['hits'][0].id:8}{a['hits'][0].vec_score:6.2f}"
          f"{str(ra or '-'):>7}  {mark}")

n = len(HARD)
print("-" * 78)
print(f"向量：top1 {v1}/{n}   top5 {v5}/{n}　│　向量+rerank：top1 {r1}/{n}   top5 {r5}/{n}")