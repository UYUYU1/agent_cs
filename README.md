# 售后客服 Agent（agent_cs）

**一句话定位：一个电商售后场景的「政策问答 + 退款办理」HTTP 服务 —— 50 条政策文档检索（带引用）、三态拒答、带审批中断的退款流程；QPS / P95 / 评测数字全部可复现。**

- 政策问答：`POST /ask`，回答带 `[编号]` 引用；查不到就老实说「没查到 / 建议转人工」，不硬编
- 退款办理：`POST /refund` → 挂起等审批 → `POST /approve` 批准才落账（幂等）
- 每条请求记一张 12 栏「小票」到 `results/metrics.jsonl`

---

## 接口一览（5 扇门）

| 接口 | 干什么 | 关键行为 |
|---|---|---|
| `POST /ask` | 政策问答 | 三态出口：`hit`（带引用回答）/ `uncertain`（转人工）/ `empty`（没查到）；每个出口都记小票 |
| `POST /refund` | 提交退款申请 | 四关只读检查 → 合格则 **202 挂起等审批**；不合格 **409 `REJECTED`** |
| `POST /approve` | 审批（批准 / 驳回） | 批准才落账；重复审批 409 `ALREADY_DECIDED`；没这笔申请 404 `UNKNOWN_REQUEST` |
| `GET /refund/{order_id}` | 查退款进度 | |
| `GET /healthz` | 存活检查 | `{"ok": true}`（只证明进程活着，不代表模型已加载） |

错误码约定：404 单不存在 ｜ 409 重复/不合规 ｜ 504 超时 ｜ 500 内部错误。

---

## 架构图

```
                          ┌──────────────── app.py（FastAPI，5 扇门）────────────────┐
  POST /ask ────────────► │ ① 发号 new_request_id()（12 位短号）→ 按下总秒表 t_all      │
                          │ ② search(question) 检索 → 拿到 retrieval_ms、best_score  │
                          │ ③ 按 best_score 分三个出口：                              │
                          │      < 0.50        → empty      没查到（不进模型）        │
                          │      0.50 ~ 0.60   → uncertain  资料不太匹配，转人工（不进模型）│
                          │      ≥ 0.60        → hit：挑纸条 → 调 DeepSeek → 抓引用    │
                          │ ④ 每个出口 return 之前 → record_metric(...) 记 12 栏小票  │
                          └──────────────┬─────────────────────────┬────────────────┘
                                         │                         │
                    ┌────────────────────▼─────────────┐   ┌───────▼─────────────────────┐
                    │ retrievers.py 检索层（不碰大模型）   │   │ metrics.py → metrics.jsonl  │
                    │  bge-small-zh-v1.5 向量粗筛 top10   │   │  new_request_id() 发号       │
                    │  → 版本消解（剔除已废止文档）        │   │  record_metric() 补 ts、     │
                    │  → bge-reranker-base 精排 → 三态     │   │  加锁追加一行 JSON（JSONL）    │
                    └────────────────────┬─────────────┘   └─────────────────────────────┘
                                         ▼
                    data/policies/*.md（50 篇政策：编号 / 标题 / 正文 / 状态）
```

**退款流程（LangGraph，三站一线）**

```
POST /refund ──► graph_demo.py
     ① 检查节点（四关只读：单在不在 / 是不是你的 / 状态能不能退 / 有没有退过）
     ② 审批节点（interrupt 挂起，等人工 POST /approve：批准 / 驳回）
     ③ 落账节点（两笔写 + 幂等键 UNIQUE(request_id)，只在批准后执行）
```

---

## 一键跑（从零到跑通一次 /ask）

### 0. 前置

- Python 3.13
- 依赖：`pip install -r requirements.txt`
- 两个本地模型（CPU）：`bge-small-zh-v1.5`（向量）、`bge-reranker-base`（精排）—— 默认放在 `agent_cs` 上一级的 `models/` 里（`../models/bge-small-zh-v1.5`、`../models/bge-reranker-base`）；放别处就设环境变量 `BGE_MODEL_DIR` / `BGE_RERANK_DIR`
- 环境变量：把 `.env.example` 复制成 `.env`（放 `agent_cs/.env`，或放同级的 `python-lab/.env` 也行），填 `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL`（`generator.py` 用 `load_dotenv` 读）

