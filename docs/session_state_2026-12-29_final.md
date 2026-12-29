# Logbook 2026-12-29 全量会话状态总归档

> 快照时间：2026-12-29 10:28 CST
> 当前生产镜像：`logbook:0.9.5-vgw-2186b12`
> 生产迁移：25
> 仓库：`bpfio/logbook` 的 `main` 分支

## 一、总览

本轮会话围绕 Logbook 大数据批量导入卡顿、向量网关超时、服务端镜像更新、
精排与嵌入模型选型展开。批量写入链路已完成改造并部署，向量网关的参数和
可重试逻辑已进入生产镜像，MCP 工具签名没有变化。

当前生产服务可用。数据库与接口验收通过，剩余工作是补齐 `novel_corpus`
最后两条记录、为缺失向量记录补向量，以及继续观察外部嵌入服务的延迟、
重试率和免费实例容量。

## 二、提交链

| commit | 内容 |
|---|---|
| `388f2fb` | 批量写入、向量并发、结构化日志、哈希去重、迁移 25、脚本收敛与测试 |
| `53a8b47` | 迁移 25 改为纯增量 DDL，移除全表状态回写 |
| `d5871c8` | 记录批量导入修复与生产部署 |
| `2d4f2f9` | 保存 2026-12-29 批量导入与生产部署会话状态 |
| `2186b12` | 向量网关分阶段超时、读超时可重试、测试与向量网关会话状态归档 |
| `58512b6` | 记录向量网关服务端镜像部署 |
| 本归档提交 | 新增全量会话状态总归档并同步三份状态文档索引 |

以上提交均已同步至 `origin/main`。

## 三、已完成成果

### 1. 批量导入与写入可靠性

最初现象是 `records_bulk_upsert` 间歇性耗时数十秒到数分钟，客户端返回空的
`TimeoutError`，同时只读 `record_stats` 也会变慢。排查确认网络、切章脚本、
数据内容和 Schema 正常，压力集中在服务端数据库访问与向量嵌入调用。

已完成改造：

- 默认单写者队列，避免 8 路写入同时占满 3 个数据库连接。
- 写入队列超时 60 秒、连接池获取超时 30 秒，空超时改为分阶段 `TIMEOUT`。
- 数据库新增、更新和仅补向量操作使用 `executemany()`。
- 写入事务按事实键获取 advisory lock，避免并发唯一键竞争。
- 迁移 25 增加记录哈希、向量文本哈希与向量状态列，改为纯增量 DDL。
- 相同内容跳过写入，正文变化清除旧向量，非文本变更保留向量。
- 向量批量调用支持受限并发、共享 HTTP 客户端、`Retry-After`、指数退避、
  抖动冷却、连续失败熔断和批次时间预算。
- `strict_embedding` 模式在向量不完整时拒绝整批落盘。
- 新增 JSON 结构化日志，记录 `request_id`、阶段耗时、写队列等待、连接池
  等待、向量延迟分位和重试次数，并对凭据、Token 和正文脱敏。
- 离线向量补齐脚本支持原子检查点、断点续跑和剩余量记录。

相关验证覆盖 PostgreSQL 17 与 18.6 的迁移 01 至 25，新增两列与两个索引，
并完成多组写入压测。详细内容见 `docs/session_state_2026-12-29.md`。

### 2. 向量嵌入网关

生产使用讯飞免费服务提供的 Qwen3-Embedding-8B 兼容接口，模型 ID 为
`xop3qwen8bembedding`，输出 768 维。鉴权、TLS 和网络均正常，单次推理延迟
约 24 至 30 秒，延迟与输入长度没有明显关系，瓶颈在免费实例排队或推理容量。

生产已完成调整：

- `EMBEDDING_TIMEOUT=40`。
- `EMBEDDING_CONNECT_TIMEOUT=5`。
- `EMBEDDING_BATCH_CONCURRENCY=8`。
- `EMBEDDING_BATCH_MAX_SECONDS=300` 保持不变。
- `ReadTimeout`、`ConnectTimeout` 和其他传输异常按既有重试策略处理。
- 连接、读取、写入和连接池使用分阶段 `httpx.Timeout`，实测值为
  connect/read/write/pool = `5/40/15/5`。

生产验证结果为单条嵌入 HTTP 200、768 维、首次尝试成功，耗时约 24.7 秒。
8 路批量请求 8/8 成功，无 429，最大尝试次数为 2，其中 3 条在首次 40 秒后
重试成功。相关非集成测试最终为 **173 passed，41 deselected**。

