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

---

# 生产落地篇（2026-12-03 下午～晚间）

## 十二、最终生产状态

| 项 | 值 |
|---|---|
| 镜像 | `logbook:0.8.5`（双容器 Up，restarts 0） |
| 数据 | `tax_regulation` 5,057（父单未改）；`tax_regulation_article` **16,330 片，向量 16,330/16,330** |
| 完整性 | 孤儿 0、重复 doc_no 0、平均 591 字、最大 800 字 |
| doctor | PostgreSQL 18.6 / RLS 4 条 / 嵌入 spark_maas 768 维 |
| 默认检索面 | **taxbase 未指定 dataset 时自动走 `tax_regulation_article` 并父单聚合**，返回法规号 |

## 十三、金标准验收（20 题，生产实测）

| 路径 | recall@5 | MRR@5 |
|---|---|---|
| 整篇 `tax_regulation` | 0.75 | 0.560 |
| **条款集 `tax_regulation_article`（默认）** | **0.80** | **0.5767** |
| 整篇+条款 合并 | 0.80 | 0.5558（更差，不采用） |

结论：recall 达标；MRR 差 0.023，缺口集中在"语义近但版本/形态不同"的 4 题，属于精排（cross-encoder）该解决的区间。

## 十四、本日生产事故与处置（按时间）

1. **批量写入 20s 超时**：NAS 机械盘单条 UPDATE 实测 229ms（HNSW 维护），200 行批量必挂。
   → 命令超时缺省 60s、批量单语句 180s（`LOGBOOK_BULK_TIMEOUT`）；本次运行以 600s 执行。
2. **批量插入唯一键竞态**：后台进程与前台残留进程并发，`INSERT` 撞 `uq_records_project_dataset_doc`。
   → `bulk_upsert_records` 改为 `ON CONFLICT DO UPDATE`（`RETURNING xmax=0` 区分插/更）。
3. **autovacuum 抢 I/O**：两次导致批量写入停滞；导入窗口内 `autovacuum_enabled=false`，完成后恢复并 `VACUUM ANALYZE`。
4. **条款集只覆盖 37% 语料**（原设计只切长文）：单查条款集 recall 仅 0.35，联合检索 0.70~0.40。
   → 改为短文单片入集，16,330 片补齐后单查 0.80。

## 十五、版本迭代轨迹

- `0.8.2`：评测子命令、混合检索、时效/权威先验、RLS 单点、精排通道、HNSW 性能修复。
- `0.8.3`：条款集补全（短文单片）+ `ON CONFLICT` 幂等 + 超时放宽。
- `0.8.4`：默认检索面切到条款集（taxbase）+ 聚合默认开启；compose 增加 `RERANK_*` 注入点。
- `0.8.5`：父单聚合对外返回**法规号**（片段号保留在 `chunk_doc_nos`）。
- `0.8.6` / `0.8.7`：精排接线与权重可调（实测负收益，默认关闭）；金标文件随镜像分发（0.8.8 补）。
- `0.8.8`：默认检索模式 legacy→hybrid（db/mcp/eval 三处）；全文与向量等权 RRF；新增文号精确通道（doc_no 等值/前缀 + 括号全半角归一，权重 3.0）；空格分隔的多关键词改为**候选池内命中词覆盖度加成**（零额外 I/O）。

## 十五之二、0.8.8 检索整改实测（2026-12-03 18:20）

| 场景 | 结果 |
|---|---|
| `财税〔2019〕13号`（默认调用） | 首位返回该法规，`score=1.0`，`channels=[exact, fulltext]` |
| `国家税务总局公告2021年第28号` | 首位返回该公告（0.8.7 时第 1 位是无关法规） |
| `小微企业 增值税 免税 月销售额` | 命中词覆盖度 1.0 的指引类文档进入前 5，热缓存 22–330ms |
| 20 题金标（hybrid 默认） | recall@5 **0.80** / MRR@5 **0.5767**，与切默认前逐题名次完全一致（无回归） |
| 单次检索延迟（金标 p50） | 326ms（含每次查询的嵌入调用） |

## 十五之三、0.8.8 部署事故：生成列 OOM（F-OOM-REWRITE）

- 尝试给关键词子串召回加 `search_text` 生成列，需整表重写并重建 HNSW 索引。
- 在 128MB 内存上限的 postgres 容器内被 OOM 杀掉（signal 9），触发崩溃恢复约 40 秒。
- 处置：立即取消该 DDL，改为"候选池内覆盖度加成"；恢复后核验 5,057 父单 / 16,330 片 / 16,330 向量全部完好，无 `search_text` 列残留。
- 结论：该宿主 shared_buffers 受限，**任何全表扫描或大 DDL 都不能进检索热路径**；全库子串扫描实测冷缓存 2–10 秒，已否决。
- 附带清理：NAS `/tmp`（64MB tmpfs）被 15:04 遗留的 `logbook-0.8.2.tar.gz` 占满，已删除（可重新构建，不影响运行）。

## 十六、待办

1. **精排已试并否决**：密钥已注入 NAS `.env`（0.8.7 起 `rerank_available=True`），但金标实测为负收益——
   纯精排 0.70/0.4408、w=0.2 → 0.70/0.5142、w=0.4 → 0.75/0.52，均低于不开启的 **0.80/0.5767**。
   故 `rerank` 保持可选、默认关闭；权重经 `RERANK_VECTOR_WEIGHT` 可调，换模型后可重测。