### 1. 起服务（必须在 `src` 目录下）

```powershell
cd "D:\agent learning\agent_cs\src"
& "D:\agent learning\python-lab\.venv\Scripts\python.exe" -m uvicorn app:app --host 127.0.0.1 --port 8000
```

### 2. 发 1 条 `/ask` 热身（**必须**：冷启动 15~186 s 落在第一条上）

```powershell
$body = [Text.Encoding]::UTF8.GetBytes('{"question":"价保多久内可以申请"}')
Invoke-RestMethod -Uri "http://127.0.0.1:8000/ask" -Method Post -ContentType "application/json" -Body $body
```

返回 `status=hit`、`answer=签收后 15 天内可以申请价保 [D-001]。`

### 3. 跑一轮压测（20 并发 × 50 次）

```powershell
cd "D:\agent learning\agent_cs\src"
& "D:\agent learning\python-lab\.venv\Scripts\python.exe" stress_ask.py
```

终端打印：墙钟 / QPS / P50 / P95 / 错误率；原始 50 条存 `results/stress_roundN.json`。
开跑前先 `(Get-Content results\metrics.jsonl).Count` 记基线，跑完应正好 **+50 行**。

---

## 数字表（本机真实跑出来的）

| 指标 | 数值 | 出处 / 口径 |
|---|---|---|
| **QPS** | **1.68 条/秒** | 20 并发 × 50 次，墙钟 29.71 s（`stress_ask.py` 第 2 轮，热态） |
| **P50** | **11681 ms** | 同左（50 个耗时排序第 25 个）；第 1 轮 12057 ms |
| **P95** | **14015 ms** | 同左（第 48 个）；第 1 轮 13329 ms |
| **错误率** | **0%**（50/50） | 同左；两轮一致，可复现 |
| 瓶颈 | **检索占 88~92%** | 小票分段：第 2 轮 retrieval p50 10295 ms ｜ generation p50 957 ms |
| 单条热态 | ~3.1 s | 检索 0.46~0.69 s + 生成 1.6~2.1 s |
| 冷启动 | 15~186 s（实测 122 / 186.7 / 15.2 s） | 第一次 `/ask` 要加载两个本地模型 |
| 检索评测（28 条） | 向量 top1 17/20 → +rerank **18/20**；top5 **20/20** | `eval_retrieval.py` |
| 该拒就拒 | 5 条不该命中（闲聊 3 + 超纲 2）全 empty，误命中 **0** | 同上 |
| 废止版泄漏 | 3 条冲突题 **0** | 版本消解在代码里做 |
| 小票验收 | 5 条真实请求全过（hit / empty / uncertain / model_says_no_info 都出现） | `results/metrics.jsonl` |

### 12 栏小票（`results/metrics.jsonl`，JSONL：一行一张）

| 组 | 栏位 |
|---|---|
| 谁 | `ts` `request_id` `endpoint` |
| 路由 | `route`（hit / uncertain / empty） |
| 引用 | `retrieved_ids` `cited_ids` `invalid_citations` |
| 拒答 | `refused` `refuse_reason`（empty / uncertain / model_says_no_info） |
| 延迟 | `retrieval_ms` `generation_ms` `total_ms` |

- **hit 12 栏**；**empty / uncertain 9 栏**（没进模型：无引用三栏，`generation_ms: null`）
- 口径定死：路由 = 代码出口；引用基准 = 真递给模型的纸条（picked）；`total_ms` ≥ 两段之和（含挑纸条、取原文等零碎）

---

## 不做什么（边界）

