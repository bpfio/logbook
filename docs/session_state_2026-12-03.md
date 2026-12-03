# 会话状态归档（2026-12-03）

## 一、主题

法规语义检索升级（taxbase）＋ 工程减法 ＋ 生产部署与 50 篇试点。

## 二、生产状态（2026-12-03 12:10 左右）

| 项目 | 状态 |
|---|---|
| 镜像 | `logbook:0.8.1-p1`（compose 已切换，备份 `compose.yaml.bak_p1_20261203`） |
| 容器 | `logbook-app` / `logbook-postgres` 均 Up，restarts=0 |
| 迁移 | `schema_migrations = 19`；`p_records_select` 已含 public_safe 分支 |
| 嵌入 | `EMBEDDING_TIMEOUT=12`；doctor 探针 `spark_maas 768 维` |
| 简报 | 不再输出 mailbox 未读计数 |
| 备份 | `backups/logbook_20261203_1045_pre_chunk.dump`（35MB，sha256 b0126dac…，NAS + 本地两份） |

## 三、代码变更

### 嵌入与检索

- `src/logbook/vector.py`：伪向量默认禁用、失败返回 None+reason、LRU 查询缓存、超时默认 12 秒。
- `src/logbook/mcp_server.py`：写侧只落 `spark_maas`；检索回显 `embedding_source/reason`；doctor 探针；`record_upsert` 回显 project。
- `src/logbook/cli.py`：doctor 增加嵌入链路检查。
- `src/logbook/db.py`：子记录批量幂等；信箱读路径改系统面 + record_id 回读；RLS 策略与迁移 19 对齐。

### 减法

- 信箱 3 个工具、租约 4 个工具标注 DEPRECATED；`agent_collaborate` prompt 改为分支/worktree 指引。
- 简报移除信箱未读；README 去信箱/租约宣传。
- 脚本与测试从兼容视图改为直查 `shared.records`。

### 数据库

- 新增 `sql/19_public_safe_visibility.sql`：public_safe 手记全局可读，写仍限项目成员。
- `migrate.py`：全新库 15→16 兼容 shim（DROP 旧视图 + 补别名视图）；历史迁移 13/16 保持生产版本不变。
- `deploy/test/compose.yaml` + `test_db.sh` + `gate.sh`：测试库改为空库启动 + `migrate up` 单一 schema 来源。

### 工具与文档

- `scripts/chunk_regulations.py`、`embed_chunks.py`、`rollback_chunks.py`、`eval_retrieval.py`
- `docs/pilot_ids.txt`、`docs/PLAN_EMBEDDING_UPGRADE_2026-12-03.md`、`docs/DEPLOY_P1_RUNBOOK.md`、`docs/SIMPLIFICATION.md`、`docs/AGENT_MEMORY.md`、`docs/golden_queries_taxbase.json`

## 四、数据变更（试点）

- 50 篇长法规 → 743 片 `tax_regulation_article` 子记录；父法规 5,057 条未变；孤儿 0。
- 743 片全部向量化：0 失败，平均 5.5 秒/片，8 并发，623.7 秒。
- 抽样检索：整篇 0.7232 → 条款 0.7760，命中 `国税发〔2006〕156号#A004/#A002`。
- 全量零丢字验证：5,056 篇逐篇比对，覆盖率 1.0000。

## 五、门禁

`bash scripts/gate.sh full` → **5/5 全绿**：
unit、integration（41/41）、replay（23/23）、measure_brief、dedup dry-run。

## 六、关键教训

1. **历史迁移不可改**：修改 `sql/13`、`sql/16` 触发 checksum 校验，生产启动重试 60 次后循环退出；只能新增迁移。
2. **netns 脱节**：app 先于 PG 就绪退出会换 netns，必须 `down/up` 协同重建；本次部署再次验证。
3. **参数上限**：回放脚本 `limit=500` 被 MCP 上限 200 拒绝，错误体被当空结果，读回恒为 0。
4. **双份真相**：`db.py` 内置 RLS 策略会覆盖迁移定义，public_safe 因此一度不生效；已对齐并列为后续收敛项。

## 七、待办

