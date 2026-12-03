# 法规语义检索优化升级计划（2026-12-03）

> 适用项目：`bpfio/logbook`，主数据空间：`taxbase`（5,057 部法规）
> 编制依据：2026-12-03 生产实测、仓库历史核对（`git log`）与 DEVLOG 台账
> 状态：P0 已完成并上线；P1 起待批准

---

## 一、实测基线（2026-12-03）

| 项目 | 实测值 |
|---|---|
| 法规记录 | 5,057 条（`tax_regulation`） |
| 正文总量 | 9,653,210 字符（平均 1,909，最长 167,276） |
| 已建向量 | 5,055 / 5,057 |
| 向量真伪 | 真向量（与全文嵌入余弦 0.9999） |
| 星火嵌入延迟 | 4.09 ~ 5.36 秒/次 |
| 修复前超时 | 0.5 秒 → 每次查询落入 `deterministic_fallback` |
| 修复后标题查询 | 0.78 |
| 修复后正文长片段查询 | 0.84 |
| 修复后短问句查询 | 0.08（整篇 2,000 字向量稀释） |
| 切片 dry-run | 1,857 部长法规 → 12,468 片（平均 642 字，最长 800，doc_no 最长 83） |
| 金标基线（20 问） | recall@5 = 0.60，MRR@5 = 0.4167 |
| 嵌入延迟波动 | 0.5 ~ 8.7 秒；6 秒超时下 20 次查询仍有 2 次降级，已上调至 12 秒 |
| 数据基线备份 | `logbook_20261203_1045_pre_chunk.dump`（35MB，sha256 b0126dac…） |

结论：向量与索引本身健康；问题有两层——查询端超时（已修）与整篇单向量导致的长度稀释（待切片）。

## 二、根因（已定论）

1. `get_embedding` 默认超时 0.5 秒，星火实际 4~5 秒，超时后静默返回 768 维 SHA256 伪向量。
2. 调用方不检查 `source`，伪向量被当成真向量参与余弦检索，排序退化为噪声。
3. `extract_record_embed_text` 对整条记录取前 2,048 字符做单向量，短问句与整篇向量的相似度被稀释到 0.08 量级，低于 0.40 阈值。
4. 代码库历史上从未实现切片（无相关 commit / 分支）。

## 三、目标与非目标

目标：

- 语义检索对"短问句"可用，条款级可定位；
- 嵌入失败可见、可观测，不再静默降级；
- 全程不动父法规数据，可回滚。

非目标：

- 不更换 PostgreSQL/pgvector 底座；
- 不引入独立向量数据库；
- 不重写采集器（复用现有 payload）。

## 四、阶段计划

### P0 查询超时止血（已完成）

- `deploy/qnap/compose.yaml` 与 `.example` 增设 `EMBEDDING_TIMEOUT`，先 6 秒后按实测上调至 12 秒；
- 生产双容器 `down/up` 对齐 netns；
- 验证：`source=spark_maas`，标题查询 0.78、正文长片段 0.84；6 秒时仍有 2/20 降级，12 秒后复测通过。

### P1 代码止血（本地完成，待部署）

- `vector.py`：伪向量默认禁用（`LOGBOOK_ALLOW_PSEUDO_VECTOR=0`）；失败返回 `None + reason`；超时可配。
- `mcp_server.py`：写侧仅在 `source=="spark_maas"` 时落向量；查询侧遇降级直接走全文，并在 `search_mode` 标注。
- `doctor`：增加嵌入探针（provider / 延迟 / 是否降级），结果短缓存。
- 查询向量 LRU 缓存（同一问题重复检索免 4 秒等待）。
- 单测：伪向量不入库、降级路径、缓存命中、探针输出。

落地情况：`vector.py` 已改造（伪向量默认禁用、失败带 reason、LRU 缓存、超时默认 12 秒）；`mcp_server` 写侧只落真向量、检索返回 `embedding_source/embedding_reason`；`doctor` 增加嵌入探针；顺带修复 `bulk_upsert_records` 子记录不幂等的缺陷。

验收：`gate.sh unit` 91 项全绿（新增 9 项）；线上部署后 `search_mode` 不再出现"假语义"。

### P2 法规切片（预计 2~3 天，含试点）

策略：

- 超过 1,200 字的法规才切；短文保持整篇单向量。
- 切分优先级：`第X条` → `一、二、` → `（一）` → 长度窗口（400~800 字）。
- 单条过短（<120 字）与相邻条合并，目标片长 300~800 字。
- 预计片数 1.5 万 ~ 2.5 万（按实测 9.65M 字符与平均 5.4 条估算）。

dry-run 实测：5,057 部中 3,200 部为短文跳过，1,857 部需切分，共产出 12,468 片；平均 642 字，最大 800 字，`doc_no` 最长 83 字符，无重复。

零丢字验证（2026-12-03）：导出全部 5,056 篇正文（27MB JSONL），本地逐篇切片后按空白归一化比对，
1,857 篇切片文档的覆盖率最小/中位/平均均为 **1.0000**，`coverage < 0.99` 的文档数为 **0**，
切片总数 12,468 与 dry-run 完全一致。

50 篇试点（2026-12-03 已执行）：743 片入库，父法规 5,057 条未变，孤儿 0；743 片全部完成星火向量化
（0 失败，平均 5.5 秒/片，8 并发，623.7 秒）。抽样检索"不得领用开具专用发票"：整篇向量 0.7232，
条款向量 0.7760，并精确命中 `国税发〔2006〕156号#A004` 与 `#A002`。

数据设计：

