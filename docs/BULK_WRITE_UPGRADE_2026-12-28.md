# 大数据批量写入与向量化升级

日期: 2026-12-28

## 问题

原在线批量入口在 `with_embedding=True` 时逐条同步调用向量接口。全部记录完成向量化后才进入数据库事务，期间没有批次内进度。向量请求每次新建 HTTP 客户端，429/5xx 重试不读取 `Retry-After`。数据库层虽然使用一个事务，但内部逐条执行 SQL。批量接口还会在向量失败后返回无提示的成功。

后续生产现场补充显示，8 路并发写入还能占满数据库连接池的全部 3 个连接。原 `pool.acquire()` 没有超时，排队请求会一直等待，只读 SQL 也只能等待连接，直到客户端在约 180 秒处取消，表面上只剩空的 `TimeoutError`。

## 已完成改动

### 可观测性

- 增加请求关联 ID，贯穿 MCP 入口、向量请求和数据库写入。
- 增加单行 JSON 日志格式，默认写 stderr，支持 `LOGBOOK_LOG_FORMAT=text` 与 `LOGBOOK_LOG_LEVEL`。
- 对 API Key、Authorization、密码、Token、完整 payload、正文和记录列表做结构化脱敏。
- 批量写入记录开始、完成和失败事件，以及 validation、text extraction、embedding precheck、embedding、database 各阶段耗时。
- 向量批次记录并发、成功、跳过、失败、原因、尝试次数、限流冷却和总耗时。
- 离线任务按批记录首尾 ID、处理量、失败量、吞吐量、检查点和时间预算。
- MCP 响应新增 request_id、embedding_status、embedded、embedding_reused、skipped_empty、embedding_failed、failure_reasons、stage_timings 和 database_stage_timings。

### 正确性

- 在线写入、通用补齐任务与历史回填共用同一嵌入文本提取规则。
- `EmbeddingResult` 保留 HTTP 状态、可重试性、Retry-After、实际尝试次数和结果来源。
- 缺少密钥、空文本、400 等终止性错误不再反复重试。
- `strict_embedding=True` 在数据库事务前拒绝不完整向量批次。
- 默认允许业务记录落库，但必须回显 `partial`、`failed` 或 `skipped`，不再无提示成功。
- 记录保存 `record_hash` 和 `embedding_text_hash`。正文变化且没有新向量时清空旧向量并标记待更新。
- 相同内容重复导入时跳过向量请求和不必要的数据库写入。
- 单条 patch 合并前无法可靠提取最终正文，因此不再用局部载荷生成向量，改为合并后标记待更新。

### 并发与限流

- 在线和离线向量化共享受限并发实现，默认在线并发 4、离线并发 8，均可配置。
- 一次批次共享一个 HTTP 客户端，重试复用连接。
- 支持 `Retry-After`、指数退避、抖动、批次共享冷却、连续失败熔断和整批时间预算。
- 同步向量化单批默认最多 500 条，MCP 总批量默认最多 1000 条。

### 数据库写入

- 批量新增、更新和仅向量更新改为按类别调用 `executemany()`。
- 与单条 upsert 使用相同事实键事务级 advisory lock，并按固定键顺序取锁。
- 新增整批时间预算和最大记录数；超预算会在提交前回滚。
- 批量写入增加服务端单写者队列，默认并发 1，使 3 个连接中的其余连接能继续服务只读查询。
- 写入队列等待、连接池获取均设置可配置超时，并返回带具体阶段的错误，不再无限等待或产生空 `TimeoutError`。
- `bulk_import_records()` 委托统一批量 upsert，Excel 导入不再绕过新路径。
- 新增迁移 `sql/25_record_hash_embedding_state.sql`，增加 `record_hash`、`embedding_text_hash`、`embedding_status` 与缺失向量部分索引。
- 迁移 25 不回写存量向量状态。写入路径依据 `embedding IS NOT NULL` 与当前文本哈希即时判断旧向量有效性，避免在迁移锁内重写全表。

### 脚本收敛

- `scripts/embed_chunks.py` 成为通用补向量实现，支持并发、检查点、原子替换检查点、时间预算、熔断和失败状态记录。
- `scripts/backfill_embeddings.py` 改为兼容入口，转发到统一实现。
- 历史 `scripts/reembed_768.py` 也改用公共批处理和集合化更新。
- 正常断点恢复继续从 `embedding IS NULL` 集合重新扫描，失败项不会因检查点 ID 已前进而永久跳过。

## 配置

