# Logbook 向量网关诊断与会话状态 (2026-12-29)

## 一、结论

讯飞免费嵌入服务仍在提供 Qwen3-Embedding-8B 兼容向量。接口鉴权、网络和
768 维输出均正常，当前问题是免费实例推理排队导致单次响应约 24 至 30 秒。
生产原先 12 秒读超时会在结果返回前中断请求。

生产已经将 `EMBEDDING_TIMEOUT` 调整为 40 秒，新增
`EMBEDDING_CONNECT_TIMEOUT=5` 与 `EMBEDDING_BATCH_CONCURRENCY=8`，并
部署包含分阶段超时与读超时重试的 `logbook:0.9.5-vgw-2186b12` 镜像。
单条嵌入和端到端检索均已恢复，8 条并发探针全部成功，但免费实例已接近
当前并发和能力边界。

## 二、当前生产状态

| 项目 | 状态 |
|---|---|
| 应用镜像 | `logbook:0.9.5-vgw-2186b12`（ID `1b2631f402cf`，源码 `2186b12`） |
| PostgreSQL | `pgvector/pgvector:pg18` |
| `/health` | 200，版本 `0.9.5` |
| 容器重启 | app `restarts=0`，postgres `restarts=0` |
| `EMBEDDING_TIMEOUT` | `40` |
| `EMBEDDING_CONNECT_TIMEOUT` | `5` |
| `EMBEDDING_BATCH_CONCURRENCY` | `8` |
| `EMBEDDING_BATCH_MAX_SECONDS` | `300`，本次未调整 |
| 记录数 | 31,564 |
| 项目数与数据集数 | 40 / 27 |
| 数据库迁移 | 25 |

最近一次镜像部署的 Compose 备份：

`/share/CACHEDEV1_DATA/Container/logbook/compose.yaml.bak_vgw_20261229_101848`

上一轮环境变量调整的 Compose 备份：

`/share/CACHEDEV1_DATA/Container/logbook/compose.yaml.bak_embedding_20261229_100726`

镜像切换按共享网络命名空间要求执行了双容器 `down/up`。没有数据库迁移
或业务数据写入。两轮调整的完整记录见下文第五节。

## 三、模型与网络证据

用户确认模型本体为 `Qwen/Qwen3-Embedding-8B`，讯飞模型 ID 为
`xop3qwen8bembedding`。公开模型规格为 8B、32K 上下文、原生 4096 维，
支持 32 至 4096 维 MRL。生产固定使用 768 维，响应已做 L2 归一化。

直接接口验证：

| 项目 | 结果 |
|---|---|
| 无鉴权 HTTPS 建连 | TCP 约 38 至 39 ms，TLS 约 68 至 78 ms |
| 无鉴权响应 | HTTP 401，证明网络与 TLS 正常 |
| 生产凭据、30 秒读超时 | HTTP 200，768 维，26.285 秒 |
| 短文本直接请求 | HTTP 200，11 token，28.974 秒 |
| 中等文本直接请求 | HTTP 200，177 token，29.548 秒 |
| 长文本直接请求 | HTTP 200，2041 token，24.194 秒 |
| 维度与范数 | 三次均为 768 维，L2 范数 `1.0` |

响应时间与输入长度没有明显关系，瓶颈位于免费模型服务的排队或推理容量。
容器内没有 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 或 `NO_PROXY`。

## 四、并发与生产调整验证

直接接口的 3 路并发验证：

| 指标 | 结果 |
|---|---|
| 3 条串行总耗时 | 约 82.7 秒 |
| 3 路并发墙钟时间 | 28.770 秒 |
| 单条耗时 | 28.768、28.460、24.003 秒 |
| 成功数 | 3/3 |
| 429 或 5xx | 0 |

生产调整为 40 秒、8 并发后的验证：

- 单条生产嵌入请求首次尝试成功，HTTP 200，768 维，24.151 秒。
- 8 条批量请求最终 8/8 成功，无 429，最大尝试次数为 2。
- 8 条批量墙钟时间约 70.494 秒，其中 3 条在第一次 40 秒尝试后重试成功。
- `record_search` 端到端返回 `search_mode=hybrid_rrf`，
  `channels=["title", "vector"]`，`embedding_source=spark_maas`。
- 启动后日志没有 ERROR、TRACEBACK 或 OOM。

8 并发已出现重试，继续提高并发可能进一步放大免费实例排队。生产仍使用
300 秒批次总预算，大批次应继续观察是否触碰预算。

## 五、代码与配置变更

本轮代码与配置变更，已随提交 `2186b12` 进入生产镜像：

- `src/logbook/vector.py`：
  - `DEFAULT_TIMEOUT=40.0`。
  - 新增 `EMBEDDING_CONNECT_TIMEOUT=5`，使用分阶段 `httpx.Timeout`。
  - 读超时恢复为可重试，受 `EMBEDDING_RETRY_ATTEMPTS` 和退避冷却控制。
  - 429、可恢复 5xx、连接错误和超时沿用统一结果契约。
- `deploy/qnap/compose.yaml.example`：
  - `EMBEDDING_TIMEOUT=40`。
  - `EMBEDDING_CONNECT_TIMEOUT=5`。
  - `EMBEDDING_BATCH_CONCURRENCY=8`。
- `docs/DEPLOY_P1_RUNBOOK.md` 同步参数与重试说明。
- `tests/test_embedding_retry.py` 验证首次读超时后第二次成功。

Python 层未设置环境变量时的批量并发安全缺省仍为 4，生产通过 Compose 显式
设置为 8。

### 生产镜像部署（2026-12-29）

