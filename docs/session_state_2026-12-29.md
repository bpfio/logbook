# 会话状态归档 — 2026-12-29

> 后续进展：生产镜像已升级为 `logbook:0.9.5-vgw-2186b12`，最新权威状态与
> 跨主题总归档见 `docs/session_state_2026-12-29_final.md`。本文保留 08:36 CST
> 的批量写入修复与首次部署历史快照。

> 归档快照：2026-12-29 08:36 CST。
> 生产镜像：`logbook:0.9.5-bulkfix-53a8b47`。
> 生产迁移：25。仓库主分支：`main`。

## 一、当前结论

### 已完成

- 完成 Logbook 大数据批量写入、向量化和结构化日志链路升级。
- 修复 8 路并发写入占满 3 个数据库连接、只读 SQL 排队、客户端最终只收到空 `TimeoutError` 的问题。
- 代码已提交并推送至 `bpfio/logbook`。
- 新版本已部署到 QNAP 生产环境。
- 数据库迁移 25 已应用，数据基线未丢失。
- 生产容器已连续运行超过 12 小时，重启次数为 0。
- JSON 结构化日志、单写者队列、连接池超时和阶段计时已在生产生效。

### 当前未完成

- `novel_craft / novel_corpus` 为 7,785 / 7,787 条，仍有 2 条未入库。
- NAS 到向量嵌入网关持续出现 `ReadTimeout`，两次尝试合计约 24.9 秒。
- 语义检索因此暂时降级到全文检索，`with_embedding=true` 的同步导入仍不能稳定使用。
- doctor 的“中文关键词索引未命中”为计划器提示，索引存在，属于非阻塞观察项。

## 二、提交链

| commit | 内容 |
|---|---|
| `388f2fb` | 批量写入、向量并发、结构化日志、哈希去重、迁移 25、脚本收敛与测试 |
| `53a8b47` | 迁移 25 移除全表状态回写，改为纯增量 DDL |
| `d5871c8` | 记录生产部署、备份、验证证据与外部向量网关告警 |

代码提交均推送至 `origin/main`。本状态文件随下一个 docs 提交入库。

## 三、核心代码变更

### 1. 可观测性

- 新模块 `src/logbook/observability.py`。
- 批量写入生成 `request_id`，贯穿 MCP、向量请求和数据库阶段。
- 默认输出单行 JSON 到 stderr，适配 Docker 日志采集。
- 支持 `LOGBOOK_LOG_FORMAT=json|text`、`LOGBOOK_LOG_LEVEL`。
- 记录 validation、文本提取、向量预检、向量生成、数据库阶段的 started/completed 事件。
- 向量阶段记录并发、成功、跳过、失败、重试、限流、冷却、熔断、尝试次数和延迟 p50/p95。
- 数据库阶段记录写队列等待、池等待、校验、查询、写入、提交及新增/更新/跳过数量。
- 离线任务记录首尾 ID、吞吐量、检查点、剩余估计和时间预算。
- API Key、Authorization、密码、Token、payload 和正文自动脱敏。

### 2. 向量化

- `get_embeddings_batch()` 提供受限并发，默认在线并发 4。
- 一次批次共享 `httpx.AsyncClient`，重试复用连接。
- `EmbeddingResult` 保留 HTTP 状态、可重试性、`Retry-After`、尝试次数和失败原因。
- 支持指数退避、抖动、批次共享冷却、连续失败熔断和整批时间预算。
- 400、缺少密钥、空文本等终止性错误不再反复重试。
- 空文本标记为 skipped，不伪装成上游请求失败。
- `records_bulk_upsert` 响应增加嵌入成功、复用、跳过、失败、原因、整体状态和阶段耗时。
- 新增 `strict_embedding`，严格模式下向量不完整会在数据库事务前拒绝整批。
- 默认业务记录仍可落库，但部分失败必须返回 `partial` 或 `failed`，不再无提示成功。

### 3. 数据一致性

- 迁移 25 新增：
  - `record_hash`
  - `embedding_text_hash`
  - `embedding_status`
  - `idx_records_embedding_pending`
  - `idx_records_record_hash`
- 相同内容重复导入会跳过向量请求和数据库重写。
- 正文变化且没有新向量时会清空旧向量并标记待更新。
- 批次号、金额等非嵌入文本变化时保留仍有效的向量。
- 单条 patch 合并前无法取得最终正文，因此不再使用局部载荷生成向量，改为合并后标记待更新。
- 迁移 25 不批量回填旧状态。写入路径通过 `embedding IS NOT NULL` 和当前文本哈希即时判断历史向量有效性。

### 4. 数据库批量写入