- 不做多轮对话 / 记忆（阶段 10 才加）
- 不做鉴权 / 限流 / 流式（阶段 9 才加）
- 不做容器化、不部署（阶段 14）
- 不微调模型：RAG 只更新资料库、不动参数
- 不用向量数据库：50 篇文档 numpy 矩阵暴力点积就够（C1 再换）
- 不做多智能体 / 自动规划（阶段 15）
- 只服务售后客服这个场景，不是通用问答

---

## 踩坑记录（3 条，带原文）

1. **并发写账本丢小票** —— 20 并发 × 50 次压测，50/50 全 200，但 `metrics.jsonl` 只从 6 行涨到 54 行（应 56）：Windows 下 `open("a")` 的追加是「挪到末尾 + 写」两步，多线程互相覆盖 → `metrics.py` 加 `threading.Lock` 包住 `open + write` → 复测 5 次全 50 行。
   原文：`错误率 : 0%  (成功 50/50)` ｜ `total lines: 54` ｜ 复现 `37 / 44 / 48 / 39 / 44` 行
2. **废止版 P-009 向量分排第 1** —— 问「七天无理由是从哪天开始算的？」，top1 是已废止的 P-009：`废止余弦 0.753 ｜ 现行 P-003 余弦 0.730 ｜ 排名 1` → 向量只算「像不像」，「已废止」不参与相似度 → 检索加「版本消解」按状态字段剔除 → 废止版泄漏 0。
3. **接口层 404 / 409 拆穿防枚举话术** —— 「单不存在」回 `404 UNKNOWN_REQUEST`、「不是你的单」回 `409 REJECTED` → 状态码本身也是回答，能拿来枚举单号 → 统一回 `409 REJECTED`（同一句话）。

---

## 目录结构

```
agent_cs/
├─ README.md
├─ requirements.txt        # 依赖（pip install -r requirements.txt）
├─ .env.example            # 环境变量模板（复制成 .env；.env 不提交）
├─ .gitignore
├─ 录屏脚本-3分钟.md        # 3 分钟演示的 7 段分镜（命令 + 预期输出 + 口播）
├─ 演示视频-3分钟.mp4       # 幻灯片 + 系统配音版演示视频（2 分 51 秒）
├─ src/
│  ├─ app.py               # FastAPI 五扇门 + /ask 三个出口记 12 栏小票
│  ├─ retrievers.py        # 检索层：向量粗筛 → 版本消解 → rerank → 三态（不碰大模型）
│  ├─ generator.py         # DeepSeek 生成（只有 hit 调它），规矩 + 纸条 + 问题
│  ├─ metrics.py           # 小票账本：new_request_id() / record_metric()（threading.Lock）
│  ├─ stress_ask.py        # 压测：20 并发 × 50 次 → QPS / P50 / P95 / 错误率
│  ├─ graph_demo.py        # LangGraph 三站：检查 → 审批(interrupt) → 落账
│  ├─ tools.py             # 四个工具：查单 / 申请退款 / 查进度 / 落账
│  ├─ orders_db.py         # SQLite orders + refunds（3 单假数据：A1001 paid / A1002 shipped / A1003 refunded）
│  ├─ eval_retrieval.py    # 28 条检索评测
│  ├─ diag_version.py      # 诊断：废止版到底排第几
│  ├─ bench_retrieval.py / probe_hard_queries.py
│  ├─ reset_db.py / audit_query.py
│  └─ transaction_demo.py / idem_key_demo.py / settle_demo.py   # 阶段 6 的演示脚本
├─ data/
│  ├─ policies/            # 50 篇政策 md（编号 / 标题 / 正文 / 状态）
│  ├─ eval_cases.jsonl     # 28 条评测集
│  ├─ orders.db            # SQLite 库
│  └─ vectors.npz          # 50 条向量缓存
└─ results/
   ├─ metrics.jsonl        # 小票账本（当前 105 行）
   ├─ stress_round1.json   # 第 1 轮压测原始 50 条（加锁前）
   └─ stress_round2.json   # 第 2 轮压测原始 50 条（加锁后）
```