# -*- coding: utf-8 -*-
"""J2 验收：拿 20 条评测集跑检索层，量三个数
  ① 12 条政策题：正确编号有没有进 top5（向量 / 向量+rerank 各一遍）
  ② 5 条不该命中的（闲聊 3 + 超纲 2）：最高分是否都低于阈值
  ③ E07 / E11 两条冲突题：废止版有没有混进结果
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from retrievers import HIT_LINE, load_docs, search  # noqa: E402

CASES = json.loads("[" + ",".join(
    (Path(__file__).resolve().parent.parent / "data" / "eval_cases.jsonl")
    .read_text(encoding="utf-8").strip().splitlines()) + "]")

pol_cases = [c for c in CASES if c["expect_route"] == "policy"]
neg_cases = [c for c in CASES if c["expect_route"] in ("chat", "out_of_scope")]

docs = load_docs()
dep_ids = {d.id for d in docs if d.deprecated}


def rank_of(hits, want):
    for n, h in enumerate(hits, 1):
        if h.id == want:
            return n
    return None


print("=" * 96)
print("一、12 条政策题：正确编号站在第几名")
print("=" * 96)
print(f"{'ID':4} {'期望':6} {'向量Top1':9}{'分':6}{'排名':5} │ {'+Rerank Top1':14}{'分':7}{'排名':5}  结论")
print("-" * 96)

v_hit5 = r_hit5 = v_top1 = r_top1 = 0
dep_leak = []
for c in pol_cases:
    want = c["expect_source"]
    a = search(c["query"], use_rerank=False)
    b = search(c["query"], use_rerank=True)
    ra, rb = rank_of(a["hits"], want), rank_of(b["hits"], want)
    v_hit5 += bool(ra and ra <= 5)
    r_hit5 += bool(rb and rb <= 5)
    v_top1 += (ra == 1)
    r_top1 += (rb == 1)
    t1a = a["hits"][0]
    t1b = b["hits"][0]
    flag = "✓" if (rb == 1) else ("进top5" if (rb and rb <= 5) else "✗")
    print(f"{c['id']:4} {want:6} {t1a.id:9}{t1a.vec_score:6.2f}{str(ra or '-'):>5} │ "
          f"{t1b.id:14}{t1b.rerank_score:7.2f}{str(rb or '-'):>5}  {flag}")
    for h in b["hits"]:
        if h.id in dep_ids:
            dep_leak.append((c["id"], h.id))

print("-" * 96)
n = len(pol_cases)
print(f"向量检索：top1 命中 {v_top1}/{n}　top5 命中 {v_hit5}/{n}")
print(f"加 rerank：top1 命中 {r_top1}/{n}　top5 命中 {r_hit5}/{n}")

print()
print("=" * 96)
print("二、5 条不该命中的：最高分有没有压到阈值以下")
print("=" * 96)
bad = 0
for c in neg_cases:
    r = search(c["query"], use_rerank=False)
    ok = r["best_score"] < HIT_LINE
    bad += (not ok)
    print(f"{c['id']:4} {r['best_score']:.3f}  {r['status']:9} {c['query'][:28]:30} "
          f"top1={r['hits'][0].id if r['hits'] else '-'}  {'✓' if ok else '✗ 会误命中'}")
print(f"→ 误命中 {bad} 条")

print()
print("三、冲突题（E07 / E11）：废止版有没有混进结果")
print(f"废止文档共 {len(dep_ids)} 条：{sorted(dep_ids)}")
print(f"结果里出现的废止版：{dep_leak if dep_leak else '无 ✓'}")