- 批量新增、更新和仅向量更新改用 `executemany()`。
- 与单条写入共用事实键事务级 advisory lock，并按固定键顺序取锁。
- 单次 MCP 批量默认最多 1,000 条，同步向量化默认最多 500 条。
- 数据库整批预算默认 300 秒。
- 服务端单写者队列默认并发 1，为只读查询保留连接。
- 写队列等待默认最多 60 秒，连接池获取默认最多 30 秒。
- `pool.acquire()` 不再无限等待。
- `TimeoutError` 映射为明确的 `TIMEOUT`，保留队列、连接池或整批预算原因。
- `bulk_import_records()` 委托统一批量 upsert，Excel 导入不再绕过新路径。

### 5. 补向量脚本

- `scripts/embed_chunks.py` 成为统一通用实现。
- `scripts/backfill_embeddings.py` 保留兼容参数并转发至统一实现。
- 历史 `scripts/reembed_768.py` 也复用公共向量批处理和集合化更新。
- 支持并发、批大小、断点恢复、失败阈值、总时间预算、dry-run 和原子检查点。
- 正常恢复从空向量集合重新扫描，失败项不会因检查点 ID 前进而永久跳过。
- 熔断或时间预算中止后立即停止本轮，复查时仍能找回未发送项。

## 四、配置默认值

| 配置 | 默认值 |
|---|---:|
| `LOGBOOK_LOG_FORMAT` | `json` |
| `LOGBOOK_LOG_LEVEL` | `INFO` |
| `EMBEDDING_BATCH_CONCURRENCY` | `4` |
| `EMBEDDING_MAX_CONSECUTIVE_FAILURES` | `8` |
| `EMBEDDING_BATCH_MAX_SECONDS` | `300` |
| `LOGBOOK_MAX_EMBED_BATCH_SIZE` | `500` |
| `LOGBOOK_BULK_MAX_RECORDS` | `1000` |
| `LOGBOOK_BULK_TOTAL_TIMEOUT` | `300` |
| `LOGBOOK_BULK_WRITE_CONCURRENCY` | `1` |
| `LOGBOOK_BULK_QUEUE_TIMEOUT` | `60` |
| `LOGBOOK_POOL_ACQUIRE_TIMEOUT` | `30` |
| `LOGBOOK_COMMAND_TIMEOUT` | 生产为 `600`，用于迁移 |

## 五、验证与基准

### 自动化验证

- 非集成测试：**170 passed，41 deselected**。
- 隔离 PostgreSQL 17 与 PostgreSQL 18.6：
  - 全新迁移 01–25 成功。
  - 二次迁移 `applied=[]`。
  - 完整旧集成套件均为 39 passed / 2 failed。
- 两项失败的搜索断言在改造前基线上、两个数据库版本上同样失败，属于既有检索测试问题。
- 新导入相关集成测试通过，覆盖：
  - 并发导入幂等
  - 数据库事务回滚
  - 相同内容跳过
  - 正文变化使旧向量失效
  - 非文本字段变化保留向量
  - 仅补向量
  - 检查点恢复
  - 日志脱敏和请求关联
  - 写队列、连接池与超时契约

### 隔离基准

基线与改造后分别使用新建数据库，各重复 3 次，下表中位耗时单位为毫秒。

| 场景 | 行数 | 改造前 | 改造后 |
|---|---:|---:|---:|
| 无向量新增 | 500 | 173.07 | 144.91 |
| 无向量更新 | 500 | 159.36 | 144.00 |
| 内容相同跳过 | 500 | 153.11 | 53.91 |
| 带向量新增 | 500 | 698.98 | 609.55 |
| 带向量更新 | 500 | 709.75 | 378.45 |
| 仅补向量 | 500 | 749.39 | 135.09 |

基准确认向量索引维护占主要成本，但新写入路径和重复导入跳过仍有稳定改善。详细报告见 `docs/BULK_WRITE_UPGRADE_2026-12-28.md`。

## 六、生产部署

### 最终镜像

- 镜像标签：`logbook:0.9.5-bulkfix-53a8b47`
- 镜像 ID：`83500c3fddc98cdea8c0412c9e96792de4b862e41a7cff77ad46dc283480a118`
- PostgreSQL：`pgvector/pgvector:pg18`
- 部署目录：`/share/CACHEDEV1_DATA/Container/logbook`
- 构建方式：基于保留的 `logbook:0.9.5` 离线镜像，仅覆盖新源码、SQL 和脚本，无外网拉取。

### 备份