2. 补 2 条缺向量记录（`PROBE-ALIAS-TEST` 探针残留 + 2026 铁路电子发票公告）。
3. 架构改进（下一版）：把**切分挪进入库路径**（写时切、异步向量化），避免"事后回填 + 覆盖漂移"。
4. 密钥轮换：`RERANK_API_KEY` 曾在对话中明文出现，虽已按要求注入，仍建议在讯飞控制台轮换后替换。

## 十七、回滚

- 镜像：compose 改回 `logbook:0.8.3`（或 0.8.2）后 `docker compose down/up`。
- 条款集：`python scripts/rollback_chunks.py --mode cancel --confirm`（检索默认已排除 cancelled）。
- 数据库：`backups/logbook_20261203_1045_pre_chunk.dump`（NAS 与本地各一份，sha256 前缀 `b0126dac…`）。

## 十八、会话交接（2026-12-03 18:30，最新）

### 当前生产状态

| 项目 | 状态 |
|---|---|
| 代码 | 本地 `main` = 远端 `bpfio/logbook`（`9425082`，本段随后提交一并推送），工作区 clean |
| 镜像 | `logbook:0.8.8`（容器内 `logbook.__version__` = 0.8.8，代码 sha256 与本地 HEAD 逐位一致） |
| 容器 | `logbook-app` + `logbook-postgres pgvector/pg18` 均 Up；compose 备份 `compose.yaml.bak_088` |
| 数据 | 父单 `tax_regulation` 5,057（未改）；条款集 16,330 片，向量 16,330/16,330 |
| 迁移 | `schema_migrations` = 19（**无新增迁移**；尝试中的第 20 条已回退删除） |
| 门禁 | `scripts/gate.sh full` 5/5 全绿（unit / integration / replay 23 笔 / measure / dedup） |

### 本轮交付（0.8.8）

1. **默认检索模式 legacy → hybrid**（`db.search_records`、MCP 工具参数、`logbook eval` 三处一致）。
2. **全文权重 0.5 → 1.0**：对称 RRF；0.5 时全文第 1 名（0.0082）低于向量第 30 名（0.0111），精确命中必被埋。
3. **文号精确通道**：`looks_like_doc_number()` 识别年份方括号/第 N 号查询，`doc_number_variants()` 做去空白 + 全半角括号归一；SQL 先走 `doc_no` 等值/`starts_with(doc_no, 前缀 || '#')`（btree），查不到才回退 `payload->>'parent_doc_no'`。
4. **多关键词覆盖度加成**：空格分隔查询在已召回候选（≤100 条）内按命中词占比排序加成（`LOGBOOK_HYBRID_KEYWORD_BOOST`，缺省 0.15），不做全库子串扫描。
5. **金标随镜像分发**：`COPY docs/golden_queries_taxbase.json`，SSH 白名单壳内 `logbook eval` 无需 `--golden`。

### 实测证据

- `财税〔2019〕13号` → 第 1 名，`score=1.0`，`channels=[exact, fulltext]`；改前目标掉出前 10。
- `国家税务总局公告2021年第28号` → 第 1 名（改前第 1 名是无关法规）。
- `小微企业 增值税 免税 月销售额` → 覆盖度 1.0 的指引类文档进入前 5；热缓存 22–330ms。
- 20 题金标（hybrid 默认）：recall@5 **0.80** / MRR@5 **0.5767**，逐题名次 `[1,23,1,1,1,1,1,5,15,None,2,3,9,1,1,3,1,2,3,3]` 与切默认前完全一致。
- 金标 p50 单次检索 326ms（含每查询一次嵌入调用）；文号查询冷启动 1.4–2.5s（嵌入冷启动为主），热态 0.4s 量级。

### 遗留与下一步

1. MRR 0.5767 距 0.6 差 0.023，缺口是"语义近但版本/形态不同"的 4 题；换精排模型才可能补上（现用 `xop3qwen8breranker` 实测负收益，默认关闭）。
2. 2 条缺向量记录待补：`PROBE-ALIAS-TEST`（探针残留，建议清理）、`国家税务总局 中国国家铁路集团有限公司公告2026年第22号`（金标 #17 期望文档）。
3. 中文正文级关键词检索仍未做：需要 pg_trgm + 足够的 shared_buffers/内存余量，当前 128MB 限制下不可行。
4. 架构改进（下一版）：切分挪进入库路径（写时切、异步向量化）。
5. `RERANK_API_KEY` 曾明文出现，建议控制台轮换后更新 NAS `.env`。

### 运维口径（下次接手直接可用）

- 宿主：`ssh nas`（192.168.1.33），docker 在 `/share/CACHEDEV1_DATA/.qpkg/container-station/bin`。
- 白名单壳：`ssh sysadmin@192.168.1.68 'logbook doctor|eval|status|...'`，只能跑 logbook 子命令。
- 部署：本地 `docker build -t logbook:<ver> .` → `docker save | ssh nas docker load` → 改 compose 镜像 → **必须 `docker compose down && up -d`**（单重启 app 会让 postgres 留在旧 netns）。
- compose 位于 `/share/CACHEDEV1_DATA/Container/logbook/compose.yaml`，密钥在同目录 `.env`，不入仓。
- 回滚：compose 改回 `logbook:0.8.7` → `down/up`（0.8.8 无新增迁移，回退只需换镜像）。
- NAS `/tmp` 是 64MB tmpfs，部署包不要落在那里；本轮已清掉遗留的 `logbook-0.8.2.tar.gz`。

### 台账检查点

- `CHK-20261203-SEMANTIC-P4`（record id 26413，commit_head `1257c46`）：本段 0.8.8 收官状态，含健康项与遗留清单。