1. 全量切片与向量化：12,468 片，按 1.19 片/秒约 2.9 小时，支持断点续跑（需确认）。
2. 金标复测：全量完成后跑 `eval_retrieval.py --dataset tax_regulation_article --aggregate-parent`。
3. rerank 密钥轮换后写入 NAS `.env`，评估 `xop3qwen8breranker` 精排。
4. 兼容视图层与多租户 RBAC 的后续减法（见 `docs/SIMPLIFICATION.md`）。

## 八、回滚

- 镜像：compose 改回 `logbook:0.8.1` 后 `down/up`。
- 数据：`scripts/rollback_chunks.py --mode cancel --confirm`（父记录不动）。
- 数据库：基线 dump 恢复到独立库验证后再切换。

---

# 下午续篇：仪器 + 排序整改（DEV-2026-12-03-09 ~ 14）

## 九、本段做了什么

| 项 | 状态 | 证据 |
|---|---|---|
| `logbook eval` 子命令 + `evaluation.py` 核心 | 完成 | `tests/test_evaluation.py` 8 项；CLI `--help` 可用 |
| 评测尺子修正（候选 50 → 父单聚合 → 前 5） | 完成 | 整篇基线 recall@5=0.70 / MRR=0.4917（原 0.60/0.4167 为失真） |
| 时效 + 权威性加权 | 完成 | 20 题实测 recall@5=0.75 / MRR@5=0.56（加权前 0.70/0.4917） |
| 混合检索 RRF(k=60) + `search_mode` 回显 | 完成 | `tests/test_search_hybrid.py`；legacy 路径原样保留 |
| 时效加权（废止 ×0.85，仅法规数据集） | 完成 | 集成用例断言同向量下已废止排后 |
| pgvector 性能悬崖（通用计划 + seqscan） | 完成 | 5,057 条：legacy p50 15ms，hybrid p50 37.6ms |
| RLS 收敛为迁移单点 + doctor 断言 | 完成 | `db.py` 仅断言；doctor 增巡检行 |
| 可选精排通道 | 完成（待密钥） | `tests/test_rerank.py` 4 项离线用例 |
| MCP `Transport closed` 定位 | 完成（结论） | 服务端 JSON-RPC 全通；客户端长连接空闲后失效 |

## 十、本段新增的坑（重要）

1. **评测口径**：聚合前截断会让 recall@5 变成 recall@2；候选池与展示位必须分离。
2. **通用计划**：asyncpg 第 6 次执行切 generic plan，HNSW 退化为全表扫描（250ms→2.5ms）。已在连接初始化强制 `plan_cache_mode=force_custom_plan`。
3. **宽投影悬崖**：选 `payload` 且 `LIMIT>=25` 时规划器改走 Seq Scan（390ms）；融合通道用事务内 `SET LOCAL enable_seqscan=off` 规避。
4. **`hnsw.ef_search` 不是越大越好**：本数据集 40→45 即触发计划翻转（14ms→300ms），提升召回要连同计划稳定性一起验证。
5. **MCP 长连接**：空闲后首调失败；评测/巡检优先走短连接通道（`scripts/eval_remote.py`、`ssh ... logbook doctor`）。
6. **反解测量法**：部署前用"生产 Top800 得分 + 备份库向量做最小二乘"反解查询向量（留出验证 max_err≤0.0093、corr≥0.997），可在本地复现生产检索做策略对比；仅用于对比，不作验收依据。
7. **条款级 A/B（真实数据）**：试点 743 片上用"正文条文摘句"做已知条目检索，条款级 10/10 命中前 5，整篇只有 7/10（海关法 1 vs 19、企业所得税法 2 vs 16）。切片语料仅覆盖 50 篇，属方向验证而非全量结论。

## 十一、仍需用户裁决

1. 全量切片 + 向量化（12,468 片，约 2.9 小时，可断点续跑/可 cancel 回滚）。
2. 生产部署本次改动（迁移无需新增；含 `logbook eval`、hybrid、RLS 断言、精排）。
3. rerank 密钥轮换（对话中曾泄露）后写入 NAS `.env`，再评估精排收益。
4. 部署后跑金标对比：`logbook eval --search-mode hybrid --candidates 50`，决定是否把 hybrid 设为默认。