目标是把包含分阶段超时的提交 `2186b12` 部署到生产。QNAP 无法访问外网，
因此在部署目录下建立临时构建上下文
`/share/CACHEDEV1_DATA/Container/logbook/build_vgw_2186b12`，以现有
`logbook:0.9.5-bulkfix-53a8b47` 为基础镜像，仅覆盖当前 `src/`，不安装新
依赖，不访问外网。

| 项目 | 结果 |
|---|---|
| 新镜像 | `logbook:0.9.5-vgw-2186b12` |
| 镜像 ID | `1b2631f402cf7573cdb815dd057d7a0e2afb95c3da4cc3cdbc1a680e6a166673` |
| 基础镜像 | `logbook:0.9.5-bulkfix-53a8b47`（ID `83500c3fddc9`） |
| 镜像内 `vector.py` SHA256 | `4a62364cbebfc2ffb9ef571e5bd78ff64b6a1965c08b08380ba6a818c67c14e5`，与本地一致 |
| 构建期断言 | `DEFAULT_TIMEOUT=40.0`、`DEFAULT_CONNECT_TIMEOUT=5.0` |
| Compose 备份 | `compose.yaml.bak_vgw_20261229_101848` |
| 旧镜像 | `logbook:0.9.5-bulkfix-53a8b47` 保留 |

Compose 切换镜像标签并显式设置 `EMBEDDING_CONNECT_TIMEOUT=5`，
`docker compose config --quiet` 返回 0，随后执行双容器 `down/up`。

部署后验收：

- app 与 postgres 均 `running`、`restarts=0`。
- `/health` 返回 HTTP 200，版本 `0.9.5`。
- 运行时环境为 `EMBEDDING_TIMEOUT=40`、`EMBEDDING_CONNECT_TIMEOUT=5`、
  `EMBEDDING_BATCH_CONCURRENCY=8`；`_http_timeout(40)` 实测
  connect/read/write/pool 为 5/40/15/5。
- 真实嵌入探针返回 `source=spark_maas`、768 维、`attempts=1`、
  `latency_ms=24683.9`、HTTP 200。
- MCP `/rpc` 调用 `record_stats` 返回 `success=true`。
- 数据基线保持 records 31,564、projects 40、datasets 27、迁移 25、
  `novel_corpus` 7,785；启动迁移 `adopted=[] applied=[]`。
- 启动与验收期间日志 ERROR、TRACEBACK、OOM 计数为 0。

验证结果：非集成测试 **173 passed，41 deselected**。

## 六、精排和候选模型结论

当前生产精排配置保留讯飞 `/v2/rerank` 和模型 `xop3qwen8breranker`，但
`record_search.rerank` 默认关闭。相同短请求连续三次均在约 273 至 435 ms
返回相同顺序和分数。

历史上 26 题金标结果为：

| 模式 | recall@5 | MRR@5 |
|---|---:|---:|
| 不启用精排 | 0.9231 | 0.6949 |
| 启用精排早期实测 | 0.8462 | 0.6231 |
| 启用精排诊断复跑 | 0.8846 | 0.6244 |

当前精排存在父单聚合后再精排、文本截断和分值基准不一致问题，继续默认关闭。

DeepSeek V4.1 Flash 1214 的官方调用名为 `deepseek-flash`，提供 Chat
Completions 和 JSON 输出，未提供可直接替换当前客户端的原生 rerank 接口。
如采用，需要生成式精排适配、片段级重排、严格输出校验和固定候选集评测。

百炼可选文本向量模型：

| 模型 | 768 维 | 其他规格 | 北京免费额度 |
|---|---|---|---|
| `qwen3.7-text-embedding` | 支持 | 256 至 2560 维，128K 级上下文，单批 20 条 | 100 万 token，90 天 |
| `qwen3.7-text-embedding-flash` | 支持 | 256 至 1024 维，128K 级上下文，单批 20 条 | 100 万 token，90 天 |
| `text-embedding-v4` | 支持 | 明确属于 Qwen3-Embedding 系列，单条 8192 token | 无 |

切换向量模型属于向量空间迁移，必须显式传 `dimensions=768` 并全量重嵌入，
不能把新模型向量直接混入现有 HNSW 索引。Coding Plan 不包含 embedding，
且禁止自动化 API 调用。Token Plan/Coding Plan 专属 API Key 不消耗模型免费
额度；embedding 应使用百炼通用 API Key，超免费额度后按量计费。

## 七、回滚

应用配置回滚：

1. 恢复 `compose.yaml.bak_vgw_20261229_101848`，或只把镜像标签改回
   `logbook:0.9.5-bulkfix-53a8b47` 并删去 `EMBEDDING_CONNECT_TIMEOUT`。
2. 在 QNAP 部署目录执行双容器 `docker compose down && docker compose up -d`。
3. 验证 `/health`、两个容器 restart count、环境变量和嵌入探针。

旧镜像 `logbook:0.9.5-bulkfix-53a8b47` 仍保留。本次没有数据库迁移或业务
数据变更，无需数据库回滚。若需回到更早的环境变量版本，可使用
`compose.yaml.bak_embedding_20261229_100726`。

## 八、待办

1. 观察 8 并发下 40 秒超时重试率和 429。若重试持续升高，回测并发 6 或 4。
2. 观察大批次是否触碰 `EMBEDDING_BATCH_MAX_SECONDS=300`。
3. 评估百炼通用 API Key 的
   `qwen3.7-text-embedding-flash` 或其他有延迟保障的嵌入服务。
4. 更换嵌入服务时建立独立向量版本，完成全量重嵌入和金标对比后再切换。
5. 精排继续保持默认关闭，任何模型替换必须先修复片段级精排管线并完成对照评测。