| 配置 | 默认值 | 说明 |
|---|---:|---|
| `LOGBOOK_LOG_FORMAT` | `json` | json 或 text |
| `LOGBOOK_LOG_LEVEL` | `INFO` | 日志级别 |
| `EMBEDDING_BATCH_CONCURRENCY` | `4` | 在线向量批处理并发 |
| `EMBEDDING_MAX_CONSECUTIVE_FAILURES` | `8` | 连续失败熔断阈值 |
| `EMBEDDING_BATCH_MAX_SECONDS` | `300` | 向量批次总时间预算 |
| `LOGBOOK_MAX_EMBED_BATCH_SIZE` | `500` | 在线同步向量化单批上限 |
| `LOGBOOK_BULK_MAX_RECORDS` | `1000` | 单次 MCP 批量写入上限 |
| `LOGBOOK_BULK_TOTAL_TIMEOUT` | `300` | 数据库整批预算 |
| `LOGBOOK_BULK_WRITE_CONCURRENCY` | `1` | 服务端批量写并发 |
| `LOGBOOK_BULK_QUEUE_TIMEOUT` | `60` | 写入队列等待上限 |
| `LOGBOOK_POOL_ACQUIRE_TIMEOUT` | `30` | 数据连接池获取上限 |

## 隔离基准

环境为本机隔离 PostgreSQL 17，不调用真实向量接口。基线与改造后分别使用新建数据库。每项执行 3 次，下表为墙钟耗时中位数，单位毫秒。

### 无向量负载

| 场景 | 行数 | 变化前 | 变化后 |
|---|---:|---:|---:|
| 新增 | 50 | 19.94 | 15.80 |
| 新增 | 100 | 39.85 | 31.16 |
| 新增 | 500 | 173.07 | 144.91 |
| 更新 | 50 | 24.96 | 19.02 |
| 更新 | 100 | 77.57 | 60.91 |
| 更新 | 500 | 159.36 | 144.00 |
| 重复导入 | 50 | 28.19 | 6.71 |
| 重复导入 | 100 | 31.61 | 12.21 |
| 重复导入 | 500 | 153.11 | 53.91 |

### 带 768 维占位向量

| 场景 | 行数 | 变化前 | 变化后 |
|---|---:|---:|---:|
| 新增 | 50 | 59.45 | 31.41 |
| 新增 | 100 | 135.49 | 114.90 |
| 新增 | 500 | 698.98 | 609.55 |
| 更新 | 50 | 73.01 | 38.86 |
| 更新 | 100 | 148.87 | 133.52 |
| 更新 | 500 | 709.75 | 378.45 |
| 仅补向量 | 50 | 40.49 | 15.29 |
| 仅补向量 | 100 | 146.85 | 29.85 |
| 仅补向量 | 500 | 749.39 | 135.09 |

基准数据由 `scripts/benchmark_bulk_write.py` 生成。结果只反映本机隔离库，生产网络、机械盘和真实上游限流仍需部署后观测。

## 验证

- 非集成测试 170 项通过，41 项集成测试中 39 项通过。
- 单元测试覆盖连接复用、受限并发、Retry-After、永久错误不重试、连续失败熔断、时间预算、部分失败统计、严格模式、请求 ID、日志脱敏、内容哈希和检查点原子替换。
- 隔离数据库验证同一内容跳过、正文变化清空旧向量、仅补向量、单条全量更新和 patch 合并后的向量失效。
- 迁移 `01` 到 `25` 在全新 PostgreSQL 18.6 隔离库全部成功，第二次执行显示 `applied=[]`。
- PostgreSQL 17 与 PostgreSQL 18.6 上各有两项旧混合检索断言失败，改造前基线代码在两个数据库上同样失败。这两项属于既有检索测试问题，未归因于本次导入改动。

## 运行流程

大数据导入建议先快速写业务记录，再离线补向量:

```bash
LOGBOOK_BULK_MAX_RECORDS=500 python scripts/import_excel_records.py ...
python -m scripts.embed_chunks \
  --project <project> --dataset <dataset> \
  --apply --concurrency 4 --batch-size 100 --max-seconds 3600 --resume
```

MCP 调用可传 `with_embedding=False` 完成入库，随后执行补向量任务。小批数据可以继续使用 `with_embedding=True`，并通过响应中的 `embedding_status` 判断完整性。

## 未执行项

- 未连接真实向量接口，未验证生产网关的实际并发配额与原生多输入能力。
- 未修改生产数据库，未部署容器，未执行 commit 或 push。
