# Changelog

本项目所有对外可见变更记录于此。格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [Semantic Versioning](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### Added
- 支持 OpenAI-compatible embedding 的 768 维显式请求参数，并新增 `scripts/reembed_batch_file.py`，通过 Batch File 批量回填向量。
- 结构化 JSON 日志、请求 ID、批量写入阶段耗时、向量重试/限流/熔断事件和敏感字段脱敏。
- `records_bulk_upsert` 返回向量完整性、复用数、跳过数、失败原因、阶段计时和数据库阶段明细。
- `strict_embedding` 模式，以及向量批次并发、连续失败阈值和总时间预算配置。
- 迁移 25：`record_hash`、`embedding_text_hash`、`embedding_status` 与缺失向量部分索引。
- 可重复的隔离数据库批量写入基准 `scripts/benchmark_bulk_write.py`。
- `logbook clean-gin` 命令与 `Database.clean_gin_pending_lists()`：清理 `shared.records` 上 trgm / tsv / payload 三个 GIN 索引的 pending list。大文本语料批量入库后应先执行，避免下一次普通 INSERT 触发分钟级清理而被超时打断。

### Changed
- 嵌入文本哈希纳入模型名与维度，切换 embedding 模型时自动避免复用旧向量。
- QNAP 部署模板切换到 `qwen3.7-text-embedding-flash` 的阿里云 MaaS 兼容入口，并补充 PostgreSQL `shm_size` 以支持 HNSW 重建。
- 批量向量化改为共享 HTTP 客户端、受限并发、Retry-After、抖动、共享冷却和熔断。
- 在线与离线入口统一嵌入文本提取和错误分类，旧 `backfill_embeddings.py` 收敛为兼容入口。
- 批量新增、更新和仅向量更新改为 `executemany()`，并增加事实键锁、批次数和整批预算。
- 批量写入增加默认单写者队列、写队列超时和连接池获取超时，避免并发导入占满 3 个连接后拖慢只读请求并无限等待。
- 相同内容重复导入跳过向量请求和无效写入；正文变化且无新向量时清空旧向量并标记待更新。
- `LOGBOOK_BULK_TIMEOUT` 默认 180 → 600 秒，`LOGBOOK_BULK_TOTAL_TIMEOUT` 默认 300 → 900 秒。实测 trgm GIN pending list 清理需要 270 秒，原 180 秒预算会让清理随事务回滚并反复超时。
- `bulk_executemany()` 的 `TimeoutError` 附带可操作提示（先 `logbook clean-gin` 或调大 `LOGBOOK_BULK_TIMEOUT`），MCP `tool_shell` 的空超时兜底也补充 request_id / stage_timings 排查提示。

### Fixed
- 向量化失败不再以无提示的完整成功返回。
- 永久错误不再被离线脚本反复重试，检查点改为原子替换。
- 单条 patch 不再使用局部载荷生成向量，合并后内容变化会使旧向量失效。

## [0.9.5] - 2026-12-26

### Added
- 官方 MCP SDK Streamable HTTP 入口，默认挂载 `/mcp`，与旧版 `/sse` 共存于同一 HTTP 服务。
  路径可通过 `LOGBOOK_STREAMABLE_HTTP_PATH` 修改，`/health` 同时回显两种传输端点。

### Security
- SSH 口令认证永久关闭并只保留公钥认证。遗留的 `SSH_ENABLE_PASSWORD_AUTH`、
  `SSH_PASSWORD` 配置即使存在也不会生效。

### Fixed
- 生产只读金标复测确认当前精排模型仍为负收益，精排保持默认关闭；需要时继续通过
  `rerank=true` 或 `--rerank` 显式启用。
- 单条事实写入改为事务内 advisory lock 串行化，`doc_no` 身份判断不再错误包含 `parent_id`，
  修复并发 upsert 唯一键竞争和同单号跨父单更新失败。
- Payload Schema 校验改为失败关闭，批量数据库写入统一校验，Schema 缓存增加 5 秒 TTL
  以感知其他 MCP 进程的 Schema 更新。
- 批次不存在时的工具提示改为当前可执行的 `record_upsert(sys_batch)` 流程，移除对已删除
  `batch_upsert` 工具的引用。

## [0.9.4] - 2026-12-04

### Added
- 检索第五通道 `title` (法规简称归一): `db.law_name_variants()` 把用户口的简称
  (`税收征管法` / `征管法` / `个税法` / `企税法`) 还原成全称 (`税收征收管理法` …),
  再按 `doc_no` 前缀 (`idx_records_doc_pattern` 的 `text_pattern_ops`) 精确召回法律本体,
  以权重 2.5 进入 RRF (`LOGBOOK_HYBRID_TITLE_WEIGHT` 可调)。
- 单通道模式名 `law_title`; 命中标题通道的结果与 fulltext/exact/trgm 同列,
  不受 `min_score` 余弦阈值约束。

### Changed
- 金标 26 题 `recall@5` **0.8846 → 0.9231**, `MRR@5` **0.6564 → 0.6949**, 其余 24 题排名无一回归。

### 实测 (生产 23,513 行)

| 场景 | 0.9.3 | 0.9.4 |
|---|---|---|
| 金标 #13 `税收征管法对滞纳金怎么规定` | 第 9 名 | 第 1 名 (`中华人民共和国税收征收管理法`, 标题通道命中 17 片) |
| 26 题 recall@5 / MRR@5 | 0.8846 / 0.6564 | 0.9231 / 0.6949 |
| 简称查询服务端检索耗时 | — | 热态 60ms (前缀匹配走 btree; 早期 `%名称%` 写法实测 520ms, 已弃用) |

### 已否决的方案 (留档, 避免重复踩坑)

- **字符 n-gram 覆盖度通道**: 对整句问句抽 3-gram/4-gram, 在候选池上算覆盖度并入 RRF。
  实测 `recall@5` 掉到 0.7308 —— 无法区分"法律本体"与"正文引用该法的公告"
  (两者都含 `滞纳金` + `税收征管法`), 且 RRF 对新增通道极敏感 (权重 0.2 即翻转整个池)。
  改为 rank_score 加成后仍为 0.7692。结论: 中文整句需要的不是字面重叠, 而是简称归一 + 语义。

### 未修复 (已定位, 待独立议题)

- 金标 #2 `小微企业月销售额多少以下可以免征增值税` (第 23 名): 该问句在语料里对应多部同主题文件
  (2019 年 13 号 10 万 / 2021 年 11 号 15 万 / 指引), 字面与语义都指向"最新一版", 与金标期望的
  2019 年 13 号存在时效冲突, 需先确认金标口径再谈排序。
- 金标 #10 `开小卖部一个月卖八万块还要不要交增值税` (未进候选池): 需要口语→规范改写
  (小卖部→个体工商户/小规模纳税人) 与阈值推理 (8 万 < 10 万), 属语义改写议题。

## [0.9.3] - 2026-12-04

### Added
- 迁移 24 `idx_records_text_trgm`: `pg_trgm` 表达式 GIN 索引, 覆盖 `payload->>'text'` 与 `payload->>'body'` (生产 19MB 正文, 索引 95MB), 为中文多关键词提供字面召回。
- 检索第三通道 `trgm`: `record_search` 在 hybrid/fulltext 模式下, 对 >=3 字符的空格分隔关键词走 `ILIKE` AND + 三元组索引, 与 vector/fulltext/exact 一同进入 RRF 融合; 严格 AND 过紧时自动退到最具体的两个关键词重试一次。
- `doctor` 新增"中文关键词索引"断言: `shared.idx_records_text_trgm` 必须存在且被 `ILIKE` 计划命中。
- `check_search_plan.py` 升为六项断言: 新增中文多关键词必须命中 trgm 索引 (生产只读与 2 万行播种两种模式都实测通过)。

### Changed
- postgres 容器内存限额 128M → **256M** (compose SSOT + 生产 `compose.yaml`), 为 trigram + HNSW 留缓存余量; 实测稳态占用 84MiB/256MiB。
- `db.trgm_tokens()`: 只保留长度 >= 3 且不含 `% _ \` 的关键词 —— pg_trgm 对 <3 字符的 LIKE 模式抽不出三元组, 2 字词送进去会退化成全表扫描。

### Fixed
- `doctor` 检查 trgm 索引时使用 schema 限定名 `shared.idx_records_text_trgm`, 避免 `search_path="$user", public` 下的假红灯。

### 实测 (生产 23,510 行)

| 场景 | 0.9.2 | 0.9.3 |
|---|---|---|
| `小微企业 增值税 免税` 类 3 词 ILIKE 全表扫描 | 5.8s | 走索引, `EXPLAIN` 执行 234ms (冷) / 服务端检索 160ms (热) |
| 多关键词召回通道 | 仅 vector | vector + trgm (`mode=hybrid_rrf`) |
| `契税 计税依据 成交价格` Top3 | 未验证 | 公告2021年25号 / 公告2021年23号 / 契税法 |
| 26 题金标 | recall@5 0.8846 / MRR 0.6564 | 不变 (金标为自然语言整句, 不触发 trgm 通道) |

## [0.9.2] - 2026-12-04

### Added
- `scripts/backfill_embeddings.py`: 补齐缺失语义向量, 只处理非 cancelled 且 `embedding IS NULL`, UPDATE 带 NULL 守卫, 可重复执行 (F-DATA-NOVEC)。
- `doctor` 新增"法规向量完整性"断言: 在库法规缺向量直接红灯 (F-DATA-NOVEC)。
- 金标扩至 26 条: 新增 6 条"最新/现行/现在/目前"时效意图用例, 用于评估近因加权而非单例调参 (F-GOLD-RECENCY)。

### Changed
- 时效意图加权: 查询含时效词且数据集为法规类时, 按法规年份近 3 年线性加成 (`LOGBOOK_RECENCY_BOOST`, 默认 0.03)。生产只读实测 recall@5 0.80→0.8846, MRR@5 0.5767→0.6564, 原 20 题排名零回归。
- `db.upsert_record` 新增/全量覆盖/patch 三条写入路径统一执行 `validate_payload_schema` (F-SCHEMA-GAP)。

## [0.5.0] - 2026-10-14 (未部署)

### Added
- 多用户分组权限层 (MU-1): `principals`/`groups`/`principal_groups`/`project_groups` 四表 + PG 原生 role/GRANT/RLS 硬隔离; 语义方案 A —— 组内互见互写、跨组不可见、未挂组项目 legacy 全通、admin 全见; 双平面连接池 (数据面 SET ROLE 降权 / 系统面 DDL 授权); 群组管理工具组 `group_record/grant/revoke/member_add/member_remove/query` + `principal_query` (admin 门禁); `project_init` 建库自动挂调用者群组; 存量回填脚本 `scripts/backfill_permissions.py` (opt-in)。
- 站内邮箱完成面 (MU-2): `message_reply/message_thread/message_sent/message_search/message_archive` 五工具; 信箱点对点 RLS (仅收发双方可见); 收件人未注册投递告警; 收件箱容量防灌爆 (`logbook.mailbox_cap`, 缺省 500); `logbook_brief` 本人未读角标。

### Changed
- `allow_cross_project` 降级为只能收紧不能放宽授权 (跨组边界改由 PG 角色硬性执行)。
- 迁移链新增 `09_multi_user_acl.sql` / `10_mailbox_completion.sql` (09/10)。

### Security
- 跨组项目数据 (任务/手记/调研/租约/项目元数据) 对未授权身份在 PG 层硬不可见, 不再依赖应用层逐路径检查。

> 依据设计正典 `docs/PLAN_OPT_2026-10-08.md`（六病一根图）三波实施预填；
> 各条目随对应波次验证门（pytest + 真机 MCP 回归 + QNAP 重建部署）通过后正式落版。

### Added
- `logbook_brief` 端点：单次调用返回全项目 open tasks/findings/waitings + running 批次 + 最近 N 条 devlog 标题的 brief digest，单包目标 ≤2K token（对照现状拼全貌 4-5 次查询 ≈5-6K token）。（P1-1，波2）
- `findings_bulk_upsert` / `waitings_bulk_upsert`：仿 `tasks_bulk_upsert` 的单事务批量落库原语。（P1-3，波2）
- 查询工具 `fields` 参数：字段投影，缺省返回精简列集，按需取全列。（P1-5，波2）
- 结构化错误面：全部工具异常统一收敛为 `{isError, error_type, detail}`（含 PG 约束名/诊断），含 `TASK_NOT_FOUND` 预检错误；根治 SDK "Error executing tool X" 裸包装。（P0-2，波1）
- devlog 写入 `source_rev` 溯源字段：快照漂移可机械检测。（P2 波3）
- embedding 降级路径服务端 WARN 日志（`vector_source` 标记已有，日志补齐）。（P0-5，波3）

### Fixed
- devlog 写路径统一 + 去重收口：`(project_id, task_id, COALESCE(title,''))` 唯一约束 + ON CONFLICT DO UPDATE，消灭 `import_brix.py` 直连 INSERT 旁路；存量 F14 ×4 副本数据清洗。（P0-1，波1）
- 状态机盖戳：findings `resolved_at` / waitings closed 时间戳 `COALESCE(旧值, now)`；tasks `closed_at` 不再被 EXCLUDED 反复刷新；补 planned→closed 直跳的 started_at 打点。（P0-3，波1）
- `devlog_search` 结果按 `(task_id, title)` 分组 top-1 去重兜底。（P0-4，波1）
- 裸错误收敛：`negotiation.py` 裸 ValueError / PermissionError 一并纳入结构化错误面。（P0-2，波1）
- 查询 LIMIT 参数化钳制（≤200）：`waiting_query` / `task_query` / `finding_query` 去除 f-string 拼接。（P1-4，波2）

### Security
- `deploy/qnap/compose.yaml` 明文星火 Key / DB 密码迁 `.env`，仓库仅保留 example 模板。（P2-1，波3）
- 删除 `ssh_server.py` 硬编码第二密码 "rekall"。（P2-2，波3）
- `export_markdown` 改为返回内容字符串，移除服务端写任意路径文件能力。（P2-4，波3）

### Changed
- 写响应瘦身：`*_record` / `*_upsert` 缺省仅回 `{ok, id, status}`，`full=true` 才回显全对象。（P1-2，波2）
- `export_markdown` 返回值语义变更：由"服务端落盘+返回路径"改为"返回内容字符串"（调用方自行落盘）。（P2-4，波3）
- pyproject 显式声明 asyncssh / click 依赖（现靠 Dockerfile 散装安装）。（P2-3，波3）

## [0.1.0] - 2026-10-07

### Added
- 双平面架构：PostgreSQL 18 GA + pgvector 底座，共享控制面 (`shared`) 与多租户数据面 (`proj_{name}`) 物理隔离。
- 三大正典实体：任务台账 (tasks) / 排查手记 (devlogs，根因四要素 + 512 维向量) / 工程铁律 (rules)。
- MCP 2.x 全维支持：13+ 工具、只读 Resources URI、规程 Prompts 模板。
- 三级交互协商自愈引擎：模糊拼写纠错 (Did-You-Mean)、物理工作区感知、跨工作区越权熔断。
- 安全防线：状态机不变量硬断言、公网 IP/Token 自动脱敏 (Sanitizer)、SNTP 高精度授时、向量降级网关。
- 批量原语 `tasks_bulk_upsert`：单事务批量落库；字段优化：parent_id / assignee / category。
- QNAP 生产部署：双容器内存硬限制 (app:96M/pg:48M)，实测常驻 ~63MB；Brix 历史资产无损迁移。
- 研发 CLI：doctor / status / show / import / export / mcp。