### 3. 服务端镜像更新

QNAP 无外网，采用离线覆盖方式构建镜像。基础镜像为
`logbook:0.9.5-bulkfix-53a8b47`，仅覆盖当前 `src/`，不安装新依赖，不访问
外网。镜像内 `vector.py` 的 SHA256 与本地提交文件一致。

| 项目 | 结果 |
|---|---|
| 新镜像 | `logbook:0.9.5-vgw-2186b12` |
| 镜像 ID | `1b2631f402cf7573cdb815dd057d7a0e2afb95c3da4cc3cdbc1a680e6a166673` |
| 基础镜像 | `logbook:0.9.5-bulkfix-53a8b47` |
| 源码版本 | `2186b12` |
| 当前 Compose 备份 | `compose.yaml.bak_vgw_20261229_101848` |
| 上一轮环境变量备份 | `compose.yaml.bak_embedding_20261229_100726` |

镜像切换后按共享网络命名空间要求执行了双容器 `down/up`。启动迁移
`adopted=[] applied=[]`，没有新增迁移或业务数据写入。

### 4. MCP 工具状态

向量超时和重试改动位于服务端内部，`record_upsert`、`record_search` 和
`records_bulk_upsert` 的参数签名没有变化，MCP 工具注册表也不需要重新生成。
客户端如果使用仓库 SDK，其已有异常列表包含 `TimeoutError`、
`asyncio.TimeoutError` 和 `httpx.RequestError`，读超时本身可以重试。

容器重建会使旧 MCP 会话失效。客户端重新建立连接即可，工具定义和调用参数
不需要调整。

### 5. 精排与嵌入候选评估

生产保留讯飞 `/v2/rerank` 与模型 `xop3qwen8breranker`，`record_search.rerank`
默认保持关闭。历史 26 题金标对比如下。

| 模式 | recall@5 | MRR@5 |
|---|---:|---:|
| 不启用精排 | 0.9231 | 0.6949 |
| 启用精排早期实测 | 0.8462 | 0.6231 |
| 启用精排诊断复跑 | 0.8846 | 0.6244 |

当前精排存在父单聚合后再精排、正文截断和分值基准不一致问题，暂不启用。

DeepSeek V4.1 Flash 1214 的官方调用名为 `deepseek-flash`，提供 Chat
Completions 与 JSON 输出，没有可替换当前客户端的原生 rerank 接口。如采用，
需要生成式精排适配、片段级重排、输出校验和固定候选集评测。

百炼可选文本向量模型如下。

| 模型 | 768 维 | 规格 | 北京免费额度 |
|---|---|---|---|
| `qwen3.7-text-embedding` | 支持 | 256 至 2560 维，128K 级上下文，单批 20 条 | 100 万 token，90 天 |
| `qwen3.7-text-embedding-flash` | 支持 | 256 至 1024 维，128K 级上下文，单批 20 条 | 100 万 token，90 天 |
| `text-embedding-v4` | 支持 | 属 Qwen3-Embedding 系列，单条 8192 token | 无 |

切换嵌入模型时，请求必须显式设置 `dimensions=768`。不同模型的向量不能直接
混入现有 HNSW 索引，需要建立独立向量版本，完成全量重嵌入和金标对比后再切换。
Coding Plan 不包含 embedding，且禁止自动化 API 调用。Token Plan 或 Coding
Plan 专属 Key 不消耗模型免费额度，embedding 应使用百炼通用 API Key。

## 四、当前生产权威快照

以下数据来自 2026-12-29 10:28 CST 的只读复核。

| 项目 | 当前值 |
|---|---|
| 应用容器 | `logbook-app`，running，`restarts=0` |
| 应用镜像 | `logbook:0.9.5-vgw-2186b12`，ID `1b2631f402cf` |
| PostgreSQL 容器 | `logbook-postgres`，running，`restarts=0` |
| PostgreSQL 镜像 | `pgvector/pgvector:pg18` |
| `/health` | HTTP 200，版本 `0.9.5`，`/mcp` 与 `/sse` 可用 |
| 应用内存 | 77.39 / 512 MiB |
| PostgreSQL 内存 | 37.39 / 256 MiB |
| 嵌入超时 | `EMBEDDING_TIMEOUT=40`，`EMBEDDING_CONNECT_TIMEOUT=5` |
| 嵌入并发 | `EMBEDDING_BATCH_CONCURRENCY=8` |
| 记录数 | 31,564 |
| 项目数与数据集数 | 40 / 27 |
| 数据库迁移 | 25 |
| `novel_corpus` | 7,785 / 7,787 |
| 全库缺失向量 | 9,649 条 `embedding IS NULL`，21,915 条已有向量 |
| `novel_corpus` 缺失向量 | 7,785 条全部 `embedding IS NULL`，状态均为 `pending` |
| 最近 30 分钟日志 | ERROR、TRACEBACK、OOM 计数为 0 |