- 新数据集 `tax_regulation_article`，父记录 `tax_regulation` 不变；
- 子记录 `parent_id` 指向父单，`doc_no = <父单号>#A<序号>`（≤128 字符）；
- payload：`law_title`、`authority`、`article_no`、`text`、`parent_doc_no`、`effective_date`。

流程：

1. 容器内脚本直连库，`--dry-run` 输出片数、超长 doc_no、重复项；
2. 先切 50 篇人工抽检 20 条；
3. 全量切分，按 200 条/事务提交；
4. 计数校验：父记录数不变、子记录数符合 dry-run、无孤儿 `parent_id`。

回滚：按数据集整体置 `cancelled`，父数据零影响。

### P3 批量向量化（预计 1 晚，方案 A）

- 星火嵌入，并发 8~16，指数退避限流，断点续跑；
- 2.5 万片：并发 8 约 3.5 小时，并发 16 约 1.7 小时；
- 抽样 200 片验收：向量非空率 100%，`source=spark_maas`。

工具已就绪：

- `scripts/embed_chunks.py`：并发 8~16、单条重试 2 次、断点续跑（checkpoint）、只更新 embedding 列、失败原因统计；默认 dry-run。
- `scripts/rollback_chunks.py`：默认 dry-run；`--mode cancel` 批量置 cancelled，`--mode delete --confirm` 物理删除；父记录永不触碰。
- 实测：星火嵌入单次 0.5~8.7s，并发 8 时 12,468 片预计 1.5~2.5 小时。

### P4 检索改造与精排（预计 1~2 天）

- `record_search` 支持切片召回：返回 `parent_id` + 300 字片段，不返回整篇；
- 同一父单最多保留 1~2 片；
- 可选接入 `xop3qwen8breranker` 精排：向量召回 Top 50 → rerank → 阈值过滤；
- 校准 `min_score`（切片后分布变化，以金标集为准）。

验收：20 条金标查询 recall@5 ≥ 0.8，MRR ≥ 0.6；短问句可定位到具体条款。

### P5 发布与治理（0.5 天）

- 版本 0.8.2；`gate.sh full`；DEVLOG 任务 `closed` + commit + 证据；
- `compose.yaml` 与 `.example` 同步；生产部署与回滚演练；
- 观测：嵌入失败率、检索 P95 延迟、切片增长量。

## 五、风险与回滚

| 风险 | 处置 |
|---|---|
| 伪向量已污染历史数据 | P1 增加审计脚本，按签名（max abs≈0.0361）识别；重嵌前备份 |
| 切片 doc_no 超长/重复 | dry-run 预检 + 唯一索引幂等 upsert |
| 星火限流 | 并发上限 + 指数退避 + 断点续跑 |
| 查询 4 秒延迟 | LRU 缓存 + 前端超时提示；批量场景可接受 |
| 生产部署失败 | 镜像回退 0.8.1；数据侧不动父表 |

## 六、待决事项

1. 切片范围：全量 5,057 部，还是先做现行有效/高频主题？
2. 精排是否纳入本期（需轮换后的 rerank key 写入 NAS `.env`）。
3. 生产发布时间窗（切片与向量化期间库为只读还是可写）。

## 七、复现命令

### 7.0 2026-12-03 下午增补 (仪器 + 排序)

P4 的检索改造已先行落地, 不再等全量切片:

| 能力 | 入口 | 状态 |
|---|---|---|
| 金标评测 (候选 50 → 父单聚合 → 前 5) | `logbook eval --dataset tax_regulation --candidates 50` | 完成 |
| 生产只读评测 (未部署时) | `LOGBOOK_SSH_TARGET=<host> python scripts/eval_remote.py ...` | 完成 |
| 混合检索 RRF(k=60) | `record_search(..., search_mode="hybrid")` | 完成, 默认仍 legacy |
| 时效加权 (废止 ×0.85) | 自动 (法规数据集) / `LOGBOOK_VALIDITY_PENALTY` | 完成 |
| 可选精排 | `record_search(..., rerank=true)` + `RERANK_API_KEY` | 完成, 待密钥轮换 |

修正后的整篇基线: recall@5 = 0.70, MRR@5 = 0.4917 (原 0.60 / 0.4167 为尺子失真);
叠加时效 (废止 ×0.85) 与权威性 (effect_level=other ×0.95) 加权后: **recall@5 = 0.75, MRR@5 = 0.56**。
部署前用反解查询向量在本地备份库复现 (留出验证 max_err ≤0.0093, corr ≥0.997), legacy 结果与生产完全一致。
已知边界: `simple` 分词对中文长句几乎不切词, 全文通道只对文号/术语精确匹配有效;
语义召回仍依赖向量通道, 中文分词 (zhparser/pg_trgm) 属后续独立议题。

**min_score 校准 (整篇基线, 20 题实测)**: 期望文档得分区间 0.5688~0.8357 (中位 0.6987),
Top5 内非期望文档最低 0.5569 —— 两者区间重叠, 说明该嵌入模型的余弦分数高度压缩,
任何全局阈值都无法在"不漏"和"不噪"之间切开。结论: 保持 min_score=0.40 作为防呆下限,
精度交给父单聚合 + 混合融合 + 精排; 切片完成后再用同一金标重算一次分布。

```bash
# 嵌入链路探针
ssh admin@<nas-host> 'docker exec logbook-app python -c \
  "import asyncio;from logbook.vector import get_embedding;print(asyncio.run(get_embedding(\"增值税\")))"'

# 向量覆盖统计
docker exec logbook-postgres psql -U postgres -d logbook -tAc \
  "select dataset_code,count(*),count(embedding) from shared.records where project_id='taxbase' group by 1;"
```
