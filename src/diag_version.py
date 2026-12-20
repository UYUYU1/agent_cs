# -*- coding: utf-8 -*-
"""诊断：废止版到底是"被代码剔除的"，还是"本来分就低"。
别把功劳记错——这一条决定了版本消解逻辑值不值得写。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from retrievers import build_index, get_model, load_docs  # noqa: E402

docs = load_docs()
vecs = build_index(docs)
ids = [d.id for d in docs]

PAIRS = [("P-009", "P-003", "七天无理由是从哪天开始算的？"),
         ("S-007", "L-004", "快递丢件了怎么赔"),
         ("D-002", "S-003", "退款以后优惠券会退回来吗")]

print(f"{'废止版':7}{'现行版':7}{'废止余弦':10}{'现行余弦':10}{'废止排名':9}{'结论'}")
print("-" * 78)
for dep, act, q in PAIRS:
    qv = get_model().encode([q], normalize_embeddings=True, show_progress_bar=False)[0]
    sims = vecs @ qv
    order = np.argsort(-sims)
    rank_dep = int(np.where(order == ids.index(dep))[0][0]) + 1
    rank_act = int(np.where(order == ids.index(act))[0][0]) + 1
    sd, sa = sims[ids.index(dep)], sims[ids.index(act)]
    verdict = "废止版本来就低，消解逻辑是保险" if rank_dep > 5 else "废止版会进 top5，代码剔除在起作用"
    print(f"{dep:7}{act:7}{sd:10.3f}{sa:10.3f}{rank_dep:9}{verdict}")