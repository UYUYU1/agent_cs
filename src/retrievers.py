# -*- coding: utf-8 -*-
"""售后客服 Agent · 检索层（J2）

职责只有三件：
  1. 把 50 条政策编码成向量，存下来（第一次建库，之后读缓存）
  2. 给一个问题，返回排好序的候选（向量粗筛 → 版本消解 → rerank 精排）
  3. 返回三态：命中 / 不确定 / 明确空 —— 这一层不做任何生成，不碰大模型

设计上有一条硬规矩：**冲突文档在代码里消解，不交给模型猜。**
政策文件里写了「状态：已废止（以 P-003 为准）」，本模块据此把废止版从候选里剔除。
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent          # agent_cs/
DATA_DIR = ROOT / "data" / "policies"
CACHE = ROOT / "data" / "vectors.npz"
# 两个本地模型：默认取 agent_cs 上一级的 models/，换机器可用环境变量覆盖
MODEL_DIR = Path(os.getenv("BGE_MODEL_DIR", str(ROOT.parent / "models" / "bge-small-zh-v1.5")))
RERANK_DIR = Path(os.getenv("BGE_RERANK_DIR", str(ROOT.parent / "models" / "bge-reranker-base")))

HIT_LINE = 0.60        # ≥ 0.60 正常回答
SOFT_LINE = 0.50       # 0.50~0.60 回答但必须带"不确定"+ 转人工
# < 0.50 明确空

_model = None
_cross = None


def get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(str(MODEL_DIR), device="cpu")
        _model.max_seq_length = 512
    return _model


def get_cross():
    global _cross
    if _cross is None:
        from sentence_transformers import CrossEncoder
        _cross = CrossEncoder(str(RERANK_DIR), device="cpu", max_length=512)
    return _cross


@dataclass
class Doc:
    id: str
    title: str
    body: str
    status: str
    deprecated: bool
    superseded_by: str | None

    @property
    def text(self) -> str:
        return f"{self.title}。{self.body}"


@dataclass
class Hit:
    id: str
    title: str
    vec_score: float      # 余弦相似度，用来卡阈值
    rerank_score: float | None
    deprecated: bool

    def __str__(self) -> str:
        r = "-" if self.rerank_score is None else f"{self.rerank_score:.3f}"
        return f"{self.id}  cos={self.vec_score:.3f}  rerank={r}  {self.title}"


def load_docs() -> list[Doc]:
    docs = []
    for p in sorted(DATA_DIR.glob("*.md")):
        raw = p.read_text(encoding="utf-8")
        pid = re.search(r"编号：(\S+)", raw).group(1)
        title = re.search(r"标题：(.+)", raw).group(1).strip()
        body = re.search(r"正文：(.+)", raw).group(1).strip()
        status = re.search(r"状态：(.+)", raw).group(1).strip()
        deprecated = "已废止" in status
        m = re.search(r"以\s*([A-Z]-\d{3})\s*为准", status)
        docs.append(Doc(pid, title, body, status, deprecated, m.group(1) if m else None))
    return docs


def build_index(docs: list[Doc], force: bool = False) -> np.ndarray:
    """建库：50 条编码成 (50, 512) 的归一化矩阵，缓存到 npz。"""
    if CACHE.exists() and not force:
        d = np.load(CACHE, allow_pickle=True)
        if len(d["ids"]) == len(docs) and list(d["ids"]) == [x.id for x in docs]:
            return d["vecs"]
    vecs = get_model().encode([x.text for x in docs], normalize_embeddings=True,
                              show_progress_bar=False)
    np.savez(CACHE, ids=np.array([x.id for x in docs]), vecs=vecs)
    return vecs


def search(query: str, topk: int = 5, candidates: int = 10, use_rerank: bool = True) -> dict:
    """返回 {status, hits, best_score, ms}。

    status: hit / uncertain / empty（三态，代码判，模型无权改）
    """
    t0 = time.perf_counter()
    docs = load_docs()
    vecs = build_index(docs)

    qv = get_model().encode([query], normalize_embeddings=True, show_progress_bar=False)[0]
    sims = vecs @ qv                                  # ① 50 次点积，一次算完
    order = np.argsort(-sims)[:candidates]            # ② 粗筛 15 条

    # ③ 版本消解：废止版和它的"现行替代"同时出现时，直接丢掉废止版
    cand_ids = {docs[i].id for i in order}
    kept = [i for i in order
            if not (docs[i].deprecated and docs[i].superseded_by in cand_ids)]

    # ④ rerank 精排（cross-encoder 逐条精读 query+doc）
    rr_sorted = None
    if use_rerank and kept:
        rr = get_cross().predict([(query, docs[i].text) for i in kept])
        order_rr = np.argsort(-np.asarray(rr))
        kept = [kept[j] for j in order_rr]
        rr_sorted = np.asarray(rr)[order_rr]

    hits = []
    for n, i in enumerate(kept[:topk]):
        hits.append(Hit(docs[i].id, docs[i].title, float(sims[i]),
                        None if rr_sorted is None else float(rr_sorted[n]),
                        docs[i].deprecated))

    best = float(sims[kept[0]]) if kept else 0.0
    status = "hit" if best >= HIT_LINE else ("uncertain" if best >= SOFT_LINE else "empty")
    return {"status": status, "hits": hits, "best_score": best,
            "ms": (time.perf_counter() - t0) * 1000}


if __name__ == "__main__":
    import sys
    q = sys.argv[1] if len(sys.argv) > 1 else "退款要多久才能到账"
    r = search(q)
    print(f"问：{q}")
    print(f"状态：{r['status']}  最高分：{r['best_score']:.3f}  耗时：{r['ms']:.0f} ms")
    for h in r["hits"]:
        print("  ", h)