迁移 25 不回填 `embedding_status`。旧记录向量是否可用以
`embedding IS NOT NULL` 为准。当前 `novel_corpus` 的 7,785 条记录全部没有向量。

## 五、待办与下一步

1. 以 `with_embedding=false` 补齐 `novel_corpus` 最后两条记录，使总数达到
   7,787 条，记录对应 `doc_no` 并验证幂等。
2. 为 `novel_corpus` 的 7,785 条记录补齐向量。全库另有 1,864 条其他记录缺失
   向量，合计 9,649 条，需要分数据集确认后再统一补跑。
3. 观察 8 并发下的 40 秒重试率、429 和 `EMBEDDING_BATCH_MAX_SECONDS=300`。
   如果重试或超时升高，回测并发 6 或 4。
4. 评估百炼通用 API Key 的 `qwen3.7-text-embedding-flash` 或其他有延迟保障的
   嵌入服务。切换前建立独立向量版本并完成全量重嵌入与金标对比。
5. 精排继续保持默认关闭。若考虑 DeepSeek Flash，先完成片段级精排适配、
   输出校验和金标评测。
6. 稳定观察期后清理 QNAP 临时构建目录 `build_vgw_2186b12`。旧镜像暂留作回滚。
7. 处理两个非阻塞 doctor 提示，包括未设置 `LOGBOOK_AGENT_ID` 和中文 trigram
   索引未被计划器选中的观察项。
8. 容器重建后旧 MCP 客户端会话失效，客户端重新建连即可。

## 六、回滚与备份

当前镜像回滚步骤：

1. 将 Compose 镜像标签恢复为 `logbook:0.9.5-bulkfix-53a8b47`，或恢复
   `compose.yaml.bak_vgw_20261229_101848`。
2. 在 `/share/CACHEDEV1_DATA/Container/logbook` 执行
   `docker compose down && docker compose up -d`。
3. 核对 `/health`、双容器重启次数、环境变量和嵌入探针。

保留的镜像包括 `logbook:0.9.5`、`logbook:0.9.5-bulkfix-388f2fb` 和
`logbook:0.9.5-bulkfix-53a8b47`。向量镜像切换没有数据库迁移或业务数据变更，
不需要数据库回滚。

批量修复阶段保留了完整数据库备份
`backups/logbook_pre_bulkfix_20261228_195205.dump`，约 112 MB，文件头校验为
`PGDMP`。该备份只用于必要时恢复批量修复前的数据，恢复会丢失备份之后的合法
新增数据。

## 七、操作经验与教训

- 导入卡顿期间持续二分拆批重试会增加服务端队列压力。先检查日志、锁等待和
  连接池状态，再调整批次与并发。
- 后台长任务应使用 `setsid` 脱离会话，避免会话结束后进程被回收。
- `pkill -f` 可能匹配当前 shell 自身命令。停止任务时应使用精确 PID、进程组
  或经过核对的匹配模式。
- 对已暂停进程发送 `SIGTERM` 可能不生效，应先确认进程状态，再决定终止信号。
- 手动测试和后台任务不能共用同一个进度文件，否则旧内存状态可能覆盖新进度。
- QNAP 共享网络命名空间要求联动重建 app 与 postgres，不能只重启 app。
- 生产变更前保留配置备份，切换后立即验证健康、数据基线、容器重启和日志。
- 凭据只能通过本机受保护通道使用，不写入仓库、日志或会话归档。

## 八、文档索引

| 文档 | 内容 |
|---|---|
| `docs/session_state_2026-12-29.md` | 批量写入修复、迁移 25、压测与首次生产部署详情 |
| `docs/session_state_2026-12-29_vector_gateway.md` | 向量网关诊断、并发调整、精排与百炼评估、镜像部署详情 |
| `docs/session_state_2026-12-29_final.md` | 本文件，跨主题总归档与当前权威状态 |
| `docs/DEVLOG.md` | 任务台账、发现台账与批次闭环记录 |
| `docs/DEPLOY_P1_RUNBOOK.md` | 部署与回滚运行手册 |
