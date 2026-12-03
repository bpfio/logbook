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