- 数据库：`backups/logbook_pre_bulkfix_20261228_195205.dump`
- 大小：117,305,825 字节，约 112 MB。
- 文件头：`PGDMP`，校验通过。
- Compose：`compose.yaml.bak_bulkfix_20261228_195205`。
- 旧镜像 `logbook:0.9.5` 保留。

### 部署前数据基线

- records：31,564
- max_id：34,769
- projects：40
- datasets：27
- schema migrations：24
- app / postgres restarts：0

### 迁移问题与处理

第一次启动使用 `388f2fb` 镜像时，迁移 25 在 `ALTER TABLE` 后回写全部向量状态。该回写会在排他锁内产生大量 I/O，超过默认 60 秒命令超时后反复回滚。

处理步骤：

1. 取消迁移并停止新 app。
2. 删除迁移 25 的全表 `UPDATE`，保留列与索引的纯增量 DDL。
3. 通过写入路径即时判断旧向量状态。
4. 提交 `53a8b47`。
5. 生产 Compose 增加 `LOGBOOK_COMMAND_TIMEOUT=600`。
6. 重新构建镜像并执行双容器 `compose down/up`。

最终迁移成功，未发生数据丢失。

## 七、生产验收

### 容器与数据

| 项目 | 部署后结果 |
|---|---|
| app | running，restarts=0 |
| postgres | running，restarts=0 |
| migrations | 25，pending=[] |
| records | 31,564，与部署前一致 |
| max_id | 34,769，与部署前一致 |
| projects | 40 |
| datasets | 27 |
| 新列 | 3 个全部存在 |
| 新索引 | 2 个全部存在 |

### 接口与日志

- `/health` 返回 `200`，版本 `0.9.5`。
- `/mcp`、`/sse`、`/rpc` 均正常。
- JSON 结构化日志已生效。
- 运行时确认：
  - write concurrency = 1
  - queue timeout = 60 秒
  - pool timeout = 30 秒
- 部署后 24 小时 ERROR、TRACEBACK、OOM 数量为 0。
- 容器重建后旧 MCP 会话出现 `unknown or expired session ID` 属预期，客户端重新建连即可。

### 2026-12-29 运行快照

| 项目 | 实测 |
|---|---|
| app 运行 | 约 12 小时，restarts=0 |
| postgres 运行 | 约 12 小时，restarts=0 |
| app 内存 | 76.23 / 512 MiB |
| postgres 内存 | 43.95 / 256 MiB |
| PostgreSQL | 18.6 + pgvector |
| 长事务 | 未发现 |
| `novel_corpus` | 7,785 条 |

## 八、当前问题

### 1. 向量嵌入网关不可用

- doctor 实测 `ReadTimeout`。
- 默认两次尝试合计约 24.9 秒。
- 语义检索自动降级到全文检索。
- 同步 `with_embedding=true` 导入仍会超时。

建议：

- 用 `with_embedding=false` 完成剩余两条业务入库。
- 确认 NAS 到向量 API 的网络、API Key 和服务状态。
- 向量网关恢复后运行独立补向量任务。

### 2. 语料尚差两条

- 目标：7,787。
- 当前：7,785。
- 尚未启动新的客户端导入任务。

### 3. doctor 非阻塞提示

- `LOGBOOK_AGENT_ID` 未设置，只影响审计归属。
- 中文 trigram 索引当前未进入计划器选择；索引存在，数据检索仍可用。

## 九、回滚

### 应用回滚

将生产 Compose 的镜像恢复为旧 `logbook:0.9.5` 或从
`compose.yaml.bak_bulkfix_20261228_195205` 恢复配置，然后执行：

```bash
docker compose down
docker compose up -d
```

迁移 25 只增加列和索引，旧应用代码可忽略这些列，通常不需要数据库回滚。

### 数据库回滚

仅在确认必须恢复数据时执行：

1. 停止 `logbook-app`。
2. 恢复 `backups/logbook_pre_bulkfix_20261228_195205.dump`。
3. 启动双容器并重新验证。

数据库备份包含部署前完整状态，但会丢失备份之后的合法新增数据，使用前必须确认。

## 十、后续优先事项

1. 恢复剩余两条 `novel_corpus`，先以 `with_embedding=false` 入库。
2. 排查 NAS 访问向量嵌入网关的 `ReadTimeout`。
3. 网关恢复后为 `novel_corpus` 补齐缺失向量。
4. 用单写者恢复 `with_embedding=true` 写入，观察 `write_queue_wait_ms`、`pool_wait_ms` 和阶段耗时。
5. 复核 doctor 的 trigram 计划提示。
6. 评估是否把生成式模型用于精排；启用前必须在固定候选集上比较 recall@5、MRR、延迟与成本。
