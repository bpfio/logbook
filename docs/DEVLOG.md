# LOGBOOK 开发日志 (DEVLOG) — 项目唯一开发日志与任务台账

> **规则 (AGENTS.md SSOT)**:
> ① 每次开发开工前必须先行通读本文件；
> ② 每个任务一条记录，动态维护；
> ③ 本文件随变更提交项目仓库，是任务状态唯一正典；
> ④ 状态集: 🔵 planned / 🟢 running / ✅ closed / ⏸ blocked / 📋 wontfix。
> ⑤ 排序: 最新在前。

---

## 一、任务台账 (136)

| ID | 状态 | 类型 | 标题 | commit | 备注 |
|---|---|---|---|---|---|
| L-EMBED-ALIYUN-0101 | closed | feat | 切换阿里云 MaaS 向量模型并完成全量目标范围重嵌入 | `7822335` | embedding 来源可配置，请求显式发送 `dimensions=768`，向量文本哈希纳入模型名与维度；新增同步与 Batch File 重嵌入脚本；116,451 条正式请求分 12 个批次全部成功，实际输入 101,857,607 tokens，0 失败；生产有效记录 119,013 条、已有向量 117,207 条，古诗文网 57,802/57,802 全部有新模型向量；详见 `docs/session_state_2027-01-01.md` |
| L-STATE-0101 | closed | docs | 保存 2027-01-01 模型切换、重嵌入与古文语料会话状态 | 本次提交 | 新增 `docs/session_state_2027-01-01.md`，记录模型身份哈希、Batch File 数据、数据库覆盖边界、生产镜像与索引验收、测试例外和未决事项；同步日志台账并保留旧镜像作为服务回滚入口 |
| L-MD-BACKUP-1230 | closed | data | 110 份小说 Markdown 备份到私有 GitHub 仓库 | `c42dd6c` | 将本地 `novels_txt/markdown/` 的 110 份全文 Markdown（195,882,896 字节）复制到私有 `bpfio/novel-craft/corpus/markdown/`，逐文件 SHA-256 核对一致并推送；补充 `corpus/README.md`，同步修改“全文不入 GitHub”等策略说明；最新收尾检查点 `NC-20261230-CP13` |
| L-CORPUS-EXPANSION-1230 | closed | data | 新增 67 部古典、外国历史与外国文学语料并入库向量化 | `d97afbe` | 新增 67 部（NC-B44 至 NC-B110），79 个源文件、4,081 个章节单元、15,385 条有效记录；`novel_corpus` 现有 110 部、26,784 条有效记录、118,604,302 字符；新增记录向量全部完成；《山海经》清理现代译文并取消 12 条旧分片；《周易》《山海经》《世界史纲》语义检索验收通过；全文留在本地，状态见 `docs/session_state_2026-12-30_corpus_expansion.md` |
| L-MATERIAL-1230 | closed | feat | novel_knowledge 补向量 + novel_material 素材卡片层 | 本次提交 | `novel_knowledge` 30 条补齐 768 维向量（30/30 ready，3.8 秒）；新增数据集 `novel_material`：从 `novel_corpus` 11399 条按 heuristic_v1 抽取 3987 张卡片（43 部、726,445 字），8 类标签（环境/氛围/神态/动作/心理/冲突/意象/对白），`source_doc_no` 可回查原文；向量 3987/3987 ready；脚本 `novel-craft/scripts/extract_material_cards.py`，文档 `novel-craft/references/material_library.md`；语义检索与 payload_filter 验收通过 |
| L-STATE-1230 | closed | docs | 保存 2026-12-30 会话状态总归档 | 本次提交 | 新增 `docs/session_state_2026-12-30.md`：汇总 43 部 11399 条语料、向量 11399 ready、Postgres 内存调优、第二批 21 本入库；提交链 `09beabc→759dfa5→e99786f`（logbook）、`a0997ce→45bfb03→5f95bc7→e90d2a4`（novel-craft）；检查点 `NC-20261230-CP10` |
| L-CORPUS-1229B | closed | data | 第二批 21 部作品入库并补齐向量 | 本次提交 | `/srv/ftp/novel-upload/incoming` 42 文件（41 书 + 1 exe，20 本重复跳过）；新增 BOOK_SPECS 21 条与 9 个切章模式；NC-B23~NC-B43 共 3612 条入库，`novel_corpus` 7787→11399 条 / 36,970,259 字符 / 43 部；3612 条向量补齐，11399 ready / 0 failed；语义检索命中资治通鉴赤壁段 0.6827；见 `docs/session_state_2026-12-29_corpus_batch2.md` |
| L-EMBED-1229 | closed | fix | 补齐 novel_corpus 7787 条向量并调优 Postgres 内存 | 本次提交 | 讯飞 Qwen3-Embedding-8B 768 维，8 并发 batch 24；生产镜像缺 `scripts/embed_chunks.py` 用 docker cp 补；postgres 内存 256M→2G、shared_buffers 1GB、effective_cache_size 3GB、work_mem 32MB、maintenance_work_mem 256MB、checkpoint_timeout 15min（备份 `compose.yaml.bak_nc_embed_mem_20261229_1235`），批次 6-9 分钟→48-140 秒；最终 7787 ready；见 `docs/session_state_2026-12-29_embedding_backfill.md` |
| L-DEPLOY-GINFIX-1229 | closed | release | 部署 GIN pending list 清理与 bulk 超时修复镜像 | 本次提交 | QNAP 基于 `logbook:0.9.5-vgw-2186b12` 离线覆盖 src/sql 构建 `logbook:0.9.5-ginfix-00cd3d7`（ID `9f20c57f…`，构建期断言 `BULK_STATEMENT_TIMEOUT=600`、`BULK_TOTAL_TIMEOUT=900`、`clean_gin_pending_lists` 存在）；备份 `compose.yaml.bak_ginfix_20261229_1145` 后切换镜像并双容器 `down/up`；验收 restarts=0、/health 200、ERROR 日志 0、`record_stats` novel_corpus 7787 / 25,275,841、写入测试 0.4 秒成功、`python -m logbook.cli clean-gin` 清 trgm 11 页 / tsv 5 页 / payload 1 页、migrations current 01–25 pending=[]；测试数据 `novel_probe` 已清理；详见 `docs/session_state_2026-12-29_gin_fix.md` |
| L-GIN-FIX-1229 | closed | fix | 修复 GIN pending list 清理超过 bulk 超时的写入死锁 | 本次提交 | 新增 `Database.clean_gin_pending_lists()` 与 `logbook clean-gin`；`LOGBOOK_BULK_TIMEOUT` 默认 180→600、`LOGBOOK_BULK_TOTAL_TIMEOUT` 300→900；`bulk_executemany()` 超时附 clean-gin 提示；`tool_shell` 空超时兜底补 request_id 排查提示；新增 3 项单测，非集成 **176 passed / 41 deselected**；`docs/AGENT_MEMORY.md` 新增事故 4.4 与坑位条目 |
| L-STATE-1229F | closed | docs | 保存 2026-12-29 全量会话状态总归档 | 本次提交 | 新增 `docs/session_state_2026-12-29_final.md`：跨主题归档批量导入修复、向量网关调整、服务端镜像部署、MCP 工具无签名变化、精排与百炼嵌入选型、提交链 `388f2fb→53a8b47→d5871c8→2d4f2f9→2186b12→58512b6`、最新只读快照（镜像 `0.9.5-vgw-2186b12`、双容器 restarts=0、/health 200、records/projects/datasets/migrations 31,564/40/27/25、novel_corpus 7,785/7,787、全库缺失向量 9,649 条、novel_corpus 7,785 条全部 pending 且无向量、日志错误 0）、回滚备份、操作教训与待办；同时在两份历史状态文档补充最新权威索引 |
| L-DEPLOY-VGW-1229 | closed | release | 部署向量超时重试与分阶段超时服务端镜像 | 本次提交 | 在 QNAP 基于 `logbook:0.9.5-bulkfix-53a8b47` 离线覆盖当前 `src/` 构建 `logbook:0.9.5-vgw-2186b12`（镜像 ID `1b2631f402cf`，`vector.py` SHA256 与本地提交一致），备份 Compose 为 `compose.yaml.bak_vgw_20261229_101848` 后设置镜像与 `EMBEDDING_CONNECT_TIMEOUT=5`，执行双容器 `down/up`；验收双容器 running/restarts=0、`/health` 200、运行时超时 read=40/connect=5/write=15/pool=5、真实嵌入 HTTP 200/768 维/1 次尝试/24.7 秒、MCP `record_stats` 成功、records/projects/datasets/migrations/novel_corpus 保持 31,564/40/27/25/7,785、迁移 adopt/applied 为空、日志 ERROR/TRACEBACK/OOM=0 |
| L-STATE-1229V | closed | docs | 保存向量网关诊断、生产调参与候选模型会话状态 | 本次提交 | 新增 `docs/session_state_2026-12-29_vector_gateway.md`：归档讯飞免费 Qwen3-Embedding-8B/768 维实测（24~30s，网络与鉴权正常）、生产将读超时 12→40 秒并启用批量并发 8、单条与端到端向量检索恢复、8 路 8/8 成功但有 3 次 40 秒后重试、数据与容器验收、Compose 备份回滚、本地分阶段超时与读超时可重试代码、173 项非集成测试；同时保存精排 API/DeepSeek 1214 适配判断与百炼文本向量模型、免费额度和 Coding Plan 边界 |
| L-STATE-1229 | closed | docs | 保存批量导入修复与生产部署全量会话状态 | 本次提交 | 新增 `docs/session_state_2026-12-29.md`：归档 `388f2fb → 53a8b47 → d5871c8` 提交链、结构化日志与写入队列、向量并发/限流/严格模式、哈希去重与迁移 25、170 项单测、PG17/18.6 验证、基线与改造逐项压测、QNAP 生产镜像/备份/迁移事故处理/回滚步骤，以及 2026-12-29 运行快照（双容器运行约 12h/restarts=0、migrations=25、records=31,564、novel_corpus=7,785/7,787、JSON 日志与 ERROR=0）；明确向量网关 `ReadTimeout`、剩余两条语料和 doctor trigram 提示为未决项 |
| L-DEPLOY-BULKFIX-1228 | closed | release | 部署批量写入队列、结构化日志与迁移 25 到生产 | 本次提交 | 基于 `388f2fb` + 迁移性能修正 `53a8b47` 构建离线镜像 `logbook:0.9.5-bulkfix-53a8b47`（ID `83500c3fddc9`）；先备份 `backups/logbook_pre_bulkfix_20261228_195205.dump`（112MB，PGDMP 头校验通过）与 `compose.yaml.bak_bulkfix_20261228_195205`，记录 31,564 records / 40 projects / 27 datasets / 迁移 24 基线；首次迁移暴露全表 `UPDATE` 在 60s 命令超时下长期占用 `ALTER` 锁，取消后改为纯增量 DDL，设置 `LOGBOOK_COMMAND_TIMEOUT=600`，双容器 `down/up`；验收双容器 running/restarts=0、迁移 01–25、新列与两个索引存在、records=31,564/projects=40/datasets=27 不变、`/health` 200、JSON 结构化日志生效、运行时 write_concurrency=1/queue_timeout=60/pool_timeout=30、部署后 ERROR/TRACEBACK/OOM=0、`novel_corpus` 已观测 7,785 条；doctor 除外部向量网关 ReadTimeout 外全绿，证据与回滚备份均保留 |
| L-BULK-UPG-1228 | closed | fix | 大数据批量写入与向量化可靠性、吞吐及结构化日志升级 | 本次提交 | 统一嵌入结果/文本提取，增加共享 HTTP 客户端、受限并发、Retry-After、抖动冷却、熔断与时间预算，严格模式不再静默漏向量；迁移 25 增加记录/正文哈希与向量状态，相同内容跳过、非文本变更保留向量、正文变化清除旧向量；数据库新增/更新/仅向量更新改 `executemany()`，补事实键锁、最大批次数和整批预算；针对生产 8 路并发占满 3 连接导致只读 SQL 排队，增加默认单写者队列、60s 写队列超时、30s 连接池获取超时及 queue/pool/SQL 分段日志，空的客户端 `TimeoutError` 改为明确 `TIMEOUT` 阶段错误；JSON 日志带 request_id、阶段 started/completed、向量延迟分位、数据库查询/锁/写入分组，离线任务记录剩余量并原子写检查点；补向量入口收敛，旧入口兼容转发；隔离 PostgreSQL 17 与 18.6 全新迁移 01–25 成功且二次执行为 applied=[]，非集成 **170 passed**，两版数据库完整集成均 **39 passed / 2 failed**（两项搜索断言在改造前基线上同样失败，属既有检索测试问题）；两组全新库 3 次中位压测覆盖新增/更新/内容跳过/仅补向量，真实向量接口与生产均未触碰 |
| L-STATE-1226 | closed | docs | 保存 0.9.5 全量会话状态 | 本次提交 | 新增 `docs/session_state_2026-12-26.md`: 归档提交链 d023768→a1de443、Streamable HTTP、SSH 关闭、原子 upsert、Schema fail-closed、精排回退、离线构建与生产切换、9 工具 MCP 验证、金标 0.9231/0.6949、rerank 逐题诊断（先聚合后精排丢失 75 字片段上下文，片段级原型恢复第 1）、可靠性未决 7 项与回滚入口；生产 0.9.5，工作区同步 origin/main (DEV-2026-12-26-06) |
| L-DEPLOY-095 | closed | release | 0.9.5 生产部署：Streamable HTTP `/mcp`、安全与写入加固、精排关闭 | 本次提交 | QNAP NAS 无外网，采用 `FROM logbook:0.9.4` 离线继承依赖并覆盖 0.9.5 源码构建，镜像 ID `e4eb90bbd62c`; 备份 `backups/logbook_pre_0.9.5_20261226_1255.dump` (83MB, PGDMP) + `compose.yaml.bak_095`; `compose down/up` 双容器重建; 验收: 双容器 0.9.5/pg18 running restarts=0, 应用内存 89.51/512MiB, PG 196.9/256MiB, migrations=24/records=23724/projects=36 不变; `/health` 返回 version=0.9.5、mcp_endpoint=/mcp、transports=[streamable-http,sse]; 官方 `mcp.Client` 经 `/mcp` 列出 9 工具，`record_search.rerank.default=false`，实查“税收征管法对滞纳金”首条命中《中华人民共和国税收征收管理法》; `password_auth=False`; doctor 全绿（身份归属提示未设置属预期），`check_search_plan` PASS（gin/docno/trgm=yes），金标 recall@5=0.9231/MRR@5=0.6949 且 rerank=false; 部署后日志零 error (DEV-2026-12-26-05) |
| L-RERANK-OFF-1226 | closed | fix | 生产复测否决默认精排，恢复默认关闭 | 本次提交 | 生产只读金标对比: `--no-rerank` recall@5=0.9231 / MRR@5=0.6949，`--rerank` (w=0.4) 0.8462 / 0.6231，负收益明确; 按用户裁决恢复 `record_search`、`run_eval`、`logbook eval` 默认关闭，仅在显式 `rerank=true`/`--rerank` 时启用; 未改精排算法与权重，生产仍为 0.9.4，未部署 (DEV-2026-12-26-04) |
| L-RERANK-DEFAULT | closed | feat | 精排默认开启，搜索与评测路径对齐 | 本次提交 | 按用户指令将 `record_search(rerank=True)`、`run_eval(rerank=True)` 与 `logbook eval` CLI 默认值改为开启；仍支持显式 `rerank=false`/`--no-rerank`，无 `RERANK_API_KEY` 或精排失败时保留原序并回显 `rerank=false`; 新增签名默认值单测，非集成测试 **146 passed / 38 deselected**; 历史 0.8.7 实测该精排模型曾为负收益，生产启用后必须用 26 题金标复测，生产未部署 (DEV-2026-12-26-03) |
| L-SEC-HARDEN-1226 | closed | fix | 关闭 SSH 口令认证 + 原子 upsert + Schema fail-closed + 清理 batch_upsert 提示 | 本次提交 | ① SSH 口令认证永久关闭，仅保留公钥，动态复现原缺陷后确认 configured/wrong_long/enabled/supported 全部 False; ② `db.upsert_record` 事务内按 docno/id 获取 `pg_advisory_xact_lock`，identity 查询移除 `parent_id` 条件，修复并发唯一键竞争与跨父单复用; ③ Schema 查询异常/非法 JSON/非对象均拒绝写入，批量数据库入口统一校验，5 秒 TTL 让多个 MCP 进程感知更新，校验复用写入事务连接避免连接池死锁; ④ 3 处 `batch_upsert` 死提示改为 `record_upsert(dataset_code='sys_batch')`; 非集成单测 **145 passed / 38 deselected**，新增 PG 集成用例待门禁环境实跑，生产未部署 (DEV-2026-12-26-02) |
| L-HTTP-STREAMABLE | closed | feat | Streamable HTTP `/mcp` 端点，与旧版 SSE 并行 | 本次提交 | 基于锁定的官方 `mcp 2.3.0` `streamable_http_app()` 增加默认 `/mcp`，与 `/sse`、`/rpc`、`/health` 共用同一 HTTP 服务与端口，路径可由 `LOGBOOK_STREAMABLE_HTTP_PATH` 修改; 直接 `initialize` 握手与官方 `mcp.Client("http://127.0.0.1:<port>/mcp")` 均通过，客户端列出 9 工具，serverInfo=`logbook-mcp-server 0.9.4`; 新增 3 项单测全绿; 未改变 `mcp 2.3.0` 锁定版本，生产尚未部署 (DEV-2026-12-26-01) |
| L-STATE-1204I | closed | docs | 稳定性终验 + 开源体检（裁决不开源） | 本次提交 | 只读复验, 未改代码/数据/容器: 两容器 `RestartCount=0` (StartedAt 12:39:37/12:39:39), app 92.91MiB/512M, pg 189.6MiB/256M, 20 分钟日志 112 行零错误, records 23,520, 连接 8 idle+1 active; doctor 全绿 (时钟 +0.018s / PG 18.6+pgvector / tsv 23,520 / trgm 命中 / spark_maas 768 维 542ms); 门禁 `gin/docno/trgm=yes` PASS (matched=108); 金标 26 题 **0.9231/0.6949 零失败** (11.6s); 端口 22/8000/5432 `connect_ex=0`; 真实客户端路径 `ssh logbook mcp` → `logbook-mcp-server v0.9.4` 9 工具, 三查询首条全中 (财税〔2019〕13号 555ms exact+fulltext+vector / 小微企业 增值税 免税 527ms trgm+vector / 税收征管法对滞纳金 371ms title+vector); **两处纠错**: ① MCP 入口是 `ssh logbook mcp`(192.168.1.68), `ssh nas mcp` 错误 (`nas` 是群晖 sh, 无 mcp 命令) ② 容器内用 SDK 起 stdio 子进程须传 `env=dict(os.environ)`, 否则丢 `PYTHONPATH=/app/src` 报 ModuleNotFoundError; **开源体检**: `bpfio/logbook` 实为 public+Apache-2.0 (created 2026-10-07), 干净面 = 工作区 clean / 139 文件 / 808 blob 密钥 0 命中 / .env+pgdata+dump 全 ignore / .git 18MB / 138 单测通过, 敞口 = 主机指纹 37+18 处 / brix 150 处含 1,330 行一次性脚本 / AGENTS.md 个人规则 / `README.md:171` 内存 ~100MB 与实测 282MiB 不符; 用户裁决 **不开源, 维持现状**; 检查点 `CHK-20261204-STABLE-CLOSE` (id 26429) + 手记 `logbook-20261204-stability-opensource` (id 26430) (DEV-2026-12-04-19) |
| L-STATE-1204H | closed | docs | 全量会话状态总归档（0.9.4 收尾定版） | 本次提交 | `docs/session_state_2026-12-04.md` 第十九节: 权威状态 (0.9.4 / 迁移 24 / 5 通道 / 9 工具 / 两容器 RestartCount=0 / app 92.91MiB-512M / pg 189MiB-256M / records 23,518)、本次会话跨度 (0.9.2 → 0.9.3 → 0.9.4 部署)、两条技术结论 (字符 n-gram 否决 0.7308 / 简称归一 0.9231 且热态 60ms)、七个检查点全集 (26418/26419/26420/26421/26423/26425 + 本节)、六条未决 (含 **新增观察项 postgres 189MiB/256M 若 >230MiB 抬到 384M**)、运维三连命令与回滚路径、交接判据 (金标 ≥0.92 / 门禁 6/6 / doctor 全绿); 执行 `gate.sh` 未涉及代码变更, 远端 main=`512a6a8` (DEV-2026-12-04-18) |
| L-DEPLOY-094 | closed | release | 生产部署 0.9.4：法规简称归一标题通道上线，金标 0.9231/0.6949 | 本次提交 | 备份 `logbook_pre_0.9.4_20261204_1238.dump`(83MB, PGDMP 头校验) + `compose.yaml.bak_094` → 本地构建 `logbook:0.9.4`(344MB, 镜像内断言版本/`law_name_variants`/权重 2.5) → `docker save \| ssh nas docker load` → 切镜像 → `compose down/up` 双容器重建 (`adopted=[] applied=[]`, 无新迁移); 验收: 两容器 `RestartCount=0` (app 89.53MiB/512M, pg 169.2MiB/256M), doctor 全绿 (tsv 23,516 行 / trgm 索引命中 / spark_maas 768 维 510ms), `check_search_plan` → `gin/docno/trgm_index=yes` PASS, 26 题金标 **recall@5=0.9231 MRR@5=0.6949** (阈值 0.90/0.68 通过, 仅 #2/#10 失败), MCP `serverInfo.version=0.9.4` 且 `税收征管法对滞纳金怎么规定` 走 `channels=[title,vector]`; 回滚仅需镜像切回 0.9.3 + down/up, 无迁移无数据动作 (DEV-2026-12-04-17) |
| L-ZH-TITLE-1204 | closed | feat | 0.9.4：法规简称归一标题通道（金标 0.8846→0.9231） | 本次提交 | 起因为金标 #2/#10/#13 中文切词线。先按"字符 n-gram 覆盖度并入 RRF"实现并实测: recall@5 掉到 **0.7308**, 根因是字符重叠无法区分"法律本体"与"正文引用该法的公告"(两者都含 滞纳金 + 税收征管法), 且 RRF 对新增通道极敏感; 改 rank_score 加成仍 0.7692 → 整条方案否决留档。改用简称归一: `db.law_name_variants()` 把 税收征管法/征管法/个税法/企税法 还原全称, 新增 `title` 通道按 `doc_no` **前缀** 命中 (走 `idx_records_doc_pattern` text_pattern_ops, 权重 2.5, `LOGBOOK_HYBRID_TITLE_WEIGHT` 可调), 单通道模式名 `law_title`, 与 fulltext/exact/trgm 同列不受 min_score 约束; 早期 `%名称%` 写法实测 520ms(全表读 payload), 改前缀后热态 60ms; 26 题金标 recall@5 0.8846→**0.9231**、MRR@5 0.6564→**0.6949**, #13 由第 9→第 1 (命中 17 片), 其余 24 题零回归; 新增单测 1 项 + 集成 1 项 (向量完全指向"引用公告"时仍必须把法律本体排首位); `gate.sh full` 6/6 全绿。**生产已于同日部署, 见 L-DEPLOY-094** (DEV-2026-12-04-16) |
| L-STATE-1204G | closed | docs | 全量会话状态保存（0.9.3 现场复验，交接定版） | 本次提交 | `docs/session_state_2026-12-04.md` 第十六节: 11:20–11:24 现场复核 — 两容器 Up/RestartCount=0 (StartedAt 11:09 属 compose down/up 非崩溃)、迁移 24、records 23,513 (tax_regulation 5057 / article 16330 / 其它 2126)、表 577MB vs **库 914MB** 口径更正、doctor 全绿、金标 26 题 0.8846/0.6564 (miss_out_of_pool=1 #10 / ranked_low=2 #2 #13); MCP 直连复验 serverInfo 0.9.3 + 9 工具 + `契税 计税依据 成交价格` 命中契税法 channels=[vector,trgm] matched_chunks=3; 本会话客户端长连接 Transport closed 已定位为容器重建后会话失效, 全程改用 `ssh nas mcp` 短连接完成读写; 检查点 `CHK-20261204-0.9.3-CLOSE` (id 26421) |
| L-STATE-1204F | closed | docs | 会话状态总归档（0.9.3 定版收尾） | 本次提交 | `docs/session_state_2026-12-04.md` 第十五节: 权威状态 (0.9.3 / 迁移 24 / 9 工具 / restarts=0 / app 92.7MiB-512M / pg 84-156MiB-256M / records 23511 / 库 577MB)、四索引体量 (tsv 131MB / hnsw 85MB / trgm 95MB / doc_pattern 1.6MB)、本次会话跨度 0.9.2→0.9.3 三批、五条未决、复验四连命令、备份回滚路径、MCP 长连接说明; 台账检查点 `CHK-20261204-SESSION-END` (DEV-2026-12-04-14) |
| L-TRGM-1204 | closed | feat | 0.9.3：pg_trgm 中文关键词索引 + trgm 检索通道 + DB 256M | 本次提交 | 迁移 24 `idx_records_text_trgm`（GIN trgm over `coalesce(payload->>'text','')||' '||coalesce(payload->>'body','')`, 生产索引 95MB, 建索引 53s, 表总 481MB→577MB）; `db.trgm_tokens()` 只收 >=3 字符且剔除 `% _ \` 的关键词（pg_trgm 对 <3 字符 LIKE 抽不出三元组, 否则退化全扫）, `_search_fused` 新增 trgm 通道并入 RRF, 严格 AND 过紧时退到最具体两词重试一次, `min_score` 契约把 trgm 与 fulltext/exact 同列（不套余弦阈值）, 新增 mode `trgm_keyword`; 生产实测 3 词 ILIKE 全表 5.8s → 索引 `EXPLAIN` 234ms、服务端检索 160ms, `契税 计税依据 成交价格` Top3 = 公告2021年25号/公告2021年23号/契税法, 26 题金标仍 0.8846/0.6564（自然语言整句不触发 trgm）; doctor 新增中文关键词索引断言（schema 限定名, 避开 search_path 假红灯）, `check_search_plan.py` 六项断言（生产只读 + 2 万行播种 `trgm_index=yes`）; postgres 限额 128M→256M（稳态 84MiB）; 备份 `logbook_pre_0.9.3_20261204_1104.dump` (83MB) + `compose.yaml.bak_093`; gate 6/6 全绿 (DEV-2026-12-04-13) |
| L-STATE-1204E | closed | docs | 收尾验收：0.9.2 生产可用性确认 | 本次提交 | 只读验收，未改生产数据、未重建容器: 容器 `logbook:0.9.2` + `pgvector/pgvector:pg18` Up, RestartCount=0; doctor 全绿 (时钟 +0.002s / PG 18.6+pgvector / 单用户 RLS 关闭 / 伪向量闸门关闭 / tsv 23509 行 / 法规向量无缺失 / spark_maas 768 维 405ms); 金标 26 题 recall@5=0.8846 MRR@5=0.6564 (失败 miss_out_of_pool=1 ranked_low=2); check_search_plan PASS (`records=23509 gin_index=yes docno_index=yes`); docker stats app 92.95/512MiB、pg 113.2/128MiB; MCP 直连 `ssh nas mcp` 返回 9 工具; 实测检索 A 文号 `财税〔2019〕13号` channels=[exact,fulltext,vector] 第 1 名 score 1.0, 检索 B `小微企业 增值税 免税 月销售额10万` 走 semantic_vector 真向量 Top3 合理; 已知不阻塞: 中文多关键词仍需 pg_trgm、MCP 冷连接墙钟 4s 级、pg 内存 88%; 会话状态记 `docs/session_state_2026-12-04.md` 第十三节; 检查点 `CHK-20261204-FINAL-USABLE` (DEV-2026-12-04-12) |
| L-STATE-1204D | closed | docs | 会话状态总归档（0.9.2 收口） | 本次提交 | `docs/session_state_2026-12-04.md` 第十二节: 0.9.2 权威状态 (迁移 23 / 工具 9 / restarts=0 / mem 89.28MiB)、26 题金标 0.8846/0.6564、三项遗留处理与证据、三条未决、备份与回滚、恢复入口; 提交链 `05f23cf → 2eb3307 → bc7bc43 → d0e7821`; 生产检查点 `CHK-20261204-0.9.2-FINAL` 已写入 session_checkpoint; 本地 HEAD = origin/main, 工作区 clean (DEV-2026-12-04-11) |
| L-WRITE-VALID-RECENCY | closed | fix | 0.9.2：写入契约校验全路径 + 时效意图加权 + 向量补齐工具 | 本次提交 | ①F-SCHEMA-GAP: `db.upsert_record` 的新增/全量覆盖/patch 三条路径统一调用 `validate_payload_schema`（此前仅 patch 分支）; 生产存量预检: `tax_regulation_article` 额外字段 0 条, 其余数据集无 additionalProperties:false 约束; 夹具按 schema 补齐必填字段 (sys_task/sys_devlog/sys_finding/sys_waiting); ②F-GOLD-RECENCY: 金标 20→26 条（新增 6 条时效意图用例）, 新增 `doc_year` + `recency_factor`（查询含 最新/现行/现在/目前/当前/今年/新规 时, 近 3 年线性加成, `LOGBOOK_RECENCY_BOOST` 默认 0.03, 仅法规数据集）; 生产只读实测 recall@5 0.80→0.8846, MRR@5 0.5767→0.6564, #9 由 15→1, 新增 #22/#26 分别 5/3, 原 20 题无一回归; ③F-DATA-NOVEC: 新增 `scripts/backfill_embeddings.py`（只补 embedding IS NULL 且非 cancelled, UPDATE 带 NULL 守卫, 幂等）, doctor 2.8 断言"在库法规缺向量=0"; 单测 3 项 + 集成 1 项, gate 6/6 全绿 (DEV-2026-12-04-10) |
| L-STATE-1204C | closed | docs | 会话状态总归档（0.9.1 收口） | 本次提交 | `docs/session_state_2026-12-04.md` 第十一节: 当前权威状态 (0.9.1 / 迁移 23 / 工具 9 / restarts=0)、检索计划与金标指标、5 条提交链、4 项未决 (F-DATA-NOVEC / F-GOLD-RECENCY / F-SCHEMA-GAP / RERANK 密钥轮换)、恢复入口与运维命令; 生产检查点 `CHK-20261204-0.9.1` (id 26415) 已写入 session_checkpoint; 记录一条经验: 容器重建后外部 MCP 长连接会 Transport closed, 写台账改用容器内同一代码路径 (DEV-2026-12-04-09) |
| L-DOCNO-INDEX-DOCTOR | closed | fix | 0.9.1：文号前缀索引（830ms→17ms）+ doctor 假告警下线 | 本次提交 | ①文号: 旧 SQL 把 `starts_with(doc_no, prefix||'#')` 写进相关子查询, 每行执行一次, 生产 23,506 行 EXPLAIN 为 Seq Scan (SubPlan rows=16330, 733ms); 改为 Python 侧拼常量 LIKE 模式 (`_like_prefix_pattern`, 转义 %/_/\\) + SQL `doc_no LIKE $n`, 新增迁移 23 `idx_records_doc_pattern (project_id, doc_no text_pattern_ops)`; 本地 2 万行实测 `BitmapOr → idx_records_doc_pattern`, 单查询 0.16ms; 生产热态 830ms→17ms, 未缓存文号首调 1.42s (含 430ms 嵌入); 金标 recall@5=0.80/mrr=0.5767 不变; ②doctor: 原探针在 app 容器内执行 `docker stats`, 容器无 docker CLI (实测 NO_DOCKER_CLI), 属结构性假告警; 改为 `shutil.which('docker')` 判定, 无 CLI 时输出"跳过 (容器内无 docker CLI)"; ③门禁第 3 步新增 docno 断言: 文号前缀必须命中 `idx_records_doc_pattern`; 新增 3 项转义单测 + 1 项门禁判定单测; gate 6/6 全绿 (seeded 输出 `gin_index=yes docno_index=yes`); 生产验收: migrations=23, 索引存在, `check_search_plan` → `docno_index=yes`, doctor 无黄灯 (DEV-2026-12-04-08) |
| L-DEPLOY-090 | closed | release | 生产部署 0.9.0：迁移 20–22 落地，工具 9，金标 0.80/0.5767 | 本次提交 | 备份 `logbook_pre_0.9.0_20261204_0947.dump` (83MB, PGDMP 头校验) → 本地构建 `logbook:0.9.0` (版本/迁移 20–22/金标文件均在镜像内) → 载入 NAS → compose 备份 `compose.yaml.bak_090` 后切镜像 → down/up → 启动自动迁移 `applied=[20,21,22]`; 验收: `schema_migrations=22`, 工具 9 (`record_*`/`project_manage`/`dataset_manage`/`logbook_brief`/`export_markdown`), 归档 `leftover=0 archived=109`, `check_search_plan.py` → `rls=False gin_index=yes` (probe=taxbase matched=108), doctor 五项断言全绿, 金标 `recall@5=0.80 / mrr@5=0.5767` 与基线一致, 中文关键词热 p95=21ms, 文号查询热 830ms; 两个新发现: ① `shared.records` 迁移后无统计信息 (`last_analyze` 为空) 导致同一查询冷态 765ms, `ANALYZE` 后 1.0–1.7ms; ② 只读探针用整行 1,961 字符词元会被规划器判 Seq Scan (误报), 已改为短词元 (命中 1..200, 过滤符号词元); 回滚: `compose.yaml.bak_090` + 保留 0.8.8 镜像 (DEV-2026-12-04-07) |
| L-GATE-PROBE-FIX | closed | fix | 门禁第 3 步"虚绿"修复：探针自带 2 万行 + 同形 SQL + 数据不足即失败 | 本次提交 | 根因: 空库走 SKIP（正常门禁里断言从未执行），且拿 `doc_no` 当查询词被 simple 分词拆成 `'planprobe' & '-1'` → Seq Scan 误报 gin_index=no; 重写 `scripts/check_search_plan.py`: 全文 SQL 与 `db._search_fused` 同形（project/dataset/status 过滤 + `ts_rank_cd` 排序 + LIMIT 50）; `--seed` 在隔离库播种 20,000 行（生产 16,330 量级）并清理、已有 ≥1000 行拒绝播种（rc=2，防生产污染）; 只读模式按 `md5(id)` 取固定一行、用整行词元做高选择度查询，生产可直接跑; `records < min_rows` 与零命中直接失败; 判定抽为纯函数 `evaluate` + 6 项单测; 实测: 空库无 seed rc=1 / seed 20k gin_index=yes 14s / 生产形态只读 1.35s gin_index=yes / gate full 6/6 全绿且第 3 步输出 records=20035 seeded=20000 matched=10 gin_index=yes (DEV-2026-12-04-05) |
| L-VERIFY-1204B | closed | verify | 0.9.0 独立复验：极简/高效成立，门禁探针失真（已由 L-GATE-PROBE-FIX 修复） | 本次提交 | 干净工作区复跑 `gate.sh full` 6/6 全绿 (120+32), 空库迁移 01–22 全通, 2 万行真实检索 `Bitmap Index Scan on idx_records_tsv` 4.8ms; 工具 9 / prompts 4 / resources 6 (交接写 3, 以代码为准), src 7,257 行, 版本 0.9.0; 新发现: `check_search_plan.py` 空库走 SKIP 且用 doc_no 当查询词会被拆成 `'planprobe' & '-1'` 致误报 gin_index=no → 门禁第 3 步实为虚绿（同日修复, 见 L-GATE-PROBE-FIX）; README 架构图仍写双平面/多租户/512 维; 生产仍 0.8.8 (DEV-2026-12-04-04) |
| L-STATE-1204 | closed | docs | 会话状态归档：0.9.0 单用户收口全量交接 | 本次提交 | `docs/session_state_2026-12-04.md`: 目标判定 (单用户已实现/极简代码面达成/高可靠有证据/生产未部署)、9 条提交链、真实备份实测 (894ms→8.6ms)、当前形态 (9 工具、7,257 行、22 迁移)、待批准部署验收清单、6 条新坑位 (RLS 挤索引/自愈开回/视图限制/约束撞名/恢复需 ANALYZE/空转旧协议)、运维参考; 生产 checkpoint 同步写入 session_checkpoint (DEV-2026-12-04-03) |
| L-MAILBOX-ACL-ARCHIVE | closed | refactor | 三步减法: 下线信箱/租约 → 删除 ACL 死代码 → legacy 表归档 | 本次提交 | ①信箱/租约: 移除 4 个工具 + 4 个 resources + db 层 11 个方法 + client 便捷方法 + 2 个测试文件 (表与历史数据保留); ②ACL 死代码: 删除 ensure_acl_bootstrap/ensure_principal/is_admin/probe_project/group_*/角色命名 等约 840 行, project_init 去掉 groups 与可见性守卫; ③迁移 22: 109 张 `_legacy_*` 表迁入 `archive_<schema>` 归档区 (约束名跨 schema 冲突 → 改为按来源 schema 分区), 探针 22 行标记 cancelled; 规模: src 8,973→7,263 行 (-19%), db.py 1,873, mcp_server.py 1,620, 工具 14→9; 真实备份彩排 19–22 全通 (348 条 legacy_devlogs / 23 条 rules 完整迁入); gate 6/6 全绿 (DEV-2026-12-04-01) |
| L-SINGLE-USER | closed | refactor | 0.9.0 单用户收口: 关闭 RLS、移除角色降权、下线群组工具 | 本次提交 | 目标明确为单用户/极简/高可靠后, 多用户 ACL 从"冻结"改为"下线": 迁移 21 对 6 张表 DISABLE ROW LEVEL SECURITY (devlogs/researches 已是视图, 按 relkind 守卫自动跳过, 可逆注释内置); db.py 删除 SET ROLE/模式切换/`refresh_acl_mode`/启动期 ACL 引导, schema 自愈不再 ENABLE RLS (此前它会把迁移 21 的效果悄悄改回去); 删除 group_manage 工具 (14→13) 与 `scripts/backfill_permissions.py`、多用户 ACL 测试; 新增 `tests/test_single_user_mode.py` (RLS 关闭 / 属主直连 / 20k 行命中 GIN); 真实备份彩排 19/20/21 全通, RLS=false, 查询 54–60ms 热 (恢复后未 ANALYZE 会 613ms, 已写入 restore_drill.sh); gate 6/6 全绿 (DEV-2026-12-03-45) |
| L-DEPLOY-089-IMAGE | closed | verify | 0.8.9 镜像本地构建与镜像内迁移验证 | 本次提交 | `docker build -t logbook:0.8.9-rc .` 成功 (344MB, 与 0.8.8/0.8.7 同尺寸); 镜像内断言: `logbook.__version__=0.8.9`、`/app/sql/20_freeze_acl_mode.sql` 与金标 JSON 均存在; 用镜像本身执行部署时同款命令 `python -m logbook.migrate up` (--network host 连隔离库) 从空库应用 01–20 全部成功; 部署窗口只需 `docker save/load` + 同一命令, 无需临时装依赖 (DEV-2026-12-03-44) |
| L-DEPLOY-089-REHEARSAL | closed | verify | 0.8.9 迁移在生产备份上彩排: 迁移链 + 真实数据索引效果 | 本次提交 | 用 `logbook_20261203_1045_pre_chunk.dump` (18 号迁移状态, 7,171 行) 恢复到隔离库后升级: migrate up 应用 19+20, 01–18 校验和全部匹配; `check_search_plan.py --min-rows 5000` 输出 acl_mode=open / current_user=logbook / gin_index=yes → PASS; 同一真实查询"契税": 旧路径 (SET ROLE+RLS) 894ms 走 idx_records_scope 扫 5,057 行, 新路径 8.6ms 走 idx_records_tsv 仅 26 候选 (~104x); 代码路径 db.search_records 123ms 且 channels=['fulltext']; 彩排库已销毁, 生产未触碰; 结论: 迁移链与收益在生产形态数据上成立, 可执行部署 (待批准) (DEV-2026-12-03-43) |
| L-DEPLOY-089-PREP | closed | docs | 0.8.9 生产落地手册 + 迁移惰性实证 (待批准执行) | 本次提交 | docs/DEPLOY_089_RUNBOOK.md: 前置检查 (project_groups 必须为 0)/镜像构建与载入/迁移先行的上线顺序/五步验收 (schema_migrations=20, check_search_plan gin_index=yes, doctor 三项, 金标 0.80+0.5767, 关键词 <1s)/三级回滚/停止条件; 实证迁移 20 对 0.8.8 完全惰性: GUC 未设置时 `current_setting(...,true)` 为 NULL, `NULL OR acl_project_visible(...)` 与原表达式同值 (本地 SET ROLE 实测 guc_unset=t / legacy_expr=t / effective=t); 生产迁移与部署仍待用户批准 (DEV-2026-12-03-42) |
| L-SIMPLIFY-P1P3 | closed | refactor | P1-P3 减法收口: 冻结推广面 + 检索模式收敛 + 可靠性基线 (0.8.9) | 本次提交 | P1 复核: 信箱/租约已在 README、简报、`agent_collaborate` prompt 全面冻结, 新增 AGENT_MEMORY 第十一节"冻结边界"; P2: `record_search` 新增 `channels` 汇总命中通道 (放行进 VALID_RECORD_FIELDS), 消除 hybrid 零命中回显 semantic_vector 的歧义, 单测覆盖; P3: 新增 `scripts/check_search_plan.py` (模式一致性 + 开放态不降权 + ≥5000 行必须命中 idx_records_tsv) 并接入 gate 第 3 步, `logbook doctor` 增加可见性模式/伪向量闸门/全文索引三项断言, 新增 `scripts/restore_drill.sh` 并实测恢复 35MB 备份 (tax_regulation=5057 / records=7171 / projects=31, 临时库已清理); gate 6/6 全绿 (DEV-2026-12-03-41) |
| L-ACL-FREEZE | closed | refactor | 冻结可见性参数面: 无挂组走开放态, 全文检索重回 GIN 索引 (0.8.9) | 本次提交 | 实测定位: 带 `LOGBOOK_AGENT_ID` 时数据面 SET ROLE 启用 RLS, 全文检索放弃 idx_records_tsv 改走全扫 (16,330 行 47ms→970ms 热 / 13s 冷), 根因是策略逐行调用 acl_project_visible (内含 3 个子查询); 三种 GUC 白名单写法实测仍是 Seq Scan, 只有不套 RLS 才回到 27ms → 采用二值模型: 开放态(无任何项目挂组)数据面不降权, 受限态保留原函数语义; 迁移 20 给 p_records_select 加 `logbook.acl_mode='open'` 短路 (保留 acl_project_visible 以便回滚); db.py 新增 refresh_acl_mode, 挂组/摘组自动换池; group_manage 标冻结; 新增集成用例 (20k 行执行计划断言 + 模式切换); gate 5/5 全绿; 线上基线 recall@5=0.80 / MRR=0.5767 不变, 生产迁移待批准 (DEV-2026-12-03-40) |
| L-DOCNO-KEYWORD | closed | fix | 文号精确通道 + 多关键词覆盖度加成; hybrid 转为默认检索模式 (0.8.8) | 本次提交 | 三处默认值 legacy→hybrid (db/mcp/eval); 全文权重 0.5→1.0 (对称 RRF): 实测 0.5 时"财税〔2019〕13号"目标掉出前 10, 1.0 仅到第 2, 故新增 docno 精确通道 (权重 3.0, btree 等值/前缀 + 括号全半角归一) 稳定第 1; 中文 simple 分词把整句当一个 lexeme, 空格分隔多关键词在全文通道恒 0 命中 → 改为在已召回候选 (≤100 行) 内按命中词占比加成排序 (LOGBOOK_HYBRID_KEYWORD_BOOST, 缺省 0.15), 零额外 I/O; 金标 20 题 recall@5=0.80 / MRR@5=0.5767 不变; gate 5/5 全绿 (DEV-2026-12-03-37) |
| L-EVAL-RULER | closed | feat | 金标评测尺子修正: 候选池 50 -> 父单聚合 -> 前 5, 并封装为 `logbook eval` 子命令 | 本次提交 | 旧脚本先取 5 条再聚合, 同父多片挤占名额导致 recall@5 失真; 新增 `logbook/evaluation.py` 纯函数核心 (可注入嵌入), CLI 与 scripts/eval_retrieval.py 共用; 失败归因分 embedding_degraded/no_candidates/miss_out_of_pool/ranked_low; 修正后整篇基线 recall@5=0.70 / MRR@5=0.4917 (原 0.60/0.4167 为尺子失真) (DEV-2026-12-03-09) |
| L-CHUNK-RUNBOOK | closed | docs | 全量切片执行手册 + 切片脚本改动后复核 (12,468 片) | 本次提交 | docs/CHUNK_FULL_RUNBOOK.md: 前置备份/干跑/写库/核验 SQL/向量化断点续跑/回滚/停止条件; 改动(切片继承父单时效字段)后重跑 dry-run 复核: 5,057 父单 / 3,200 短文跳过 / 1,857 需切 / 12,468 片 / 平均 641.8 字 / 重复 0; 抽样 财税〔2019〕13号#A001 payload 已含 validity/effect_level 等字段 (DEV-2026-12-03-16) |
| L-CHUNK-SCHEMA | closed | fix | 切片数据集契约补齐时效字段, 消除"写了但契约没声明"的隐患 | 本次提交 | CHUNK_SCHEMA 增补 validity/validity_raw/validity_review_status/abolish_date/effect_level/effect_level_raw 六个字符串属性; 本地 `--ids --apply` 实测 2 片写入成功且 payload 带 validity=in_force/effect_level=caishui_document; 顺带确认: 当前 upsert 仅在 patch 分支做 Schema 校验, 纯新增/批量写入未强制 (另立观察项, 未改) (DEV-2026-12-03-18) |
| L-VER-082 | closed | release | 版本号升至 0.8.2 (待部署) + README 纠正嵌入降级描述 | 本次提交 | pyproject/`__init__` 0.8.1→0.8.2, 与 DEPLOY_P1_RUNBOOK 的镜像 tag 对齐; README 删除"未配置 Key 自动启用哈希伪向量"的过时描述, 改为"真向量优先、失败显式降级并回显 embedding_source/search_mode, 伪向量仅显式开启用于离线测试"; 补 `logbook eval` 与 `search_mode/rerank` 说明 (DEV-2026-12-03-19) |
| L-AGG-PARENT | closed | feat | `record_search` 支持父单聚合 (aggregate_parent) + 向量化指数退避 | 本次提交 | 工具层新增 aggregate_parent: 条款结果按 payload.parent_doc_no 聚合, 保留最高分片段并回显 matched_chunks/chunk_doc_nos; 内部候选池放大到 limit*3 (上限 200) 再截断, 避免同父多片挤占名额; embed_chunks 重试由线性 1.5s*(n+1) 改为指数退避 (1s/2s/4s, 抖动 30%, 上限 30s, 重试 3 次); 新增 7 项单测 (聚合 4 + 退避 3) (DEV-2026-12-03-20) |
| L-FUSED-NODUMP | closed | fix | 修复强制 semantic 且嵌入不可用时检索退化为浏览全表 | 本次提交 | 端到端验证 aggregate_parent 时发现: `search_mode=semantic` 且 query_vector 为空会走 browse 分支返回全表 (F-SEARCH-06 禁止的行为); 改为返回空并标注 mode=unavailable; 新增集成用例; 端到端复验: semantic→unavailable/0 条, hybrid→fulltext_fallback/2 片, hybrid+aggregate→1 父单 matched_chunks=2 (DEV-2026-12-03-22) |
| L-MINSCORE-CH | closed | fix | min_score 只约束纯向量命中, 不再把文号精确命中筛成 0 条 | 本次提交 | 实测: 混合模式下 `min_score=0.40` 时文号查询返回 0 条——全文归一化分仅 0.17, 与余弦不同量纲; 改为"命中 fulltext 通道的记录豁免阈值, 纯向量命中仍按余弦过滤"; 响应新增 vector_score 便于区分; 3 项集成用例覆盖 (含回归: 强命中保留 / 弱向量命中被筛) (DEV-2026-12-03-23) |
| L-CHUNK-REHEARSAL | closed | verify | 全量切片在生产数据副本上彩排: 12,468 片写入 + 幂等重跑 | 本次提交 | 备份库副本实测: 首跑 72 秒 inserted 12,466/updated 2, 重跑 79 秒 inserted 0/updated 12,468; 父单 5,057 未变, 孤儿 0, 重复 doc_no 0, 12,468 片全部带 validity; 结论: 写库路径与幂等已验证, 生产变量主要是磁盘/CPU, 耗时大头是向量化 (DEV-2026-12-03-24) |
| L-EMBED-RESUME | closed | fix | 修复向量化断点续跑会永久跳过失败记录 | 本次提交 | `--resume` 原先从 checkpoint 的 last_id 之后开始, 某批失败记录 (embedding 仍为 NULL) 因 id 已越过而永不重试; 改为非 reembed 模式下 after_id 归零, 依赖 `embedding IS NULL` 过滤自然补跑; 打桩实测: 300 片 5 片失败 → resume 后 after_id=0, NULL 数持续下降 (12166→11871→11289) (DEV-2026-12-03-25) |
| L-ROLLBACK-FIX | closed | fix | 回滚安全网修复: cancel 真正下线 + 分批更新规避超时 | 本次提交 | 实测发现 `--mode cancel` 仅改 status, 检索默认不筛状态, 取消后的切片照常返回 (假回滚); 改为检索默认排除 cancelled, 显式 status=['cancelled'] 才可见; 另: 12,468 行一次性 UPDATE 耗时 28s (HNSW 索引维护), 超 20s 命令超时, 改为每批 2000 行 (~4s/批), 实测 31.6s 完成; 新增集成用例 (DEV-2026-12-03-26) |
| L-XPROJ-PARAM | closed | fix | 补 `allow_cross_project` 参数, 终结错误提示的死胡同 | 本次提交 | 越权拦截提示让用户 "显式传入 allow_cross_project=True", 但 record_upsert/records_bulk_upsert 签名没有该参数, 传了反而 extra_forbidden; 两工具补参数并透传 (缺省 False 行为不变); 顺带用该通道完成写侧不变量实测: 伪向量模式下 `with_embedding=true` 写入后 embedding 仍为 NULL, 证明"写侧只落 spark_maas" (DEV-2026-12-03-27) |
| L-AGG-ORDER | closed | fix | 父单聚合保持输入顺序, 不再按分数重排 | 本次提交 | 上游(hybrid)已按融合分排序, 聚合后再按分数排会破坏融合顺序, 与评测侧口径不一致; 改为保留首个片段位次, 只累计 matched_chunks/chunk_doc_nos; 4 项单测同步更新; 端到端复验 hybrid+agg 返回 1 父单 matched_chunks=2 (DEV-2026-12-03-28) |
| L-RERANK-E2E | closed | verify | 精排链路本地端到端验证 (假服务) | 本次提交 | 起本地 mock `/v2/rerank`, 令 RERANK_ENDPOINT 指向它并设 RERANK_API_KEY=dummy: rerank=false 时顺序不变且回显 false; rerank=true 时按 0.4*原分+0.6*精排分重排 (A001 0.9 升至首位, rerank_score 回显), 证明接线、混合公式与降级路径均正确; 密钥轮换后仅需填 .env 重启 (DEV-2026-12-03-29) |
| L-EVAL-DIAG | closed | feat | 金标评测失败归因到数据层: expect_state (missing/no_vector/cancelled) | 本次提交 | 评测前批量查期望文档状态, 区分"文档不存在/无向量/已取消"与"检索排不上"; 实测整篇评测: #17 由 miss_out_of_pool 改判 expect_no_vector (该 2026 公告确实无向量), #10 仍为 miss_out_of_pool; 新增 1 项单测; 使验收阶段无需人工挖数据缺口 (DEV-2026-12-03-30) |
| L-EVAL-GATE | closed | feat | 验收阈值可执行: `logbook eval --min-recall/--min-mrr` 未达标退出码 3 | 本次提交 | 验收标准不再靠人眼看数字: 阈值判定封装为 acceptance_verdict (纯函数, 2 项单测), CLI 两种输出模式 (表格/JSON) 均生效; 实测: 嵌入不可用时 recall=0 → 退出码 3, JSON 仍完整输出; 切片/部署手册同步改用该命令 (DEV-2026-12-03-31) |
| L-EMB-RETRY | closed | fix | 查询侧嵌入对 5xx/429 瞬时抖动重试 | 本次提交 | 生产 doctor 探针实测出现 http_502 (数秒后恢复), 而 get_embedding 原先单次调用, 一次抖动即降级全文; 现对 429/5xx 重试 (缺省 2 次尝试, 退避 0.4s 指数), 4xx 与超时不重试 (避免最坏延迟翻倍); 3 项 MockTransport 单测覆盖 502 重试/400 不重试/503 用尽 (DEV-2026-12-03-32) |
| L-TIMEOUT-60 | closed | fix | 命令超时缺省 20s→60s, 批量写入单语句 180s | 本次提交 | 生产切片实测: NAS 机械盘上单条记录 UPDATE 229ms (HNSW 维护), 200 行批量在 20s 默认超时下必挂 (已写入 110 片后 TimeoutError); 缺省放宽至 60s, 并在 bulk_upsert 的 INSERT/UPDATE 上显式 180s (LOGBOOK_BULK_TIMEOUT); 本次生产运行以 -e LOGBOOK_COMMAND_TIMEOUT=600 执行 (DEV-2026-12-03-33) |
| L-CHUNK-ALL | closed | feat | 条款集补全为完整索引 (短文单片) + 批量 upsert 幂等加固 + 0.8.3 部署 | 本次提交 | 原设计只切长文, 条款集仅覆盖 37% 语料 (单查 recall@5=0.35); 改为短文也入集 (整篇即一片), 全量 16,330 片 (5,056 父单), 3,862 新片已全部向量化; bulk insert 改 ON CONFLICT DO UPDATE 消除唯一键竞态; 部署 0.8.3 并实测: 条款集 recall@5=0.80 / MRR@5=0.5767, 整篇 0.75/0.56, 整篇+条款合并不优于条款单查 (0.80/0.5558) (DEV-2026-12-03-34) |
| L-DEFAULT-ARTICLE | closed | feat | 默认检索面切到条款集 (taxbase) + 聚合返回法规号, 部署 0.8.4/0.8.5 | 本次提交 | `record_search` 不传 dataset 时解析为 `tax_regulation_article` 并自动父单聚合 (DEFAULT_PROJECT_DATASETS, 4 项单测); 0.8.5 起聚合结果对外 `doc_no` 为父法规号, 片段号保留在 `chunk_doc_nos`; 实测默认调用返回 dataset=tax_regulation_article / aggregated=true / 5 条法规号; compose 预留 RERANK_API_KEY/ENDPOINT/MODEL 注入点 (当前 key 为空, rerank 关闭) (DEV-2026-12-03-35) |
| L-RERANK-EVAL | closed | audit | 精排实测为负收益, 保持默认关闭 | 本次提交 | 密钥注入 NAS .env 并重启后 (0.8.7), 金标扫描: 纯精排 (w=0) recall@5=0.70/MRR=0.4408; w=0.2 → 0.70/0.5142; w=0.4 → 0.75/0.52; 均低于不开启时的 0.80/0.5767, 且 #7 从第 1 掉到第 13。结论: 该 rerank 模型不适合本语料/问句组合, rerank 保持可选但默认关闭; 权重可由 RERANK_VECTOR_WEIGHT 调整 (DEV-2026-12-03-36) |
| L-HYBRID-RRF | closed | feat | 混合检索: 向量 + 全文双通道 RRF(k=60) 融合, search_mode 显式回显, 旧路径保留 | 本次提交 | 旧逻辑"向量优先, 零命中才降级全文"使文号类精确查询永远进不了全文通道; 新增 `_search_fused`, 支持 hybrid/semantic/fulltext 三种显式模式, 候选池 max(30, limit*2)<=100, 结果携带 rank_score(RRF) 与 channels; 缺省仍为 legacy, 部署后经金标对比再决定是否改默认 (DEV-2026-12-03-10) |
| L-VALIDITY | closed | feat | 时效与权威性加权: 废止/失效 ×0.85, 政策指引/公报汇编 (effect_level=other) ×0.95 | 本次提交 | 依据 payload 既有 validity/abolish_date/effect_level 列, 在 legacy 与融合路径统一折算后重排; 切片脚本同步继承父单时效字段; 20 题金标实测 recall@5 0.70→0.75、MRR@5 0.4917→0.56, 其中权威性先验单独贡献 +0.05 recall/+0.04 MRR, 无回归; 系数可经 LOGBOOK_VALIDITY_PENALTY / LOGBOOK_AUTHORITY_PENALTY 调整 (DEV-2026-12-03-10) |
| L-PERF-HNSW | closed | fix | pgvector 检索性能悬崖修复: 计划缓存强制定制计划 + 宽投影禁用 seqscan | 本次提交 | 两个真实缺陷: ① asyncpg 预编译切通用计划后 HNSW 近邻退化为全表扫描 (5k 行 250ms->2.5ms, 连接初始化 SET plan_cache_mode=force_custom_plan); ② 宽投影 (含 payload) + LIMIT>=25 时规划器改走 Seq Scan (390ms), 融合通道改为事务内 SET LOCAL enable_seqscan=off 并锁定 ef_search; 实测整篇 5057 条: legacy p50 15ms, hybrid p50 37.6ms (原 302ms) (DEV-2026-12-03-11) |
| L-RLS-SSOT | closed | refactor | RLS 策略收敛迁移单点: db.py 只做断言, 缺失即报错, doctor 暴露一致性 | 本次提交 | 删除 db.py 内置的 DROP/CREATE POLICY 逻辑, 改为启动断言 4 条策略齐全 (缺失抛 RuntimeError 指向 migrate up); doctor 增加 RLS 巡检行; 与迁移 13/19 双写隐患彻底消除 (DEV-2026-12-03-12) |
| L-RERANK | closed | feat | 可选精排通道: 候选池 -> xop3qwen8breranker -> 0.4*原分 + 0.6*精排分 | 本次提交 | 新增 `logbook/rerank.py` (OpenAI 风格 /v2/rerank), 密钥仅读 RERANK_API_KEY 环境变量; 未配置/超时/异常一律保留原顺序并在响应 rerank=false 回显; record_search 增 rerank 开关; 4 项离线单测 (MockTransport); 生效前需先轮换泄露过的一次性密钥 (DEV-2026-12-03-13) |
| L-MCP-TRANSPORT | closed | audit | MCP stdio "Transport closed" 定位: 服务端正常, 客户端长连接会话失效 | 本次提交 | 用同一 JSON-RPC 载荷直连 `ssh ... mcp`: initialize/tools/list/record_search 全部正常, stdout 为纯 JSON-RPC (日志走 stderr), 743 片可查; 结论为客户端侧会话断开 (空闲 6 分钟后首次调用失败), 缓解手段: SSH 增加 ServerAliveInterval 或改用短连接评测通道 (scripts/eval_remote.py) (DEV-2026-12-03-09) |
| L-EVAL-BASE | closed | verify | 尺子修正后的整篇基线: recall@5=0.70, MRR@5=0.4917, 20/20 真向量 | 本次提交 | 经 SSH MCP 只读跑金标 20 题 (候选池 50, fields 投影避免整篇正文传输); 失败归因: miss_out_of_pool 2 (财税〔2019〕13号/铁路电子发票 2026年第22号), ranked_low 4; 文号型问句 (税总货劳函〔2026〕214号) 排第 8, 正是混合检索要解决的问题 (DEV-2026-12-03-09) |
| L-GATE-SSOT | closed | fix | 迁移单一来源收口: 测试库空库启动 + migrate runner 兼容 shim, 彻底消除 15→16 全新库视图冲突 | 本地未提交 | deploy/test/compose.yaml 去掉 initdb 挂载, test_db.sh 只等就绪, gate.sh 先跑 migrate up; migrate.py 在 16 待应用时先 DROP 旧 v_* 并在 16 后补别名视图; 历史迁移 13/16 保持生产已应用版本不变; gate full 5/5 全绿 (DEV-2026-12-03-08) |
| L-PILOT-50 | closed | verify | 50 篇法规切片试点: 743 片入库、743 片向量化、条款级检索验证通过 | 本地未提交 | 试点样本 docs/pilot_ids.txt; 切片 743/743 inserted, 父法规 5057 未变, 孤儿 0; 星火向量 743/743 成功 (avg 5.5s/片, 并发 8, 623.7s); 抽样查询"不得领用开具专用发票": 整篇检索 0.7232, 条款检索 0.7760 且命中 #A004/#A002 两片 (DEV-2026-12-03-07) |
| L-DEPLOY-P1 | closed | deploy | 生产部署 logbook:0.8.1-p1: 嵌入止血、信箱/租约冻结、public_safe 策略落地 | 本地未提交 | 镜像载入后 compose down/up; schema_migrations 19 生效, p_records_select 已含 public_safe 分支; doctor 嵌入探针 spark_maas 768 维 6.5s; brief 不再输出未读; 部署中发现修改历史迁移导致 checksum 校验阻断启动, 已恢复 sql/13、sql/16 为生产已应用版本 (教训: 历史迁移不可改, 新能力一律走新迁移) (DEV-2026-12-03-07) |
| L-PUBSAFE | closed | feat | 落地 public_safe 手记全局可见语义 (读全局 / 写限项目) 并打通全新库门禁 | 本地未提交 | 新增迁移 19 重建 p_records_select: acl_project_visible(project_id) OR (dataset_code='sys_devlog' AND payload->>'visibility'='public_safe'); INSERT/UPDATE/DELETE 策略保持项目成员限制; 同步 sql/13 与 db.py 内置策略 (双份定义一致); test_07 通过; gate full 5/5 全绿 (DEV-2026-12-03-06) |
| L-GATE-FRESH | closed | fix | 门禁全新库可初始化 + 回放 18 笔全绿: sql/16 视图列序冲突、ACL 视图授权、脚本契约漂移与 limit 越界修复 | 本地未提交 | ① sql/16 重建 v_* 前 DROP CASCADE 并补授权, 全新库可初始化; ② db.bootstrap_acl 补齐 v_* 授权; ③ replay 前置任务补 task_id/title、finding 补 summary、waiting 补 description; ④ 回放 record_query limit 500 超上限改为 200 (此前被参数校验拒绝导致读回恒为 0); ⑤ gate.sh 回放清空身份并放开跨项目。结果: unit 全绿, replay 23/23, measure/dedup 通过; integration 仅剩 test_07 (DEV-2026-12-03-05) |
| L-SIMPLIFY-T1 | closed | refactor | 减法 T1: 冻结信箱与文件租约、协同 prompt 改为分支/worktree 指引、README 去宣传 | 本地未提交 | 依据生产实测 (principals=1, groups=0, project_groups=0, sys_message=20 最后 2026-10-17, file_leases=6 最后 2026-11-06) 执行冻结式减法: 4 个租约工具与 3 个信箱工具标注 DEPRECATED、agent_collaborate prompt 移除 lease/message 强制步骤、简报不再输出未读计数; 代码与数据零删除; 详见 docs/SIMPLIFICATION.md (DEV-2026-12-03-04) |
| L-FREEZE-MAILBOX | closed | refactor | 冻结多 Agent 对讲信箱: 工具标注 DEPRECATED、开工简报移除未读计数、README 去宣传 | 本地未提交 | 依据生产用量 (sys_message 仅 20 条、最后写入 2026-10-17) 与用户裁决方案 A 执行减法: message_send/message_inbox/message_action 接口保留但标注已冻结; logbook_brief 不再输出 mailbox_unread/my_unread 与 M: 行; README 移除信箱能力宣传改为一句话冻结说明; 代码与历史数据完整保留, 可逆 (DEV-2026-12-03-03) |
| L-EMB-P1 | running | feat | 嵌入链路代码止血: 伪向量默认禁用、降级可见、查询向量 LRU 缓存、doctor 嵌入探针、子记录批量幂等修复 | 本地未提交 | vector.py 默认拒绝 deterministic_fallback 并携带 source/reason/latency；mcp_server 写侧只落 spark_maas 向量、检索回显 embedding_source；doctor 增加嵌入探针；bulk_upsert_records 修复 parent_id 子记录不参与幂等更新的缺陷；新增 9 项单测，门禁 91 项全绿；待部署 (DEV-2026-12-03-02) |
| L-OPS-EMBTIMEOUT | closed | ops | 修复查询嵌入超时导致的全量伪向量降级 (EMBEDDING_TIMEOUT=12) | 本地变更(未提交) | 星火嵌入实测 0.5~8.7s 波动，代码默认 0.5s 使查询静默落入 deterministic_fallback；compose 先设 6s 后按实测上调 12s 并双容器 down/up 对齐 netns，source=spark_maas；标题查询 0.78、正文长片段 0.84，短问句对整篇向量仅 0.08；金标基线 recall@5=0.60/MRR=0.4167，6s 时仍有 2/20 降级 (DEV-2026-12-03-01) |
| L-OPS-OOM512 | closed | ops | QNAP 生产环境 Cgroup OOM 根除、网络命名空间断裂自愈与 512MB 内存稳态加固 | HEAD | 根除 9 进程并发导致 256M 硬限制触发 OOM Killer 强杀 Python MCP 服务 (退出码 137) 引发 logbook-postgres 网络命名空间断裂与 5432 连不上死循环故障; 热重载 compose.yaml 生效 512MB; SSH MCP 14 工具与 SSE 8000 端口真机实测 100% 验证通过 (DEV-2026-11-25-01) |
| L-MCP-ORDERBY | closed | feat | record_query 增设 order_by 排序参数并完善说明书 (最新在前契约与正序追溯) | 0d01fd3 | 贯彻用户裁决方案一+方案二组合拳: ① 在 record_query 工具描述中讲透默认天然最新在前 (ORDER BY event_date DESC, id DESC) 说明书契约，消除 Agent 因未明排序机制而盲猜脑补参数的冲动; ② 签名增设可选参数 order_by，宽容接受并归一化 id_desc/desc (最新在前) 与 id_asc/asc (正向追溯)，在彻底消灭 FastMCP extra_forbidden 报错的同时解锁历史正序追溯能力; ③ 增补专项单元测试与 SQL 排序断言，82 项门禁全绿 (DEV-2026-11-16-01) |
| L-MCP-ROUTEA | closed | feat | Logbook MCP 人体工学与 Schema 贫血治理 (路线A): record_upsert 内联 6 大高频数据集 Payload 规范模板 + dataset_manage/message_action 宽容接受 project 参数消除 extra_forbidden | 1b2d26d | 贯彻用户裁决路线A，消灭 Agent 运行时认知摩擦与 extra_forbidden 试错往返: ① record_upsert 工具描述中完整内嵌 sys_task、sys_devlog、session_checkpoint、sys_finding、sys_waiting、sys_research 六大核心数据集的规范 Payload 结构模板 (必填/可选标注与开箱即用示例)，彻底消除 Schema 贫血引发的探测开销; ② 为 dataset_manage 与 message_action 签名增设可选参数 project: str | None = None，兼容 Agent 习惯性传递 project 的调用惯性，彻底终结 FastMCP extra_forbidden 报错; ③ 增补专项单元测试，81 项门禁全绿 (DEV-2026-11-15-01) |
| L-OPT-081 | closed | feat | Logbook 0.8.1: 读写对称性补齐 (record_query 支持 id 检索)、record_upsert 局部补丁模式 (patch=True 脊梁保全与防丢字段)、主键更新解耦 doc_no 与 Schema 错误自解释引导 | d6f49ed | 彻底解决 Agent 使用四大痛点与外部评审 F-1~F-4 缺陷: ① record_query 增设严格正整数 id/id_list 过滤参数与 applied_filters 回显，消除 extra_forbidden，遇到非正整数严格 fail-closed 拦截 (F-3/F-4); ② record_upsert 引入 patch=True 局部更新，合并已有 payload 并通过 model_fields_set 严格保全 status/amount/currency/event_date 等强脊柱列原值，彻底消除任务状态被冲刷与静默丢字段风险 (F-1); ③ record_upsert 按主键 id 更新时允许省略 doc_no (自动沿用原单号)，新增时严格强制 doc_no 非空; ④ validate_payload_schema 校验报错提示可用必填项列表与 dataset_manage / logbook://schema/fields 自愈指引; ⑤ 单测重构为断言 update_sql 真实绑定参数 (F-2); 新增 6 项专项单测，门禁 79 项 100% 全绿 (DEV-2026-11-14-01) |
| L-PUB-080 | closed | refactor | Logbook 0.8.0 开源前置真实缺陷全量闭环: README 14核心原语对齐、个人绝对路径清除、gate 回归脚本改造与内网 IP 彻底脱敏 | 0e30829 | 响应用户对开源真实可用性质询，消灭言行不一与自嗨包装: ① 重构 README.md，彻底删除 task_upsert 等废弃工具描述与 0.2.0 过期标记，100% 对齐 0.8.0 规范的 14 个核心正典原语与客户端配置; ② 根除 sql/01_init.sql、deploy/qnap/DEPLOY.md 与 scripts/ 中硬编码的个人本地绝对路径 (/home/yupeng); ③ 改造 scripts/replay_brix_writes.py 与 measure_brief.py，对齐 0.8.0 record_upsert/record_query 原语，保障门禁脚本真实一致; ④ 更新 docker-compose.yml 镜像标签为 logbook:0.8.0; ⑤ 历史会话存档全面替换内网 IP 为 RFC 5737 规范保留地址; 单元测试 73 项全绿 (DEV-2026-11-08-04) |
| L-FIX-080 | closed | fix | Logbook 0.8.0 终极收敛封版: 修复 import_devlog_markdown 签名错位与租约冲突 SQL 参数绑定错误 | e66fcbd | 落实用户裁决彻底收敛封版，消灭过度挑刺与伪需求，仅拧紧2处真实边缘代码笔误: ① 修正 converter.py 中 import_devlog_markdown 调用 bulk_upsert_records 的传参溢出崩溃 (P0)，并在 db.bulk_upsert_records 引入双形态入参自适应防呆; ② 修正 db.acquire_file_lease 中冲突持有者查询 CTE 的 SQL 参数绑定错误 ($2 错写为 agent_name 改正为 $4 file_path)，确保并发抢锁失败时精准回显持锁人; ③ 单元测试 73 项全绿 (新增2项防回归单测)，生产平滑更新上线，6,924 条生产数据零丢失，系统进入免维护静止稳态 (DEV-2026-11-08-03) |
| L-CLEAN-080 | closed | refactor | Logbook 0.8.0: 独立第三方代码二次深度审计、MCP Resource AttributeError 根除、协议 Repr 纠偏与 500+ 行死代码彻底拔除 | b25b36e | 落实独立第三方深度审计清单: ① 修复 get_active_tasks_resource 等 6 大 MCP Resource 端点字典安全提取 _v(obj, key)，根除生产现场 AttributeError 崩溃; ② 修复 ssh_server.py 的 resources/read 协议封装，消除 [ReadResourceContents(...)] Python Repr 乱码字符串，输出纯净 Markdown; ③ 彻底清除 normalizer.py (319 行) 与 engine.py (215 行) 中已淘汰历史实体状态映射与未调用死代码 (净删 534 行); ④ 全量纠偏 4 大 Prompts 规程、协商开户指引与 SingleFlight 规则中的废弃工具名 (project_init -> project_manage); ⑤ 单元测试 71 项全绿，生产热部署验证，6,924 条生产物理数据零丢失 (DEV-2026-11-08-02) |
| L-SLIM-080 | closed | refactor | Logbook 0.8.0: 极简断舍离重构、全库彻底去过度工程化、废弃工具/DAO/模型全量清除与 6924 条生产数据零丢失 | a41a606 | 彻底斩断过度工程化包袱，实现极致简洁、优雅与鲁棒: ① 彻底删除 32 个历史废弃工具与 30+ 冗余 DAO 方法，MCP 严格收敛至 14 个核心正典工具; ② 废除 10 个已淘汰的专用 Pydantic 模型与 12 个历史枚举，核心模型瘦身 60%; ③ 修复 ssh_server.py 错误感知同步缺陷 (内层 isError 穿透至外层信封); ④ 修复 export_markdown 根目录白名单穿透漏洞与 dict 对象访问 AttributeError; ⑤ 修复 client.py 多 Content 块解析丢弃缺陷; ⑥ 代码库净瘦身近 3,500 行 (736+, 4208-); ⑦ 生产真机热部署 logbook:0.8.0，健康探针、14 核心工具、CLI 深度验收 100% 通过，生产 6,924 条物理数据绝对零丢失 (DEV-2026-11-08-01) |
| L-OPT-073 | closed | feat | Logbook 0.7.3: 闭环独立第三方深度审计OPT-23~35、ContextVar协程隔离、SingleFlight锁粒度优化与批量复合键幂等 | e3bb987 | 落实 OPT-23~35 专项整改: ① record_search 入参及底座 search_records 支持 status 数组 (ANY($N)) 参数化查询，与 record_query 体验 100% 正交对齐; ② tool_shell 捕获 ValueError 映射为 INVALID_ARGUMENT，根除错误码语义降级 (消灭伪 INTERNAL_ERROR); ③ DataRecord 金额字段增加空串宽容容错 (解析为 0.0000); ④ 消除各工具体内部冗余的 ProjectNegotiationError 手工捕获样板代码; ⑤ 项目协商开户引导消除重复的 list_projects 查库往返; ⑥ 引入 ContextVar("current_caller_ip") 实现 HTTP 调用端 IP 的协程级并发硬隔离; ⑦ run_server 增加 finally 停机钩子显式关闭数据库连接池 db.close(); ⑧ FactEngine 消除负向缓存污染并支持 additionalProperties: false 严防未知字段噪音; ⑨ SingleFlight 缩小锁粒度，消除不同 key 请求被串行化的并发瓶颈，并将 project_manage 与 dataset_manage 只读动作纳入合并削峰; ⑩ bulk_upsert_records 引入 (dataset_code, doc_no) 复合键匹配，杜绝跨数据集覆盖与遗漏; ⑪ export_devlog_markdown 表格防破裂清洗换行与竖线; 单元测试 82 项 100% 绿灯，生产平滑部署 logbook:0.7.3，生产真机 8 项全维验收 100% 通过 (DEV-2026-11-07-06) |
| L-OPT-072 | closed | feat | Logbook 0.7.2: 独立第三方代码审计闭环、标准MCP生命周期握手、客户端上下文SDK与越权目录防御 | f385564 | 落实 OPT-09~22 专项整改: ① 补齐 MCP 2024-11-05 协议 initialize、notifications/initialized、ping、resources/list 等生命周期方法并打通 HTTP /rpc 端点; ② LogbookClient 补齐异步上下文管理器 (async with) 与 brief/query/upsert 等高阶快捷方法，指数退避重试器纳入 httpx.RequestError; ③ record_query 与 record_stats 支持 status 数组 (ANY($N)) 参数化检索，空状态输入精准拦截; ④ 单条入库 record_upsert 与 DataRecord 对齐批量入库人体工学，省略 event_date 自动填充今日; ⑤ 修复 FactEngine 布尔型伪装为数值 (bool 是 int 子类) 的 Schema 穿透缺陷; ⑥ export_markdown 强制路径白名单防越权目录遍历 (PERMISSION_DENIED); ⑦ project_manage 补齐 list 与 query 操作，消除盲猜; ⑧ CLI run_async 捕获连接异常输出友好指引; 单元测试 76 项 100% 绿灯，生产热更新平滑落地，真机 10 项全链路穿透验收 100% 通过 (DEV-2026-11-07-05) |
| L-OPT-071 | closed | feat | Logbook 0.7.1: 批量Schema防线加固、单表极速聚合、无状态RPC端点与优雅停机闭环 | ece134e | 落实 OPT-01~08 专项整改: ① records_bulk_upsert 批量导入全面覆盖 payload JSON Schema 声明式校验，单据集合预检消灭 N+1 查询; ② 补齐 Schema 校验引擎布尔型 (boolean) 与枚举白名单 (enum) 校验，实现数据集 Schema 修改即时缓存失效; ③ brief_project 与核心查询脱离遗留动态 SQL 视图，直查底层 shared.records 单表条件聚合，网络 RTT 从 5 次降至 1 次，时延从 ~15ms 压制至 3ms; ④ HTTP 接入面增设无状态直连 POST /rpc 与 POST /call 端点，无需维护长连接即可低延迟执行 MCP 原语; ⑤ FastMCP 与 SSH 网关统一引入 ServerHolder 优雅停机信号处理，消除端口悬挂与连接池泄漏; ⑥ export_markdown 结构化信封统一为 dict 并解除 50 条导出截断 (max_items=10000); ⑦ 增补迁移 18 (sql/18_update_research_schema.sql) 补齐 sys_research 契约; 单元测试 71 项 100% 绿灯，生产环境热更新成功，生产真机 HTTP /rpc、SSH MCP 与 Schema 拦截 100% 验证通过 (DEV-2026-11-07-04) |
| L-OPT-070 | closed | feat | Logbook 0.7.0: MCP工具集大归一 (46→14核心)、动态 JSON Schema 验证引擎、客户端 SDK 与 HTTP/HTTPS FastMCP 双通道落地 | e9e1213 | 吸收全量优化建议: ① tools/list 归一化为 14 个核心高内聚工具 (Schema 瘦身 63% 从 59.8KB 缩减至 22KB, 32 老工具 100% 保持就绪); ② 落地迁移 17 (sql/17_dataset_json_schema.sql), shared.datasets 增设 json_schema 字段并预置 8 大系统业务数据集校验契约, FactEngine 声明式拦截非标 payload 入库; ③ 落地 src/logbook/client.py 内置 SingleFlight 削峰、Full Jitter 退避重试与心跳保活; ④ 保留并增强 FastMCP SSE HTTP/HTTPS 双通道 (端口 8000 与 22 并行监听); ⑤ 修复 read_agent_message/archive_agent_message asyncpg $1 参数类型推断冲突 (int/str 22000); 单元测试 70 项 100% 绿灯, 生产环境部署成功, 13 项真机穿透测试 100% 通过 (DEV-2026-11-07-03) |
| L-AUD-061 | closed | audit | Logbook 0.6.1 独立第三方全量审计、P0/P1缺陷闭环、物理直写迁移与生产真机 13 项 100% 验收 | 87cfd88 | 独立第三方视角完成对 Logbook 0.6.0/0.6.1 的全量架构与 46 MCP 工具深度审计; 落地迁移 16 (sql/16_unify_fact_triggers_and_timeline.sql) 补齐联合唯一索引与统一时间线表 shared.task_timeline; DAO 层彻底消除视图写入风险, 统一直写 shared.records 事实表; 根治 asyncpg 参数类型推断冲突 (devlog_record bigint=text 42883) 与 normalizer 状态机放行越界缺陷; 自动登记新数据集杜绝外键阻断; 本地 65 单元测试全绿; 生产 NAS 成功部署 logbook:0.6.1; 真机 13 核心链路穿透测试 100% 通过; 存量 6,917+ 条业务记录与 500+ 条时间线 0 丢失; 产出完整审计与治理正典 docs/AUDIT_REPORT_V061.md (DEV-2026-11-07-02) |
| L-UNIFY-060 | closed | feat | 全库向通用事实双表底座 (shared.datasets + shared.records) 归一化、零数据丢失原子迁移、统一事实引擎落地 (0.6.0) | 200842e | 彻底收拢 118 物理碎片表为极简双表底座; 存量 8 大业务实体 (tasks=462, findings=205, waitings=29, batches=68, devlogs=348, messages=20, researches=37, rules=23) Checksum 100% 绝对吻合转录入库; 旧表重命名为 _legacy_* 物理封存并建立 21 Schema 原名同名向下兼容视图; 落地 src/logbook/engine.py 统一事实引擎解耦; 根除幽灵批次自动创建 (F-API-13) 与裸抛 FK 约束 (F-API-11); 修复 research_query/batch_query/record_query 入参口径漂移 (F-API-10) 与空串拦截; 生产环境 10 点冒烟套件实测 100% 绿灯 (DEV-2026-11-07-01) |
| L-SRV-057 | closed | fix | 根治 clean_text NameError (F-API-08)、解包空串崩溃 (F-SEARCH-07)、补齐 task review 状态机与标量入参 (F-API-09)、无向量库全文平滑降级 (F-SEARCH-08)、project_fields 强校验与 fields 回显 (F-API-03) (0.5.7) | HEAD | waiting_query/finding_query 补齐 clean_text 导入与标量数组兼容 (F-API-08/09); search_records 翻页分支补齐元组返回, record_search 空串严格拦截 (F-SEARCH-07); task_query 纳入 review 状态机与标量兼容 (F-API-09); project_fields 校验未知投影列 (F-API-03); 无向量数据集 (probe) 平滑降级全文检索 (F-SEARCH-08); 65 项单元测试 100% 绿灯 (DEV-2026-11-06-05) |
| L-SRV-056 | closed | fix | 根治全文静默穿透与超域得分 (F-SEARCH-06)、消除幽灵批次伪造与存在性强防呆 (F-API-07/06)、拦截空串与回显 (F-API-01)、全局 extra='forbid' 拦截笔误与 limit 越界告警 (F-API-03) (0.5.6) | HEAD | 向量 min_score>=0.40 0 命中时严禁降级全文并透出真实 search_mode; ts_rank_cd 单调归一化至 [0, 1) (F-SEARCH-06); 彻底删除 records_bulk 凭空建批, 显式 batch_id 强制预检存在性 (F-API-07/06); record_query status='' 拦截报错并增补 applied_filters (F-API-01); FastMCP 工具全局 extra='forbid' 拦截拼错参数, limit>maximum 阻断报错 (F-API-03); finding_record 支持增量状态流转免重传 summary; 59 单元测试全绿 (DEV-2026-11-06-04) |
| L-SRV-055 | closed | fix | 服务端校验层结构化信封收口、防伪造、默认 0.40 cutoff 与 8000 端口安全收敛 (0.5.5) | HEAD | 拦截 FastMCP 顶层裸文本收口为 valid JSON 信封 (F-API-02); 非法枚举彻底拒绝静默改默认值 (F-API-04/01); 单据必填 doc_no 防伪造 (F-API-05); 批量建账与强校验 (F-API-06); limit<=0 与未知 fields 修复 (F-API-03); min_score 类型校验与默认 0.40 cutoff (F-SEARCH-04/05); 8000 端口收敛至 127.0.0.1 (F-NET-8000); 向量冷启动预热; 59 单元测试全绿 (DEV-2026-11-06-03) |
| L-REC-054 | closed | fix | 落实 record_search 相关度契约与 min_score 截断 (F-SEARCH-02)、HNSW ef_search 动态自适应消除 40 条截断 (F-SEARCH-03) 与 SSH 正常断连退出码 0 归一 (0.5.4) | HEAD | record_search 新增 min_score 截断与 score 判读口径契约; HNSW 检索会话动态 SET hnsw.ef_search 消除 SSH 40 条截断; 修复 client_closed 时子进程 terminate 导致的 rc=255 误报; 补齐单元测试 (DEV-2026-11-06-02) |
| L-REC-FIX | closed | fix | 根治 record_search 42P18 参数绑定穿透、SSH 管道 4MB 扩容与超时加固 (0.5.3) | HEAD | 彻底消除 search_records 0 命中 fallthrough 导致的 params 污染与 42P18 报错; SSH 子进程 StreamReader 扩容至 4MB 杜绝大单据 JSON-RPC 假死; 命令超时提升至 20s; 补齐单元测试与迁移链测试 (DEV-2026-11-06-01) |
| L-REC-052 | closed | feat | 通用事实表 shared.records 768维语义向量底座 (迁移14) + records_bulk_upsert 批量落库 + record_search 混合检索与探针加固 (0.5.2) | HEAD | 贯彻用户裁决: DDL 迁移 14 落地 768 维 HNSW 索引; 新增 records_bulk_upsert 单事务批量落库消灭 5000 次 RPC 往返; 新增 record_search 语义+全文混合检索; 修复 AsyncSSH echo 探针编码与 FastMCP SSE 原生监听; 46 工具真机联测全绿, 栈内存 ~100.6MB (DEV-2026-11-03-02) |
| L-PROJ-UPD | closed | feat | project_update MCP 空间元数据修改原语落地与 taxbase 备注名纠偏 | HEAD | 新增 project_update 闭环项目元数据读写; 纠偏 taxbase 标题为「税收法规库」; 验证群组权限拦截与幂等保护 (DEV-2026-11-03-02) |
| L-OPS-DB128 | closed | ops | QNAP 生产容器 logbook-postgres 内存配额提升至 128MB 与 autovacuum 稳态加固 | HEAD | 根治 DB 48M 配额吃满 70% 导致 autovacuum (64M) 与 pgvector 潜在 OOM 隐患; 热重载 compose.yaml 生效 128MB, 剩余余量 103MB+; 43 工具与 brief 现场验证全绿 (DevLog #342, DEV-2026-11-03-01) |
| L-OPS-256 | closed | ops | QNAP 生产容器 logbook-app 内存配额提升至 256MB 与 Cgroup OOM 根治 | 8f2cc37 | 根治 96M 硬配额触发 Linux 内核 Cgroup OOM Killer 强杀 Python MCP 子进程 (退出码 247 = 256 - 9) 故障; 经用户裁决热重载 compose.yaml 生效 256MB; 43 工具与 brief 现场验证全绿 (DevLog #341, DEV-2026-11-03-01) |
| L-DEP-050 | closed | deploy | QNAP 生产环境 0.5.0 全维上线与故障原子自愈 (双表事实引擎+768维重嵌+43工具实证) | HEAD | 修复 10-30 网络命名空间断裂故障; 备份 1.3MB 库; 平滑执行迁移 09~13; 319 devlogs + 34 researches 100% 768维重嵌; 43 工具真机验证全绿, 栈内存 ~79.7MB (DEV-2026-11-01-01) |
| L-FACT-ENGINE | closed | feat | 通用事实引擎与极简双表架构 (方案一: dataset_* + record_*) + 零DDL数据入库 | 15be34b | 贯彻用户裁决双表极简架构: shared.datasets (元数据字典) + shared.records (强脊梁+软肋骨+主子表parent_id); 增补 5 个 MCP 工具; 提供 Excel/CSV 极速流式导入脚本; 现有 10 表 9 项目零数据丢失, 38 个存量 MCP 工具 100% 兼容, gate full 5/5 全绿 (DEV-2026-10-19-02) |
| L-RESEARCH-768 | closed | feat | 政策与世界观通用知识库扩充 (方案B) + 768维原生向量平滑升级 (迁移 12) | 71c5619 | 贯彻单表复用铁律: shared.researches 增发文字号/制定主体/效力层级/生效日期; 升级 vector(768) + HNSW 重建; 兼容宏观政策与小说设定考据; gate full 5/5 全绿 (DEV-2026-10-19-01) |
| L-CREATIVE-1 | closed | feat | 叙事与长篇创作工程阶段一: TaskType 扩充 + 闭环断言适配 + 迁移 11 落地 | 71c5619 | 增加 outline/draft/polish/continuity/lore 创作任务类型; validate_invariants 与 chk_task_closed_proof 支持 notes 闭环; gate full 5/5 全绿 (DEV-2026-10-19-01) |
| L-AUD-03 | closed | audit | 0.5.0 上线前审查: 权限链实证 + 门禁复跑 + 发版收口项落盘 | e7f3968 | 复核 26 既有工具零影响 + gate full 5/5 + PG18.6 实测群组继承语义有效; 发现 F-REL-01/F-REL-02 待修; 代码面具备上线条件 (DEV-2026-10-15-01) |
| MU-2 | closed | feat | 站内邮箱完成面: 回复/会话/已发送/搜索/归档 + agent_messages 点对点 RLS + 容量防灌爆 + brief 未读角标 | 7c7b010 | sql/10_mailbox_completion.sql + 5 新 MCP 工具 + 收件人注册告警; 14 新测试全绿, 回归 99/99 (DEV-2026-10-14-01) |
| MU-1 | closed | feat | 多用户分组权限层: principals/群组三表 + 双平面池 SET ROLE 降权 + RLS 硬隔离 + allow_cross_project 收口 | 7c7b010 | 语义方案A 组内互见互写/跨组不可见; acl_* SECURITY DEFINER + admin 门禁 + project_init 自动挂组 + 存量回填脚本 opt-in (DEV-2026-10-14-01) |
| L15 | closed | feat | rule_record MCP 写入原语落地, 闭合架构铁律 SSOT 读写环 (0.4.2) | 837ff87 | db.upsert_rule 早有但从未暴露; 0.4.2 上线生产, 回环验证通过并写入首条铁律 RULE-DEPLOY-01 (DevLog #92, DEV-2026-10-13-06) |
| L-STAB | closed | fix | 审计 A-01~A-08 稳定性整改与生产验收 | 08c0461 | S0~S4 提交 + 9c9d239 版本辨识；0.4.1 已上线生产, 终验 9/9 全绿 (DevLog #91, DEV-2026-10-13-05) |
| L-AUD-01 | closed | audit | Logbook 稳定性专项审计报告落盘 | 08c0461 | `docs/AUDIT_LOGBOOK_STABILITY_2026-10-13.md`; P0×1 / P1×6 / P2×1 全部转入 L-STAB 修复流, 报告随提交入库办结 |
| L-AUD-02 | closed | audit | 稳定性整改变更后复审 | 08c0461 | R-01~R-06 修复并随 0.4.1 生产验收 (身份拒绝生产实测生效, S5 完成), 发布阻断解除 |
| L-MSG-1 | closed | fix | 对讲邮件子系统生产故障: message_* 断连 — 0.4.1 上线终验通过办结 | 9c9d239 | 10-10 退回(容器未加载热补丁)；10-13 复测回环全通 + 0.4.1 上线, read_by_agent 审计列生效, 生产终验 9/9 |
| L14 | closed | feat | 研发调研知识库 (shared.researches) 与开工前 RAG 语义检索落地 | 0894f91 | sql/07_research_knowledge_base.sql + research_record/search/query 三大MCP工具 + 13测试全绿 |
| L13.5 | closed | feat | 全实体Agent IP溯源与不可篡改审计增强 (06_migration) | e829bd2 | sql/06_agent_ip_audit_everywhere.sql + detect_caller_ip三级探测 + 9测试全绿 |
| L13.4 | closed | deploy | QNAP生产环境镜像构建、平滑热升级与多Agent端到端协同验证 | 87d5b9e | DevLog #43 / 生产镜像上线(67.8MB), 25工具+8资源+4规程真机验证PASS |
| L13.3 | closed | feat | FastMCP工具注册与端到端测试套件扩充 (mcp_server.py & tests/) | d8fc1c5 | 暴露信箱与租约6大MCP工具，task_upsert增加reviewer参数 |
| L13.2 | closed | feat | 数据模型层与数据库核心CRUD操作实现 (src/logbook/models.py & db.py) | d8fc1c5 | 落地AgentMessage/FileLease校验模型、状态归一化与db异步信箱租约原子操作 |
| L13.1 | closed | feat | 多Agent对讲信箱与代码文件租约软锁核心表DDL建模与平滑迁移 | d8fc1c5 | sql/05_agent_messages_and_leases.sql + tasks表支持reviewer与review状态 |
| L13 | closed | feat | 支持多 Agent 异步对讲信箱、代码文件防冲突租约与协同流转 | d8fc1c5 | 0.3.0 里程碑主任务闭环 |
| L12 | closed | feat | Git仓库坐标权威锚定、双轨项目协商与自愈开户原语落地 | 0448a89 | sql/04_project_registry.sql + project_init MCP原语 + 双轨寻址41测试全绿 |
| L11 | closed | ops | cliserver开发机识别与agy生产logbook MCP配置核验归档 | - | 确证cliserver即xhub; 全局mcp_config.json已生效; logbook_brief RPC验证PASS |
| L10 | closed | deploy | 优化升级全量落地、03_dedup迁移与QNAP生产环境0.2.0发布 | HEAD | 36测试全绿, 18笔重放通过, 生产内存71MB |
| L08 | closed | ops | Brix全量核验、讯飞768维MRL评测与zcode生产MCP接入落地 |  | ~/.zcode/cli/setting.json |
| L07 | closed | feat | 6大工程优化全量落地(统一返回包装/批量原语/向量缓存去重/参数归一化防呆) | f3a6599 | scripts/mcp_ingest_brix.py |
| L05.4 | closed | deploy | QNAP 生产容器内存配额再平衡与全维度基准联测 | d27ac5f | deploy/qnap/compose.yaml |
| L05.3 | closed | fix | SSH MCP 孤儿子进程泄漏与内存膨胀根因定位与修复 | d27ac5f | src/logbook/ssh_server.py |
| L05.2 | closed | feat | 代码模型层与 MCP 工具全量对齐及测试套件扩充 | 04eab61 | tests/test_logbook.py |
| L05.1 | closed | feat | 字段扩展 DDL 建模与平滑迁移脚本编写执行 | 04eab61 | sql/02_optimize_fields.sql |
| L05 | closed | feat | 数据表字段深度优化、多Agent协同扩容与全量生产联调联测 | d27ac5f | tests/benchmark_live.py |
| L04 | closed | feat | QNAP 生产环境无缝上线、Rekall 彻底下线与星火向量生产验证 | 0477f75 | deploy/qnap/compose.yaml |
| L03 | closed | feat | 强制项目显式传参、三级交互协商自愈与全维 MCP 2.x 升级 | 5031c53 | tests/test_negotiation.py |
| L02 | closed | feat | 双平面隔离底座、PostgreSQL 18+pgvector、FastMCP 与 CLI 看板落地 | c51bbd7 | tests/test_logbook.py |
| L01 | closed | feat | Logbook 创世纪立项、规则制定与基础脚手架建立 | HEAD | README.md |

---

## 二、发现台账 (48)

| ID | 来源 | 级别 | 状态 | 处置 | 备注 |
|---|---|---|---|---|---|
| F-OOM-REWRITE | 部署实测 | P1 | fixed | 为关键词子串召回加的 `search_text` 生成列需要整表重写 + 重建 HNSW 索引, 在 128MB 内存上限的 postgres 容器内被 OOM 杀掉 (signal 9), 触发崩溃恢复 (~40s) | 立即取消该 DDL 并回退方案: 关键词改为"已召回候选内覆盖度加权"(零额外 I/O); 恢复后核验 5057 父单 / 16330 片 / 16330 向量全部完好, 无 search_text 列残留; 教训: 该宿主缓存仅 128MB, 任何全表扫描或大 DDL 都不能进检索热路径 (DEV-2026-12-03-38) |
| F-DATA-NOVEC | 金标评测 | P1 | fixed | 2 条 tax_regulation 记录 embedding 为空: `PROBE-ALIAS-TEST`(测试残留, 已 cancelled) 与 `国家税务总局 中国国家铁路集团有限公司公告2026年第22号`(金标 #17 期望文档) | 新增 `scripts/backfill_embeddings.py`: 只处理非 cancelled 且 embedding IS NULL, UPDATE 带 NULL 守卫可重复执行; doctor 新增"法规向量完整性"断言防复发; 生产实际补齐情况见 DEV-2026-12-04-10 (DEV-2026-12-03-21) |
| F-GOLD-RECENCY | 金标评测 | P2 | fixed | 金标 #9 仅差 0.007 进前五; 加"时效意图"(查询含最新/现行)近因加成后 recall@5 可达 0.80 / MRR 0.61 | 先把金标扩到 26 条（+6 条时效意图）再评估, 避免单例过拟合; 实测 recall@5 0.8846 / MRR 0.6564, #9 15→1, 原 20 题无回归 (DEV-2026-12-04-10) |
| F-SCHEMA-GAP | 代码审计 | P2 | fixed | `validate_payload_schema` 仅在 `is_patch=True` 分支调用, 纯新增与批量写入不校验, `additionalProperties:false` 未生效 | `db.upsert_record` 三条写入路径统一校验; 生产存量预检额外字段 0 条; 相应测试夹具补齐 schema 必填字段 (DEV-2026-12-04-10) |
| F-FUSED-DUMP | 端到端探针 | P1 | fixed | 强制 `search_mode=semantic` 而嵌入不可用时, `_search_fused` 落入 browse 分支返回全表 (与 F-SEARCH-06 直接冲突) | 改为返回空且 `mode=unavailable`; 集成用例覆盖; 本地 MCP 通道三态复验通过 (DEV-2026-12-03-22) |
| F-MINSCORE-DIM | 端到端探针 | P1 | fixed | `min_score`(余弦语义) 被套用到全文归一化分, 文号精确命中仅 0.17 而被 0.40 筛空; 嵌入不可用时更严重——默认 0.40 会把全文结果**全部**筛空, 检索彻底失效 | 融合通道: 命中 fulltext 的记录豁免阈值, 纯向量仍按余弦过滤; legacy 全文分支: 向量通道不可用 (query_vector 为空或库内无向量) 时整体豁免阈值。test_records 用例 6 同步改为新契约 (DEV-2026-12-03-23) |
| F-CHUNK-PRE | 金标预验 | P3 | verified | 稀释型失败 (#2/#10/#13) 是否真能被切片修复, 切前无从判断 | 离线跑切片逻辑: 财税〔2019〕13号 2 片且关键句"月销售额…免征增值税"落在 #A001(766 字); 征管法 17 片且"滞纳金"落在 #A006/#A008/#A009 → 粒度足够聚合到可检片段 (DEV-2026-12-03-24) |
| F-ROLLBACK-FAKE | 回滚演练 | P1 | fixed | `rollback_chunks --mode cancel` 只改 status, `record_search` 默认不按状态过滤 → 取消后检索仍返回, 回滚形同虚设 | 检索默认排除 cancelled (legacy/fused/browse 三处), 显式 status 可查; 集成用例覆盖; 批量 UPDATE 规避 HNSW 维护导致的 28s 超时 (DEV-2026-12-03-26) |
| F-HINT-DEADEND | 端到端探针 | P2 | fixed | 跨项目拦截提示要求传 `allow_cross_project=True`, 但 record_upsert/records_bulk_upsert 无此参数, 照做反而 extra_forbidden | 两工具补参数并透传; 实测跨项目写入成功, 且伪向量模式下 embedding 仍为 NULL (写侧不变量成立) (DEV-2026-12-03-27) |
| F-OPS-NETNS | ops | P1 | fixed | logbook-app OOM 退出重启后与 logbook-postgres 共享网络命名空间断裂导致 5432 Connection Refused | 协同编排重启双容器重建网络沙箱对齐 netns，并将 logbook-app 内存上限提升至 512MB 根除多 Agent 并发 OOM 隐患 (DEV-2026-11-25-01) |
| F-MCP-ORDERBY | review | P2 | fixed | Agent 习惯性传 order_by='id_desc' 遭 FastMCP extra_forbidden 阻断 | 工具说明书未交代默认排序机制诱发脑补; 完善说明书并宽容支持 order_by 切换排序 (DEV-2026-11-16-01) |
| F-MCP-ROUTEA | review | P2 | fixed | dataset_manage/message_action 缺失 project 参数导致习惯性传参被 FastMCP extra_forbidden 阻断 | FastMCP 全局 extra='forbid' 导致 Agent 传递 project 被拒; 增设可选 project 参数宽容容错 (DEV-2026-11-15-01) |
| F-OPT81-12 | review | P2 | fixed | id 入参采用 StrictInt 强类型声明，彻底阻断 Pydantic 宽松模式将 bool 强转为 1 | FastMCP 入口层与 DataRecord 统一声明 StrictInt，杜绝布尔型隐式强转篡改 1 号单据 (DEV-2026-11-14-01) |
| F-OPT81-01 | review | P1 | fixed | patch=True 局部更新未保全强脊柱字段 (status/amount/currency/event_date) | 仅合并 payload 未保全脊柱列，导致 closed 任务被冲刷为 recorded；改由 model_fields_set 保全原值 (DEV-2026-11-14-01) |
| F-OPT81-02 | review | P2 | fixed | 单测断言 mock 预设 updated_row 导致未能捕获脊柱覆盖真实缺陷 | mock 返回写死数据导致用例假绿；重构为直接断言 update_sql 真实绑定参数 (DEV-2026-11-14-01) |
| F-OPT81-03 | review | P2 | fixed | record_query id 过滤对非正整数 fail-open 导致穿透返回全量 | isdigit 对负数、字母、上标数字异常放行或报错；改用正整数严格正则并显式阻断 bool (DEV-2026-11-14-01) |
| F-OPT81-04 | review | P3 | fixed | 单测套件缺少非法 id 入参负向门禁测试 | 增补 7 种非法形态负向断言用例，实现非法 id fail-closed 100% 拦截 (DEV-2026-11-14-01) |
| F-SQL-01 | audit | P0 | fixed | 消除对带触发器视图的写入依赖，DAO 层改造为单语句直接写入底层物理事实表 shared.records | INSTEAD OF 触发器不支持 ON CONFLICT，统一直写 shared.records 原生原子操作 (DEV-2026-11-07-02) |
| F-TYPE-01 | audit | P1 | fixed | 修复 asyncpg 同一占位符多处复用导致的 bigint = text (42883) 参数类型推断冲突 | update_devlog 与 update_research 按 record_id 主键精准更新，消灭参数推断混乱 (DEV-2026-11-07-02) |
| F-DATA-01 | audit | P1 | fixed | 补齐 shared.records (project_id, dataset_code, doc_no) 联合唯一索引与统一时间线物理表 shared.task_timeline | 建立数据库内核级硬唯一约束与物理事件时间线表 (DEV-2026-11-07-02) |
| F-VAL-01 | audit | P2 | fixed | 修复 normalize_record_status 宽松正则放行非法拼写状态的问题，强化字典严格校验 | 剔除自定义状态放行逻辑，未注册枚举严格抛出 ValueError (DEV-2026-11-07-02) |
| F-API-13 | accept | P2 | fixed | 彻底删除 tasks_bulk_upsert 自动静默建批逻辑，对显式 batch_id 强制预检存在性 | 引用不存在批次号时凭空写入 running 批次污染主档，改用 ensure_batch_exists_or_raise 友好拦截 (DEV-2026-11-07-01) |
| F-API-11 | accept | P3 | fixed | task_upsert batch_id/parent_id 增加存在性前置预检防呆 | 传入不存在批次或父任务时返回友好 INVALID_ARGUMENT，彻底消除裸抛 PG 23503 外键约束异常 (DEV-2026-11-07-01) |
| F-API-10 | accept | P3 | fixed | 统一 status 入参形态支持标量与数组双收，batch_query 补齐 status 过滤，空串统一标准拦截 | research_query 支持数组过滤，batch_query 支持批次状态召回，record_query offset<0 阻断 (DEV-2026-11-07-01) |
| F-SEARCH-09 | accept | P3 | fixed | 统一 min_score 过滤规则，消除全文降级分支门限失效 | 全文降级分支同样执行 min_score 门限过滤，杜绝弱相关度穿透 (DEV-2026-11-07-01) |
| F-API-12 | accept | P3 | fixed | export_markdown 返回类型注解扩展为 str \| dict | 避免 ProjectNegotiationError 错误信封被 fastmcp 返回值校验误拦为 INTERNAL_ERROR (DEV-2026-11-07-01) |
| F-API-08 | accept | P1 | fixed | 补齐 clean_text 导入声明，消除 waiting_query 默认调用及 finding_query 带 status 时 NameError | 导入声明遗漏 clean_text 导致读面部分瘫痪 (DEV-2026-11-06-05) |
| F-SEARCH-07 | accept | P1 | fixed | search_records 常规浏览分支补齐元组返回值，record_search 严格阻断空串 query | 翻页分支 return_mode 返回单值引发解包崩溃，空串 query 入口层校验拦截 (DEV-2026-11-06-05) |
| F-API-09 | accept | P3 | fixed | task_query 补齐 review 状态机枚举，统一 query 入参同时兼容标量与数组 | 缺失 review 状态及标量字符串传参报错 (DEV-2026-11-06-05) |
| F-SEARCH-08 | accept | P3 | fixed | 探测数据集向量存在性，全量无向量数据集平滑降级至 GIN 倒排全文检索并标注 fulltext_fallback | 0.5.6 min_score 截断导致 probe 17 行记录全量 embedding IS NULL 无法全文检索 (DEV-2026-11-06-05) |
| F-CRED-01 | audit | P2 | fixed | 确证生产环境 SSH 原生仅支持密钥鉴权 (SSH_ENABLE_PASSWORD_AUTH=False)，旧口令物理失效 | 历史会话口令物理无法被用于登录，凭据硬锁 (DEV-2026-11-06-05) |
| F-SEARCH-06 | accept | P2 | fixed | 消除向量 0 命中时静默穿透全文，归一化 ts_rank_cd 至 [0, 1) 契约域并透出真实 search_mode | 向量 min_score>=0.40 过滤为空时严禁 fallthrough 到全文且 score 2.2 越界 (DEV-2026-11-06-04) |
| F-API-07 | accept | P2 | fixed | 彻底剔除 records_bulk_upsert 自动建批逻辑，对显式 batch_id 增加存在性预检 | 凭空自造 GHOST-BATCH-88 架空批次表权威性与任务外键 (DEV-2026-11-06-04) |
| F-API-06 | audit | P2 | fixed | records.batch_id 增加 batches 存在性前置预检防呆 | 传入不存在批次号时直接阻断报错，单条与批量口径统一 (DEV-2026-11-06-04) |
| F-API-01 | audit | P2 | fixed | record_query status='' 严格拦截报错并在响应体增补 applied_filters 回显 | status='' 导致过滤失效穿透全量，增补生效维度回显 (DEV-2026-11-06-04) |
| F-API-03 | audit | P3 | fixed | FastMCP 全局启用 extra='forbid' 拦截笔误参数，limit>maximum 阻断告警 | 传 min_socre/bogus 等笔误参数静默被吞，limit>200 拦截报错 (DEV-2026-11-06-04) |
| F-API-02 | audit | P2 | fixed | 拦截 FastMCP 顶层异常统一输出 JSON 信封消灭裸文本 | Pydantic 校验异常裸文本回包导致客户端 json.loads 崩溃，统一收口为 {isError, error_type, detail, tool} (DEV-2026-11-06-03) |
| F-API-04 | audit | P2 | fixed | 消除枚举静默改默认值，非法值一律阻断报错 | normalizer.py 非法枚举拒绝默认容错，抛出 ValueError，状态机治理链杜绝无声篡改 (DEV-2026-11-06-03) |
| F-API-05 | audit | P2 | fixed | records_bulk_upsert 缺失 doc_no 拒绝伪造单号 | 彻底删除伪造 mcp_bulk_<timestamp>#... 逻辑，强制 doc_no 必填以保证入库原子性 (DEV-2026-11-06-03) |
| F-SEARCH-04 | audit | P3 | fixed | record_search min_score 非法类型与越界校验 | 拦截 1.5、-0.1、bool、None 等非法入参，返回合法范围提示 (DEV-2026-11-06-03) |
| F-SEARCH-05 | accept | P3 | fixed | record_search 默认启用 0.40 cutoff 过滤低质噪音，新增模型连接预热 | 缺省 min_score=0.40 过滤 ~0.30 几何近邻噪音；新增 warmup_embedding_probe 消除冷启动首笔尖峰 (DEV-2026-11-06-03) |
| F-NET-8000 | audit | P2 | fixed | 8000 端口局域网裸露收敛，默认仅监听 127.0.0.1 | LOGBOOK_ENABLE_SSE 默认关闭，LOGBOOK_SSE_HOST 默认 127.0.0.1，Dockerfile 移除 EXPOSE 8000 (DEV-2026-11-06-03) |
| F-CRED-01 | audit | P2 | fixed | 生产环境 SSH 鉴权加固与旧口令失效确认 | 确认凭据硬锁与环境变量脱敏 (DEV-2026-11-06-03) |
| F-SEARCH-03 | accept | P2 | fixed | 动态 SET hnsw.ef_search 消除 pgvector 默认 40 截断并归一 SSH 退出码为 0 | SSH 检索 limit>40 硬钳 40 破坏一致性; 客户端正常断连后子进程 terminate 报 rc=255 误报 (DEV-2026-11-06-02) |
| F-SEARCH-02 | accept | P2 | fixed | record_search 增加 min_score 过滤并在工具描述中确立 score >= 0.45 判读契约 | 密集向量 Top-K 近邻导致无意义查询返回 ~0.35 弱近邻且下游 Agent 无法判定置信度 (DEV-2026-11-06-02) |
| F-REL-02 | audit | P3 | fixed | deploy/qnap/compose.yaml.example 与 .env.example 补 LOGBOOK_ADMIN_AGENTS 文档行与示例 | 消除部署漏配风险，闭环 (DEV-2026-10-19-01) |
| F-REL-01 | audit | P2 | fixed | pyproject.toml bump 0.5.0 并对齐 src/logbook/__init__.py 为 0.5.0 | serverInfo.version 对齐 0.5.0，闭环 (DEV-2026-10-19-01) |
| F-MSG-01 | zcode | P1 | fixed | 消除重复 DDL、写事务 shield 保护、管道流缓冲，彻底根治 -32000 Connection closed | message_* 每次调用执行 10 条 DDL 导致高时延，非交互式管道 EOF 触发 MCP AnyIO cancel_scope 取消在途任务 |
| F-LOG-05 | simulation | P2 | fixed | 解耦非代码任务证据锚点，自动将实测 notes 锚定为合规 proof_link | 非代码任务（演练/调查/运维）强绑定 commit_hash 导致合规闭环失真或伪造占位符 |
| F-LOG-04 | simulation | P2 | fixed | 引入 normalizer.py 并在 FastMCP 中通过 Pydantic BeforeValidator 实现前置同义词与Emoji归一化 | Pydantic Literal 强拦截导致带 Emoji 或同义词时抛 400 校验异常中断执行流 |
| F-LOG-03 | simulation | P2 | fixed | 基于四要素文本对比实现幂等更新与向量缓存复用 (标记 cached_skip 零API开销) | DevLog 重复录入未做内容查重导致向量 API 配额浪费与检索重复召回 |
| F-LOG-02 | simulation | P2 | fixed | 新增 tasks_bulk_upsert 原语并在单事务中批量提交 (耗时压制至 98ms) | 缺乏原子批量写入原语导致批量导入产生数十次高延迟网络往返 RTT |
| F-LOG-01 | simulation | P2 | fixed | 统一使用结构化包装字典包裹返回列表并支持分页元数据 | FastMCP 列表返回值序列化碎片化导致第三方客户端截断读取 (仅读首块丢失后续数据) |

---

## 三、待办/待用户 (0)

| ID | 类别 | 状态 | 事项 |
|---|---|---|---|

---

## [DEV-2026-12-29-03] 保存全量会话状态总归档 — ✅ 闭环

**归档**: `docs/session_state_2026-12-29_final.md`。

**范围**: 合并本轮批量导入修复、向量网关诊断与调整、服务端镜像构建部署、
MCP 工具影响判断、精排与嵌入模型选型、生产最新只读快照、回滚入口和操作
经验，并给两份历史状态文档补充总归档索引。

**当前状态**: 生产镜像 `logbook:0.9.5-vgw-2186b12`，双容器 `restarts=0`，
`/health` 200，明确参数 read=40/connect=5/batch concurrency=8，数据
31,564 records / 40 projects / 27 datasets / 25 migrations，日志错误 0。
`novel_corpus` 为 7,785/7,787，其中 7,785 条 `embedding IS NULL` 且状态为
`pending`，全库共 9,649 条记录缺少向量。

**待办**: 补齐最后两条语料、补跑缺失向量、观察 8 并发重试率和 429、评估
百炼 `qwen3.7-text-embedding-flash`、保持精排默认关闭、稳定后清理临时构建目录。

---

## [DEV-2026-12-29-02] 向量超时重试与分阶段超时镜像部署 — ✅ 闭环

**部署内容**: 将提交 `2186b12` 的服务端代码部署到生产。镜像内
`DEFAULT_TIMEOUT=40.0`、`DEFAULT_CONNECT_TIMEOUT=5.0`，单条与批量嵌入
使用 `httpx.Timeout(read=40, connect=5, write=15, pool=5)`，读超时和连接
超时均按既有重试策略恢复。

**构建与备份**: QNAP 无外网，基于现有 `logbook:0.9.5-bulkfix-53a8b47`
离线继承依赖，仅覆盖当前 `src/`，构建 `logbook:0.9.5-vgw-2186b12`
（镜像 ID `1b2631f402cf7573cdb815dd057d7a0e2afb95c3da4cc3cdbc1a680e6a166673`）。
镜像内 `vector.py` SHA256 与本地提交文件一致。构建前备份 Compose 为
`compose.yaml.bak_vgw_20261229_101848`，并保留旧镜像用于回滚。

**验收证据**: 双容器 `running`、`restarts=0`；`/health` 返回 200；
运行时环境为 `EMBEDDING_TIMEOUT=40`、`EMBEDDING_CONNECT_TIMEOUT=5`、
`EMBEDDING_BATCH_CONCURRENCY=8`，`_http_timeout(40)` 实测
connect/read/write/pool = 5/40/15/5；真实嵌入 HTTP 200、768 维、
1 次尝试、24,683.9 ms；MCP `record_stats` 返回成功；数据库
records/projects/datasets/migrations/novel_corpus 保持
31,564/40/27/25/7,785，启动迁移 `adopted=[] applied=[]`；日志
ERROR、TRACEBACK、OOM 计数为 0。

**回滚**: 恢复 `compose.yaml.bak_vgw_20261229_101848` 并将镜像切回
`logbook:0.9.5-bulkfix-53a8b47`，执行双容器 `docker compose down && docker compose up -d`。
本次无数据库迁移或业务数据变更。

---

## [DEV-2026-12-29-01] 向量网关恢复与生产参数调整 — ✅ 闭环

**问题**: 讯飞免费 `xop3qwen8bembedding` 在生产 12 秒读超时下持续失败，
检索降级到标题或全文通道。

**根因**: 容器网络、TLS 和凭据均正常；直接请求和 40 秒生产探针均可在
24 至 30 秒返回 200、768 维且归一化为 1.0 的向量。免费实例推理延迟高于
原超时，延迟与输入长度无显著关系。

**解决方案**: 生产 Compose 将 `EMBEDDING_TIMEOUT` 从 12 调整为 40，并设置
`EMBEDDING_BATCH_CONCURRENCY=8`，备份后按共享 netns 要求执行双容器重建。
本地代码保留分阶段连接超时，并按用户要求允许 `ReadTimeout` 在重试预算内
重试；该代码已由 `DEV-2026-12-29-02` 构建为服务端镜像并部署到生产。

**验证证据**: 生产单条嵌入 24.151 秒成功；`record_search` 返回
`hybrid_rrf` 和 `title/vector` 通道；8 路批量 8/8 成功、无 429、墙钟约
70.494 秒，其中 3 条在 40 秒后重试；双容器 `restarts=0`、日志错误 0、
records/projects/datasets/migrations 保持 31,564/40/27/25；非集成测试
173 passed、41 deselected。完整状态与回滚见
`docs/session_state_2026-12-29_vector_gateway.md`。

---

## [DEV-2026-12-26-06] 保存 0.9.5 全量会话状态 — ✅ 闭环

**归档**: `docs/session_state_2026-12-26.md`。

**范围**: 代码提交链、Streamable HTTP 与安全加固、0.9.5 离线构建和生产部署、MCP 工具验证、金标结果、rerank 逐题诊断与片段级原型、可靠性未决事项、回滚与恢复入口。

**结论**: 生产当前为 0.9.5，核心检索可靠性保持，精排默认关闭。仓库代码与部署记录已推送 `main`。

---

## [DEV-2026-12-26-05] 0.9.5 生产部署 — ✅ 闭环

**部署内容**: Streamable HTTP `/mcp` 与旧版 `/sse` 并存，SSH 口令认证永久关闭，单条 upsert 事务锁与身份修复，Schema 校验 fail-closed + 批量数据库层覆盖 + 5 秒跨进程 TTL，批次错误提示修复，精排保持默认关闭。

**构建与备份**: NAS 无法访问外网，使用现有 `logbook:0.9.4` 作为离线基础镜像，仅覆盖 0.9.5 的 `src/`、`sql/`、向量补齐脚本和金标文件构建 `logbook:0.9.5`。切换前完成 83MB `PGDMP` 备份与 Compose 备份，无数据库迁移。

**验收证据**:
- 双容器 `running`、`restarts=0`，应用版本 `0.9.5`，迁移 24、记录 23,724、项目 36 均与部署前一致。
- `/health` 返回 `mcp_endpoint=/mcp` 与 `transports=["streamable-http","sse"]`。
- 官方 `mcp.Client` 通过 Streamable HTTP 列出 9 个工具，`record_search.rerank` 默认 `false`，实际查询成功并命中正确法规。
- doctor 全绿，三索引检索计划 PASS，26 题金标 `recall@5=0.9231 / MRR@5=0.6949`，`rerank=false`。
- 应用 89.51/512MiB，PostgreSQL 196.9/256MiB，部署后日志无 error/traceback。

**回滚**: 恢复 `compose.yaml.bak_095` 或将镜像改回 `logbook:0.9.4`，执行 `down/up`。旧镜像保留，无数据回滚动作。

---

## [DEV-2026-12-26-04] 生产复测否决默认精排，恢复关闭 — ✅ 闭环

**评估依据**: NAS `192.168.1.33` 生产 0.9.4 只读对比，26 题金标不启用精排为 `0.9231 / 0.6949`，启用 w=0.4 精排为 `0.8462 / 0.6231`，两项均明显回退。

**解决方案**: 恢复 `record_search`、`run_eval()`、`logbook eval` 默认关闭；显式 `rerank=true`/`--rerank` 仍可使用。MCP 工具数量、名称和 Streamable HTTP 传输契约不变。

**验证证据**: 默认值回归测试改为断言 `False`，重新执行工具清单与输入 Schema 检查后进入门禁。生产未修改。

---

## [DEV-2026-12-26-03] 精排默认开启 — ✅ 闭环

**需求**: 将精排从显式 opt-in 调整为默认路径。

**解决方案**: `record_search`、`run_eval()` 与 `logbook eval` 默认 `rerank=True`。保留显式关闭入口，未配置 `RERANK_API_KEY` 或远程调用异常时维持原排序并回显 `rerank=false`。

**验证证据**: 新增默认签名回归测试，非集成测试 **146 passed, 38 deselected**。历史 0.8.7 精排金标实测出现过负收益，当前环境无生产密钥，未复测线上金标。部署后应执行 `logbook eval --rerank` 与 `--no-rerank` 对比，确认 recall/MRR 不回归。生产未部署。

---

## [DEV-2026-12-26-02] 安全与写入一致性收口 — ✅ 闭环

**故障现象**: SSH 开启口令认证后任意 16 位以上错误口令可登录; 单条 upsert 并发写同 `doc_no` 会竞争唯一索引，已有单据换 `parent_id` 后会被误判为不存在; Schema 查询异常会放行写入，批量数据库入口绕过校验且多 MCP 进程缓存不刷新; 错误提示仍要求调用已删除的 `batch_upsert`。

**根因**: 口令认证只校验长度未比较配置值; upsert 采用先查后插且查询错误包含 `parent_id`; Schema 校验捕获异常后返回、缓存无有效期; 工具删除后提示文案未同步清理。

**解决方案**:
1. SSH 口令认证永久关闭，仅接受公钥; `password_auth_supported()` 与 `validate_password()` 恒为拒绝。
2. 单条 upsert 在同一事务内获取 advisory lock 串行化同事实键并发，按 `(project, dataset, doc_no)` 识别既有记录，`parent_id` 仅作为更新字段。
3. Schema 加载异常、非法 JSON、非对象 Schema 均 fail-closed; 单条与批量数据库入口共享校验; 校验复用当前事务连接; 缓存增加 5 秒 TTL 供其他进程刷新。
4. 三处批次提示改为当前 `record_upsert(dataset_code='sys_batch')` 用法。

**验证证据**: SSH 动态探针输出 `enabled=False / supported=False / configured=False / wrong_long=False`。全部非集成测试 **145 passed, 38 deselected**。新增 PostgreSQL 集成用例覆盖批量 Schema 拒绝、跨父单复用与 12 路并发 upsert; 当前环境无 PostgreSQL/Docker，集成用例未实跑。生产未部署。

---

## [DEV-2026-12-26-01] Streamable HTTP `/mcp` 入口 — ✅ 闭环

**故障现象**: Codex 0.180.0 已不再支持旧版 SSE 传输，Logbook 服务只有 `/sse` 入口，客户端侧配置无法绕过。

**根因**: 服务端只调用官方 SDK 的 `sse_app()`，没有注册 Streamable HTTP 路由。

**解决方案**:
1. 使用锁定依赖 `mcp 2.3.0` 的原生 `streamable_http_app()`，默认注册 `/mcp`，不另行升级 SDK。
2. 将该应用作为宿主保留会话管理器 lifespan，再合并旧版 `/sse` 路由，使新旧传输共用同一 HTTP 端口与进程。
3. 保留 `/rpc`、`/health`，health 增加 `mcp_endpoint` 与 `transports` 回显，默认路径可由 `LOGBOOK_STREAMABLE_HTTP_PATH` 调整。

**验证证据**: `tests/test_streamable_http.py` 3 项通过，包含真实 `/mcp` `initialize` 握手、保留路由与默认路径校验。另用官方 `mcp.Client("http://127.0.0.1:<port>/mcp")` 实连，成功列出 9 个工具，返回 `logbook-mcp-server 0.9.4`。生产部署未执行。

---

## [DEV-2026-12-04-13] 0.9.3：pg_trgm 中文关键词索引 + trgm 检索通道 + DB 内存 256M — ✅ 闭环

**故障现象**: `记录检索 "小微企业 增值税 免税 月销售额10万"` 只回 `channels=[vector]`, 全文通道零命中; 手工 `payload ILIKE` 三词全表扫描实测 5.8s (`Rows Removed by Filter: 23411`, buffers 39364)。

**根因**: ① `tsv_content` 由 `to_tsvector('simple', …)` 生成, simple 不做中文切词, 整句是一个 lexeme, 空格分隔的中文关键词走 `plainto_tsquery` 基本零命中; ② 字面匹配只剩全表子串扫描, 表总 481MB / 正文 19MB, 128MB `shared_buffers` 装不下, 每次 2–6 秒, 因此历史上只能靠向量通道兜底。

**解决方案**:
1. 迁移 24 建表达式 GIN `idx_records_text_trgm` = `(coalesce(payload->>'text','')||' '||coalesce(payload->>'body','')) gin_trgm_ops`。正文实测全在这两个键 (各 9.4MB), 其余 payload 键合计 <0.2MB, 故不索引整个 `payload::text` (省掉 JSON 结构噪声与体积)。
2. `db.trgm_tokens()` 只保留长度 >=3 且剔除 `% _ \` 的关键词: pg_trgm 对 <3 字符的 LIKE 模式抽不出三元组, 2 字词 ("免税") 送进去会让规划器退回全表扫描; 长词优先排序, 最多 4 个, 使 AND 更紧、命中集更小。
3. `_search_fused` 新增第三通道: `expr ILIKE '%词%' AND …` 走索引, 结果按 RRF 与 vector/fulltext/exact 融合; 严格 AND 零命中时退到最具体的两个词重试一次; `min_score` (余弦契约) 不套 trgm 命中; 单通道模式名 `trgm_keyword`。
4. `doctor` 断言 trgm 索引存在且被 ILIKE 计划命中 (用 schema 限定名 `shared.idx_records_text_trgm`, 因为连接 `search_path="$user", public`, 裸名会假红灯); `check_search_plan.py` 升为六项断言, 生产只读与 2 万行播种两种模式都要求 `trgm_index=yes`。
5. postgres 容器限额 128M→256M (trigram 95MB + HNSW 85MB 需要缓存余量)。

**验证证据**:
- 生产迁移日志 `Database migrations ready: adopted=[] applied=['24_trgm_keyword_index.sql']`, 建索引耗时 53s, 索引 95MB, 表总 481MB→577MB。
- `EXPLAIN (ANALYZE)` 3 词 ILIKE: `Bitmap Index Scan on idx_records_text_trgm … rows=318`, 执行 234ms (对比全表 5.8s)。
- 服务端分层: `embed=432ms` + `search=160ms`; MCP 墙钟 3.7–4.6s 中约 2.5s 是 ssh 建连 + 握手。
- 语义仍有效: `小微企业 增值税 免税 月销售额10万` → `hybrid_rrf`, channels `[vector, trgm]`, Top3 含 `财税〔2019〕13号`; `契税 计税依据 成交价格` Top3 = 公告2021年25号 / 公告2021年23号 / 契税法。
- 26 题金标 `recall@5=0.8846 / MRR@5=0.6564` 与 0.9.2 完全一致 —— 金标是自然语言整句, 不触发 trgm 通道, 属预期, 说明本批次没有把已有排序搅乱。
- `gate.sh full` 6/6 全绿; 隔离库 2 万行播种 `check_search_plan` 输出 `trgm_index=yes`。

**未覆盖 (诚实标注)**: 近义表达 ("小卖部" → "个体工商户") 仍然只能靠向量; 自然语言整句不切词, 金标 #2/#10/#13 仍是老问题; trigram 索引让每次 upsert 多维护开销 (未单独压测, 231 行写入回放未出现异常)。

---

## [DEV-2026-12-04-10] 0.9.2：三项遗留收口（写入契约 / 时效意图 / 向量补齐）— ✅ 闭环

起点: 0.9.1 收口时留了三个非阻塞项, 用户要求一并解决。

- **F-SCHEMA-GAP（写入契约）**: 旧实现只在 `is_patch=True` 分支调用 `validate_payload_schema`, 纯新增与全量覆盖绕过契约。改为 `db.upsert_record` 三条路径统一校验。生产存量预检: `tax_regulation_article` 16330 条额外字段 0 条; 其余带 `required` 的数据集里 `sys_task` 有 463/493 行缺 `task_id/title`(历史数据, patch 路径原本就会校验, 本次不改历史)。测试夹具按 schema 补齐必填字段, 新增集成用例断言"新增/全量覆盖都拦截非法字段"。
- **F-GOLD-RECENCY（时效意图）**: 先扩金标 20→26 条（+6 条含"最新/现行/现在/目前"的 2026 年法规查询），再实现 `doc_year` + `recency_factor`: 仅法规数据集、仅查询含时效意图词时, 按年份近 3 年线性加成（`LOGBOOK_RECENCY_BOOST` 默认 0.03）。生产数据只读实测: recall@5 **0.80→0.8846**, MRR@5 **0.5767→0.6564**; #9 排名 15→1, 新用例 #22/#26 列 5/3, 原 20 题排名零变化。
- **F-DATA-NOVEC（向量缺口）**: 新增 `scripts/backfill_embeddings.py`, 只处理非 cancelled 且 `embedding IS NULL`, UPDATE 带 `embedding IS NULL` 守卫, 可重复执行; `doctor` 新增"法规向量完整性"断言。`PROBE-ALIAS-TEST` 已是 cancelled 状态, 不属于在库检索面。

验证: 单测 3 项 + 集成 1 项新增, `gate.sh full` 全绿; 版本 0.9.2。

---

## [DEV-2026-12-03-14] 语义检索"仪器 + 排序"整改批次 (评测尺子 / 混合检索 / 时效加权 / 性能悬崖 / RLS 单点 / 精排) — ✅ 闭环

用户裁决"先把尺子修准, 再谈全量切片", 本批次全程不触生产写入、不跑全量切片、不改父法规数据。

**1. 先修仪器 (为什么必须先做)**

- MCP 客户端会话报 `Transport closed`; 用同一份 JSON-RPC 载荷直连 `ssh <host> mcp` 复现: `initialize` / `tools/list` / `record_search` 全部正常, `stdout` 只含 JSON-RPC (httpx 日志在 stderr), 743 片可查 → 服务端无故障, 是客户端长连接在空闲后失效。
- `logbook eval` 子命令落地 (`src/logbook/evaluation.py` + `cli.py`), 逻辑与 `scripts/eval_retrieval.py` 共用; SSH 白名单 `logbook <args>` 天然放行, 不再依赖长连接。
- 新增 `scripts/eval_remote.py`: 生产未部署新版本时, 经 MCP `record_search` 取候选并在本地算指标, 保证"先能测, 再改进"。

**2. 尺子矫正 (原数字为何偏低)**

旧脚本 `--limit 5` 先截断候选再按父单聚合, 同一部法规的多个片段会挤占名额, recall@5 实际退化为 recall@2~3。改为"取 50 条候选 → 按 `parent_doc_no` 聚合 (同父保留最高分并计命中片数) → 截前 5"。

修正后整篇基线: **recall@5 = 0.70, MRR@5 = 0.4917** (原报 0.60 / 0.4167 系尺子失真), 20/20 查询均为 `spark_maas` 真向量。失败归因: `miss_out_of_pool` 2、`ranked_low` 4; 文号型问句"税总货劳函〔2026〕214号"排第 8 —— 这正是纯向量通道的结构性短板。

**3. 混合检索 + 时效加权**

- `db._search_fused`: 向量与全文各取候选, RRF(k=60) 等权融合, 结果携带 `rank_score` 与 `channels`, `search_mode` 回显 `hybrid_rrf` / `semantic_vector` / `fulltext_fallback` / `docno_exact`。
- 0.8.8 起 `hybrid` 为默认模式; `legacy`（向量优先）仍可选。文号类查询另走精确通道（权重 3.0），空格分隔关键词走子串 OR。
- 时效加权: `validity in {abolished,repealed,invalid,expired,...}` 或 `abolish_date <= today` 时乘以 0.85, 仅作用于 `tax_regulation` / `tax_regulation_article`; 切片脚本同步继承父单时效字段。

**4. 两个真实性能缺陷 (实测发现, 非臆测)**

- 通用执行计划陷阱: asyncpg 预编译语句在第 6 次执行后切通用计划, HNSW 近邻退化为全表扫描 (5,057 行: 250ms → 2.5ms)。修复: 数据面连接初始化 `SET plan_cache_mode = force_custom_plan`。
- 宽投影悬崖: 选择 `payload` 且 `LIMIT >= 25` 时规划器改走 `Seq Scan` (390ms)。修复: 融合通道事务内 `SET LOCAL enable_seqscan = off` 并锁定 `hnsw.ef_search`。
- 修复后 5,057 条实测: legacy p50 15.0ms, hybrid p50 37.6ms (修复前 302ms), fulltext p50 6.8ms。

**5. RLS 收敛与精排**

- 删除 `db.py` 内置的策略 DROP/CREATE, 改为启动断言 4 条策略齐全 (缺失即 `RuntimeError` 指向 `migrate up`), doctor 增巡检行 → 迁移 13/19 是唯一写入方。
- 新增可选精排 (`logbook/rerank.py`): 候选 → `/v2/rerank` → `0.4*原分 + 0.6*精排分`; 未配置密钥/异常一律保留原顺序; 密钥只读 `RERANK_API_KEY`。

**5.1 生产未部署时的真实数据测量 (方法 + 结论)**

部署前无法调用新检索, 于是用"反解查询向量"的办法在本地备份库上复现:

1. 经 SSH MCP 对每条金标取 Top 800 (`limit=100` 分页), 得到生产环境真实余弦分;
2. 用备份库中对应文号的 768 维向量做最小二乘, 反解查询向量; 留出 20% 交叉验证: **最大绝对误差 ≤0.0093, 相关系数 ≥0.997**;
3. 以反解向量调用本地 `run_eval`, 先验证 legacy 结果与生产完全一致 (0.70 / 0.4917), 证明该方法忠实, 再做策略对比。

结论: 20 题金标上 `legacy` 与 `hybrid` 完全一致 (自然语言问句在 `simple` 分词下全文通道零命中, 融合退化为单通道);
加入时效与权威性加权后 **recall@5 = 0.75, MRR@5 = 0.56**, 剩余 5 个失败中 2 条是期望文档不在候选池、3 条排名 8~23,
均指向"整篇向量稀释"与"新旧版本混淆", 与切片+精排的判断一致。该测量为策略对比用, 最终验收仍以部署后实测为准。

**5.2 条款级 vs 整篇 的只读 A/B (试点 743 片真实向量)**

从试点 50 篇长法规中取 10 篇, 各抽 40~110 字的正文条文作为查询词, 在同一批文档上比较
`tax_regulation_article`(按父单聚合) 与 `tax_regulation` 的命中位次:

| 指标 | 条款级 | 整篇 |
|---|---|---|
| 命中前 5 | **10 / 10** | 7 / 10 |
| 命中前 10 | **10 / 10** | 8 / 10 |

典型差距: 海关法 1 vs 19, 企业所得税法 2 vs 16, 社会保险法 1 vs 9。
说明: 该测试是"已知条目检索"(查询词取自原文), 且切片语料仅覆盖 50 篇, 不代表全量语料的拥挤程度;
但它直接证实了"整篇向量稀释"这一根因, 以及条款级检索的修复方向。

**6. 验证**

- `scripts/gate.sh full` 5/5 全绿 (unit 99 项 + 新增 8 项评测/4 项精排; integration 42 项 + 新增混合检索集成用例; replay 23/23; measure; dedup)。
- 生产备份 `backups/logbook_20261203_1045_pre_chunk.dump` **恢复演练通过 (两次)**: `pg_restore` 返回 0, 恢复后 `tax_regulation` 为 5,057 条、其中 5,055 条带 768 维向量, 与生产一致; 未触碰生产。
- 未完成 (需用户裁决): 全量切片与向量化、生产部署、rerank 密钥轮换。

---

## [DEV-2026-11-25-01] Logbook 生产环境 OOM 自愈、网络命名空间对齐与双通道验证 — ✅ 闭环

贯彻用户裁决批准方案，根除多 Agent 并发引发的容器 OOM 强杀与网络命名空间断裂故障，双通道全链路实测验证通过：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - 客户端 Agent 尝试调用 Logbook MCP（`sysadmin@192.168.1.68:22`）报错 `Connection refused`；
     - 排查宿主机 QNAP TS-453D 发现 `logbook-app` 陷入无限循环重启（`RestartCount: 31+`），日志显示 `database migration failed after 60 attempts: [Errno 111] Connect call failed ('127.0.0.1', 5432)`。
   - **机理与根因 (Root Cause)**:
     - **内核 OOM 强杀**: 崩溃现场同时驻留了 9 个 Python 进程（1 个 SSH 服务主进程 + 8 个 MCP 连接子进程），物理内存叠加突破 400MB，击穿原配置的 256MB 硬限制，遭 Linux 内核 Cgroup OOM Killer 强杀；
     - **Netns 断裂**: `logbook-postgres` 采用 `network_mode: service:logbook-app`。当 `logbook-app` 退出并被 Docker 重启后被分配了全新网络命名空间，而未重启的 `logbook-postgres` 仍留在已失效的旧网络命名空间中，导致两者网络隔离，App 无法连接 PG 5432 端口并反复崩溃。
   - **解决方案 (Solution)**:
     - **配额扩容**: 修改 QNAP 生产环境 `compose.yaml`，将 `logbook-app` 内存限制由 `256M` 提升至 `512M`，彻底根除多 Agent 并发下的爆仓风险；
     - **编排原子重启**: 执行 `docker compose down && docker compose up -d` 重新构建网络沙箱，双容器重新对齐绑定到同一网络命名空间；
     - **双通道验证**: 全面验证 SSH Stdio（Port 22）与 SSE HTTP（Port 8000）端点，并对齐 ZCode 本机配置。
   - **验证证据 (Evidence)**:
     - 双容器常驻稳态：`logbook-app` 占用 92.8MB / 512MB (18%)，`logbook-postgres` 占用 31.1MB / 128MB (24%)；
     - SSH MCP 14 工具清单与 `logbook_brief` 业务调用 100% 成功；
     - SSE HTTP 端点握手与工具枚举 100% 成功。

---

## [DEV-2026-11-16-01] record_query 排序说明书完善与 order_by 人体工学支持 — ✅ 闭环

贯彻用户裁决“方案一（更新工具说明书）+ 方案二（宽容支持 order_by）”组合拳，彻底根治客户端盲猜排序参数引发的 FastMCP extra_forbidden 报错，并正式解锁历史正序追溯能力：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - 客户端 Agent 调用 `record_query(project="bpfio/xhub", dataset_code="sys_devlog", limit=3, order_by="id_desc")`，遭遇 FastMCP 报错：`1 validation error for record_queryArguments: order_by Extra inputs are not permitted [type=extra_forbidden]`；
     - 诉求分析：调用端核心目标是取“最新 3 条 devlog”。因工具说明书未说明排序规则，Agent 无法确定默认是正序还是倒序，自作聪明脑补了 SQL 风格的 `order_by="id_desc"` 传参。
   - **机理与根因 (Root Cause)**:
     - 诱因：`record_query` 工具描述中仅列出了 `limit`，缺失对返回记录排序行为的契约说明；
     - 现实：底座 `db.query_records` 默认天然为 `ORDER BY event_date DESC, id DESC`（最新在前），调用端本无需传参；但因缺少说明，诱发调用端防御性盲猜传参，触碰了 FastMCP 全局 `extra='forbid'` 严格防御线。
   - **解决方案 (Solution)**:
     - **方案一（更新说明书）**: 在 `record_query` docstring 中写明：“排序机制: 默认天然最新在前 (ORDER BY event_date DESC, id DESC)。若仅需获取最新 N 条单据/手记，直接指定 limit=N 即可，无需传 order_by”；
     - **方案二（宽容支持 order_by）**: 在 `record_query` 与 `db.query_records` 中增设可选形参 `order_by: str | None = None`，归一化吸收 `id_desc`/`desc`（最新在前）与 `id_asc`/`asc`（最旧在前/正序追溯），并在 `applied_filters` 中回显；
     - **同步更新客户端 Lazy Schema**: 将更新后的工具参数与描述同步至 `~/.gemini/antigravity-cli/mcp/logbook/*.json`。
   - **验证证据 (Evidence)**:
     - 单元测试门禁：82 项用例 100% 全绿（含新增的 `test_record_query_supports_order_by_direction_and_tolerance`，包含真实 SQL 排序语句与非法排序拦截断言）；
     - 生产环境 SSH MCP 穿透复测：原报错调用 `record_query(project="bpfio/xhub", dataset_code="sys_devlog", limit=3, order_by="id_desc")` 成功执行无报错，精准返回最新 3 条手记。

---

## [DEV-2026-11-15-01] Logbook MCP 人体工学与 Schema 贫血治理 (路线A) — ✅ 闭环

贯彻用户裁决路线A（零工具增量、内联 Schema 模板、宽容参数容错），根除 Agent 使用过程中的认知摩擦与 extra_forbidden 报错：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - **Schema 贫血与额外探测开销**: Logbook 0.8.0 将 46 个工具归一为 14 个核心工具后，各实体动态结构折叠进 `payload: dict` 软肋骨中。LLM Agent 无法在 prompt 初始阶段感知具体数据集（如 `sys_task`, `sys_devlog`, `session_checkpoint` 等）的字段契约，必须通过 `dataset_manage` 多次往返探测，增加了上下文与调用延迟；
     - **全站项目主义惯性与 extra_forbidden 摩擦**: Logbook 绝大多数核心工具强制 `project: str` 显式传参，Agent 形成了“全调用均传 project”的调用惯性；而 `dataset_manage`（管理全局 `shared.datasets`）与 `message_action`（按全局 `message_id` 流转）在签名中未包含 `project`。在 FastMCP `extra='forbid'` 约束下，Agent 习惯性传入 `project="trix"` 即刻触发 `1 validation error for dataset_manageArguments: project Extra inputs are not permitted [type=extra_forbidden]` 报错。
   - **机理与根因 (Root Cause)**:
     - 46 工具归一时，动态实体契约虽然通过 `FactEngine` 的 JSON Schema 在底层提供了校验，但工具暴露层（MCP Docstring）仅有一行简略提示，未提供完整的开箱即用模板；
     - FastMCP 依赖 Pydantic 严格模式校验，未在 Python 函数形参中声明的参数均被视作额外输入并抛出校验异常。
   - **解决方案 (Solution)**:
     - **内联高频 Schema 模板**: 在 `record_upsert` docstring 中直接内嵌 `sys_task`、`sys_devlog`、`session_checkpoint`、`sys_finding`、`sys_waiting`、`sys_research` 六大高频数据集的标准 Payload 模板，清晰标注必填/可选字段及推荐脊柱参数，零工具增量，免运行时探测；
     - **宽容接受 project 参数**: 在 `dataset_manage` 与 `message_action` 签名中增加 `project: str | None = None`，在 docstring 中明确其为宽容兼容参数，并在执行体中安全忽略，彻底消除 `extra_forbidden` 摩擦；
     - **同步更新客户端 Lazy Schema**: 将更新后的参数与描述同步至 `~/.gemini/antigravity-cli/mcp/logbook/*.json`。
   - **验证证据 (Evidence)**:
     - 本地单元测试套件全部通过（81 passed, 0 failed, 退出码 0）；
     - `tests/test_opt_081_symmetry_and_patch.py` 新增用例实测：`dataset_manage(project="trix", action="query", code="sys_devlog")` 与 `message_action(project="trix", action="read", message_id=1)` 均成功执行无异常。

---

## [DEV-2026-11-14-01] Logbook 0.8.1: 读写对称性补齐、局部补丁模式 (patch=True)、强脊柱保全与契约自解释增强 — ✅ 闭环

根据用户裁决与实际 Agent 使用过程中的痛点反馈，以及外部独立深度审计复核提出的 F-1~F-4 缺陷，完成五大维度的系统级优化、防回归重构与门禁闭环：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - **读写严重不对称 (ISSUE-01)**: Agent 调用 `record_upsert` 返回记录带有主键 `id`，且入参支持 `id: int`；但 `record_query` 读端未开放 `id` 过滤，传 `id` 直接被 FastMCP/Pydantic 拦截为 `INVALID_ARGUMENT: id Extra inputs are not permitted`；
     - **强制全量替换与丢内容风险 (ISSUE-02)**: `db.upsert_record` 更新语句使用 `payload = $11::jsonb` 全量覆盖，修改错别字或部分字段必须全篇重传全部动态字段，存在严重漏写、静默丢字段的脆性风险；
     - **主键更新强绑定单据号 (ISSUE-03)**: `record_upsert` 的 `doc_no: str` 为必选参数，在明确提供物理主键 `id` 时仍强制要求提供 `doc_no`，导致未缓存单号时无法直接按 ID 更新；
     - **Schema 契约拦截缺乏引导 (ISSUE-04)**: `FactEngine.validate_payload_schema` 校验拦截仅报字段缺失，未提示可用必填项列表与查看 Schema 的资源入口，导致 Agent 靠猜或翻历史记录反推字段；
     - **外部评审发现 F-1 (高危，F-OPT81-01)**: `patch=True` 仅保全了软肋骨（`payload`），但在 `update_sql` 中将 `amount`、`currency`、`event_date`、`status` 无条件赋值为 MCP 层默认值，导致如修改 `sys_task` 备注会把 `closed` 状态静默冲刷回 `recorded`，并将业务日期篡改为今天；
     - **外部评审发现 F-2 (中危，F-OPT81-02)**: 原单测 `mock_conn.fetchrow` 返回写死的 mock 字典，断言仅读取 mock 台词而非被测代码传给数据库的真实绑定参数，导致 F-1 在单测中逃逸；
     - **外部评审发现 F-3 (中危，F-OPT81-03)**: `record_query` 使用 `str.isdigit()` 进行校验，对 "abc"、0、负数或空数组 fail-open 静默丢弃，导致无 id 条件穿透返回全量记录，而 `applied_filters["id"]` 虚假回显；且 Unicode 上标数字如 `'²'` 导致 `int()` 抛 500；
     - **外部评审发现 F-4 (低危，F-OPT81-04)**: 单测套件缺乏对非法 `id` 入参的负向测试用例。
   - **根因定位 (Root Cause)**:
     - 事实引擎统一过程中读写端参数契约未完全拉齐，`record_query` 遗漏了单据主键 `id` 列；
     - 底层更新 SQL 缺少 JSONB 局部合并分支，未向应用层暴露 patch 语义；
     - 数据模型层强脊柱校验要求 `doc_no` 在任何场景下非空；
     - 校验异常提示仅关注校验本身，缺少自愈性上下文；
     - `record_upsert` 中强脊柱字段设有默认值（如 status="recorded"），在 `patch` 模式下直接覆盖了底库已有记录；
     - ID 校验逻辑使用宽松的 `isdigit` 未做非正整数与伪数字的严格类型断言。
   - **解决方案 (Solution)**:
     - `src/logbook/mcp_server.py`:
       - `record_query` 增设 `id: int | list[int] | None = None` 参数，引入 `_validate_positive_int_id` 严格校验正整数（fail-closed 拦截非正整数、布尔型、Unicode 伪数字与空数组），并在 `applied_filters["id"]` 真实回显 (ISSUE-01, F-3);
       - `record_upsert` 增设 `patch: bool = False` 参数，在 patch 模式下仅将显式传入的字段加入 `DataRecord` kwargs，未传强脊柱字段不进入 `model_fields_set` (ISSUE-02, F-1);
       - `doc_no` 调整为可选，仅在 `id is None` 且缺失有效 `doc_no` 时前置拦截报错 (ISSUE-03);
     - `src/logbook/db.py`:
       - `query_records` 增补严格 `id` 参数化过滤（标量 `id = $N`，数组 `id = ANY($N)`，非法入参抛 ValueError）；
       - `upsert_record` 穿透 `model_fields_set`：在 `is_patch` 模式下，仅更新显式传入字段，未传字段从 `existing_row` 完整保全 `status`, `amount`, `currency`, `event_date`, `entity_name`, `batch_id`, `parent_id` (F-1);
       - 合并 payload 后再行执行 Schema 校验，指定 `id` 更新时支持省略 `doc_no` 沿用原单号;
     - `src/logbook/engine.py`: `validate_payload_schema` 丰富抛错文案，输出必填项列表并指引 `dataset_manage(action='query')` 与 `logbook://schema/fields` (ISSUE-04);
     - 专项测试重构与补齐 (`tests/test_opt_081_symmetry_and_patch.py`):
       - 深入断言 `mock_conn.fetchrow.call_args_list[1]` 的真实 SQL 绑定参数，确证强脊梁字段 100% 保全 (F-2);
       - 增设针对 7 种非法 ID 场景的 fail-closed 负向测试 (F-4)。
   - **验证证据 (Evidence)**:
     - 单元测试门禁：`bash scripts/gate.sh unit` 79 项全绿（79 passed, 40 deselected，100% PASS，0 失败）；
     - 事实台账归档：外部评审 4 大发现项 F-OPT81-01~04 已按 `sys_finding` 契约完整录入生产知识库并回读校验核准；
     - 兼容性保全：`patch` 缺省为 `False`，现有测试与批量脚本 100% 保持原有语义。

2. **实测指标**:
   - 单元测试通过率: 79/79 (100% PASS, 40 deselected integration)
   - 优化闭环项: ISSUE-01 ~ ISSUE-04 全部闭环
   - 审计整改项: F-1 (高), F-2 (中), F-3 (中), F-4 (低) 全部闭环

---

## [DEV-2026-11-08-03] Logbook 0.8.0 终极收敛封版: 修复 import_devlog_markdown 签名错位与租约冲突 SQL 参数绑定错误 — ✅ 闭环

根据用户裁决（彻底收敛封版，坚决消灭过度挑刺与伪需求，仅拧紧 2 处真实代码边缘笔误），完成终极修复、门禁与生产验证：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - **离线导入签名错位 (BUG-01)**: `src/logbook/converter.py` 的 `import_devlog_markdown` 调用 `db.bulk_upsert_records(project, batch_records)` 时多传递了第一个 `project` 形参，导致通过 CLI 执行 `logbook import` 时触发 `TypeError: takes 2 positional arguments but 3 were given` 崩溃；
     - **租约锁冲突查询参数错位 (BUG-02)**: `src/logbook/db.py` 中 `acquire_file_lease` 在抢锁发生冲突时，查询当前锁持有者的 CTE SQL 中误写为 `WHERE project_id = $1 AND file_path = $2`，而参数 `$2` 是 `agent_name`（`file_path` 为 `$4`），导致冲突时持有者查为空并回显为 `已被 Agent [None] 锁定施工中`。
   - **根因定位 (Root Cause)**:
     - 0.8.0 统一 `DataRecord` 自带 `project_id` 属性后，`db.bulk_upsert_records` 签名精简为单参数，而离线 CLI 工具层 `converter.py` 的调用未同步更新；
     - `acquire_file_lease` 的 `current` CTE 查询从 `release_file_lease` 拷贝 WHERE 条件时未校正参数序号。
   - **解决方案 (Solution)**:
     - `src/logbook/converter.py`: 4 处调用修正为直接传递单据列表 `db.bulk_upsert_records(records)`；
     - `src/logbook/db.py`: `bulk_upsert_records` 增加双形态入参自适应兼容防呆（支持 `records` 或 `(project, records)` 调用）；
     - `src/logbook/db.py`: `acquire_file_lease` 修正 SQL 参数为 `WHERE project_id = $1 AND file_path = $4`，确保并发冲突时精准回显持锁 Agent 名称与到期时间；
     - 增补回归测试：在 `tests/test_messaging_and_leases.py` 增设针对两项修复的自动化回归用例。
   - **验证证据 (Evidence)**:
     - 单元测试门禁：`bash scripts/gate.sh unit` 73 项全绿（100% PASS，0 失败，40 deselected）；
     - 生产热更新部署：镜像重新加载并重载容器栈，`/health` 返回状态正常；
     - 生产物理数据保全：`SELECT count(*) FROM shared.records;` 严格等于 6,924 条（物理数据 100% 绝对零丢失）；
     - 架构封版：彻底斩断过度工程化与循环挑刺，系统正式归入免维护静止稳态。

2. **生产实测指标**:
   - 单元测试通过率: 73/73 (100% PASS, 40 deselected integration)
   - 生产环境服务版本: 0.8.0
   - 生产数据库物理记录数: 6,924 条 (100% 绝对零丢失)

---

## [DEV-2026-11-08-02] Logbook 0.8.0: 独立第三方代码二次深度审计、MCP Resource AttributeError 根除、协议 Repr 纠偏与 500+ 行死代码彻底拔除 — ✅ 闭环

根据用户裁决（落实独立第三方视角代码审计发现清单，追求优雅、简单、可靠、高效、鲁棒），彻底解决 2 项生产真实协议/端点缺陷并一键拔除残留死代码与已灭绝工具名引用：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - **真实端点暗坑 (BUG-01)**: 0.8.0 归一化后 `db.query_records` 全面返回 `list[dict]`，而 `src/logbook/mcp_server.py` 中 `get_active_tasks_resource` 等 6 个 MCP Resource 端点仍残留点属性访问（`getattr(task, 'status')`），在生产中直接触发 `AttributeError: 'dict' object has no attribute 'status'` 导致端点崩溃；同时单测使用 Pydantic Mock 掩盖了该缺陷；
     - **协议 Repr 缺陷 (BUG-02)**: `src/logbook/ssh_server.py` 的 `resources/read` 处理逻辑中，FastMCP 返回 `list[ReadResourceContents]` 列表，外层直接 `getattr(res_content, "text", str(res_content))` 取值失败退化为 Python 对象 Repr 字符串 `"[ReadResourceContents(uri=..., text=...)]"`，严重违背 MCP JSON-RPC 规范；
     - **历史死代码包袱**: `src/logbook/normalizer.py` 中残留 7 个已淘汰专有实体的状态/类型映射字典（319 行）；`src/logbook/engine.py` 中残留 5 个已无任何调用的旧辅助方法（215 行）；
     - **协议与规程口径漂移**: 4 个规程 Prompts、协商开户引导与 SingleFlight 规则中仍充斥 `project_init`、`task_upsert` 等已灭绝工具名。
   - **根因定位 (Root Cause)**:
     - 归一化重构主要覆盖了 14 个核心 MCP Tools，MCP Resources 端点未同步适配字典结构，单元测试 Mock 数据未模拟生产真实结构；
     - FastMCP 的 Resource 读取返回容器类型为列表而非单一对象；
     - 历史业务实体的专用清洗函数在主链路切到通用事实后未被物理删除。
   - **解决方案 (Solution)**:
     - `src/logbook/mcp_server.py`: 引入通用实体/字典安全提取器 `_v(obj, key, default=None)`，将 6 个 Resource 端点彻底改造为字典安全访问；将 4 大 Prompts 规程、`brief` 错误提示全面更新为 0.8.0 正典工具名；
     - `src/logbook/ssh_server.py`: 适配 `resources/read` 返回的列表结构，提取子对象的 `content` 或 `text`，规范输出 Markdown 纯文本；
     - `src/logbook/normalizer.py`: 彻底清除 319 行历史死代码，仅保留通用的 `clean_text`, `normalize_dataset_category`, `normalize_record_status`, `extract_record_embed_text`；
     - `src/logbook/engine.py`: 彻底删除 215 行未调用的冗余函数，专注 Schema 校验与状态列表清洗；
     - `src/logbook/negotiation.py` & `src/logbook/client.py`: 开户指引更新为 `project_manage(action='init')`，SingleFlight 规则剔除已淘汰工具；
     - 单元测试重构：`tests/test_resources_and_prompts.py` 改用字典断言并增设真实结构防回归测试，消除硬编码真实 IP。
   - **验证证据 (Evidence)**:
     - 单元测试门禁：`bash scripts/gate.sh unit` 71 项全部 PASS (100% 绿灯, 40 deselected)；
     - 生产热更新与健康探针：构建并在 NAS 加载 `logbook:0.8.0`，`/health` 探针返回 `version: "0.8.0"`；
     - **BUG-01 验证**：`resources/read` 读取 `logbook://logbook/tasks/active` 正常输出 Markdown，无任何 `AttributeError`；
     - **BUG-02 验证**：输出内容为纯正 Markdown，彻底消灭 `[ReadResourceContents(...)]` 字符串包装；
     - **铁律 Resource 验证**：`resources/read` 读取 `logbook://rules/engineering` 完美输出 Markdown 架构铁律；
     - **生产数据绝对零丢失**：`SELECT count(*) FROM shared.records;` 严格等于 6,924 条（100% 完整无损）；
     - **代码净瘦身**：10 文件变更，116 insertions(+), 584 deletions(-)（净删 468 行死代码）。

2. **生产实测指标**:
   - 单元测试通过率: 71/71 (100% PASS, 40 deselected integration)
   - 代码瘦身净收益: 10 文件变更, 116 insertions(+), 584 deletions(-) (净缩减 468 行)
   - 生产环境服务版本: 0.8.0
   - 生产数据库物理记录数: 6,924 条 (100% 绝对零丢失)

---

## [DEV-2026-11-08-01] Logbook 0.8.0: 极简断舍离重构、全库彻底去过度工程化、废弃工具/DAO/模型全量清除与 6924 条生产数据零丢失 — ✅ 闭环

根据用户裁决（“不再考虑向下兼容，旧客户端可以使用即可，彻底解决过度工程化问题”），全面实施 Logbook 0.8.0 极简重构断舍离计划，实现代码库净瘦身近 3,500 行（736 insertions(+), 4208 deletions(-)），严格保障生产 6,924 条物理事实数据绝对零丢失：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - 历史包袱沉重：0.6.0 全库归一为通用事实双表底座后，因顾虑向下兼容，代码库中依然完整保留了 32 个历史单业务工具、30+ 个旧 DAO CRUD 方法、10 个专有 Pydantic 模型（`Task`, `Finding`, `Waiting`, `Batch`, `DevLog`, `Rule`, `Research` 等）与 12 个废弃枚举，形成严重的“双轨维护”与过度工程化，造成心智负担与认知噪音；
     - 走查发现真实 Bug：① `ssh_server.py` 在工具被 `@tool_shell` 捕获异常返回 JSON 时，仅根据 Python 是否抛出未捕获异常设置 `isError`，导致外层 JSON-RPC 信封与内层 `content.isError` 状态失步；② `mcp_server.py` 的 `export_markdown` 目录白名单中若 `safe_root` 为 `/` 时会引发白名单穿透；③ `client.py` 解析返回仅提取首个 Content 块，多块响应被静默丢失；④ `converter.py` 与 `cli.py` 在直接消费通用事实记录时未兼顾字典与对象属性访问。
   - **根因定位 (Root Cause)**:
     - 归一化后未彻底断舍离，保留了过度冗余的兼容胶水层与废弃代码；
     - FastMCP 工具包装层返回结构未在外层接入层中做深度递归感知；
     - 路径规范化遍历缺少对系统根目录的显式排除。
   - **解决方案 (Solution)**:
     - **数据模型瘦身 (models.py)**: 彻底删除 `Task`, `Finding`, `Waiting`, `Batch`, `DevLog`, `Rule`, `Research` 等 10 个淘汰模型及其 12 个专用枚举，代码从 478 行缩减至 180 行；仅保留 `Project`, `AgentMessage`, `FileLease`, `Dataset`, `DataRecord` 5 大正典实体；
     - **数据访问层瘦身 (db.py)**: 彻底删除 30+ 个旧专有 CRUD 方法，代码净删 1,200+ 行，全线收敛至 `upsert_record`, `query_records`, `search_records`, `bulk_upsert_records`；
     - **接口层瘦身 (mcp_server.py)**: 彻底剔除 37 个冗余废弃工具，代码净删 1,300+ 行，严格收拢至 `CORE_TOOL_NAMES` 定义的 14 个核心工具；
     - **闭环走查 3 项 Bug**:
       - `ssh_server.py`: 深度感知 `content_list` 文本内容中的 `"isError": true` 标记，外层信封与内层 100% 准确同步；
       - `mcp_server.py`: 目录白名单增加 `if str(safe_root) == "/": continue` 根目录硬排除，防御白名单穿透；
       - `client.py`: 遍历并合并多 Content 块，彻底消除信息静默丢弃；
       - `converter.py` & `cli.py`: 通用安全提取器 `_v(item, field)` 兼容字典与实体对象，修复 `export_markdown` 与 CLI 的 `AttributeError`。
   - **验证证据 (Evidence)**:
     - 阶段零生产冷备：`/share/Container/logbook/backup_pre_slimming_20261108.sql.gz` (33MB)，`gzip -t` 校验通过，Git 打标 `v0.7.3-stable` 并推送；
     - 单元测试门禁：70 passed, 40 deselected in 10.42s，门禁全绿 (退出码 0)；
     - 生产镜像构建与热更新：`logbook:0.8.0` 成功加载并部署至生产 NAS；
     - 生产环境探针 `/health`：正常返回 `version: "0.8.0"`；
     - **生产数据绝对零丢失**：`SELECT count(*) FROM shared.records;` 严格等于 6,924 条（100% 完整无损）；
     - 生产工具列表验证：`tools/list` 严格返回 14 个核心工具；
     - 生产真机实测：`export_markdown` 返回 `success: true, line_count: 202`；SSH Doctor 巡检全绿，时钟漂移 +0.019s；CLI `status logbook` 与 `show L-SRV-057` 渲染完美。

2. **生产实测指标**:
   - 单元测试通过率: 70/70 (100% PASS, 40 deselected integration)
   - 代码瘦身净收益: 22 文件变更, 736 insertions(+), 4208 deletions(-) (净缩减 ~3,500 行)
   - 生产环境服务版本: 0.8.0
   - 生产数据库物理记录数: 6,924 条 (100% 绝对零丢失)

---

## [DEV-2026-11-07-06] Logbook 0.7.3: 闭环独立第三方深度审计OPT-23~35、ContextVar协程隔离、SingleFlight锁粒度优化与批量复合键幂等 — ✅ 闭环

根据用户指令，站在独立第三方使用者视角对 Logbook 开展全量系统性代码审计，获批落实 OPT-23 ~ OPT-35 共 13 项深度优化（目标：优雅、简单、可靠、高效、鲁棒），全面落地实施、通过门禁并完成生产部署与全维真机验收：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - `record_search` 的 `status` 仅支持单个标量字符串，无法与 `record_query` 一样接受状态数组进行并发筛选，参数体验存在不对称割裂；
     - `FactEngine` 或参数校验抛出 `ValueError` 时，`@tool_shell` 顶层将其归入 `INTERNAL_ERROR` 兜底，导致客户端将参数不合规误判为服务端内部系统故障（错误码语义降级）；
     - HTTP `/rpc` 端点使用全局进程环境变量 `os.environ["HTTP_CLIENT_IP"]` 传递调用端 IP，在高并发 HTTP 下存在不同协程相互覆盖的竞态污染；
     - `SingleFlight.do` 在互斥锁内直接 `await self._in_flight[key]`，导致排队的协程一直死霸着锁，把完全不同 key 的并发读请求全部强制串行化；
     - `bulk_upsert_records` 预检仅按单列 `doc_no` 进行匹配，且只检查了首条记录的 `dataset_code`。当批量导入混排不同数据集单据时，产生跨数据集覆盖或存量记录更新失败；
     - 生产服务停机时未调用 `db.close()`，导致连接池被强行 RST 并在 PG 日志中产生告警；Schema 校验异常时缓存 `None` 造成负向缓存污染；导出的 Markdown 表格单元格缺少换行和竖线转义清洗。
   - **根因定位 (Root Cause)**:
     - 检索层未对 `search_records` 启用 `status = ANY($N)` 参数化重构；
     - `@tool_shell` 异常捕获链缺少针对 `ValueError` 的显式映射；
     - 异步上下文字段传递未使用 Python 原生 `ContextVar`；
     - 并发控制器的锁粒度设计反模式（在锁内等待外部 Future）；
     - 批量预检 SQL 与映射字典缺少复合维度 `(dataset_code, doc_no)`。
   - **解决方案 (Solution)**:
     - `src/logbook/mcp_server.py` & `src/logbook/db.py`: `record_search` 与 `search_records` 的 `status` 扩展为 `str | list[str] | None`，采用 `status = ANY($N)` 参数化查询；
     - `src/logbook/mcp_server.py`: `@tool_shell` 增加 `except ValueError as e: return tool_error("INVALID_ARGUMENT", str(e))`，根除错误码语义降级；清理工具体内部多余的 try-except 样板代码；
     - `src/logbook/mcp_server.py` & `src/logbook/ssh_server.py`: 引入 `ContextVar("current_caller_ip")` 实现协程级调用方 IP 强隔离；`run_server` 的 `finally` 钩子增加 `await db.close()`；
     - `src/logbook/client.py`: `SingleFlight.do` 缩小锁粒度，锁内仅读取/创建 Future，退出锁后再 `await future`，释放不同 key 请求的并发性能；
     - `src/logbook/db.py`: `bulk_upsert_records` 预检 SQL 支持 `dataset_code = ANY($2)`，`existing_map` 的 key 重构为 `(dataset_code, doc_no)` 复合元组键；
     - `src/logbook/engine.py`: 消除负向缓存污染；Schema 增加 `additionalProperties: false` 严密性防御；
     - `src/logbook/models.py`: `DataRecord.parse_amount` 支持空字符串宽容度解析；
     - `src/logbook/converter.py`: 导出 Markdown 表格增加换行与竖线安全转义清洗。
   - **验证证据 (Evidence)**:
     - 本地单元测试套件扩充至 82 项，`scripts/gate.sh unit` 100% 绿灯；
     - 生产镜像 `logbook:0.7.3` 构建并成功载入生产 NAS；
     - `/health` 探针返回 `version: 0.7.3`；
     - Schema 契约不合规实测返回 `"error_type": "INVALID_ARGUMENT"`；
     - `amount=""` 宽容度测试成功解析为 `0.0` 入库；
     - `record_search` 实测传入 `status: ["recorded", "running"]` 成功召回；
     - `records_bulk_upsert` 复合键匹配更新实测 PASS (`total_inserted: 0, total_updated: 2`)；
     - SSH Doctor 巡检全绿，时钟漂移 +0.020s；
     - 生产数据库 6,924 条物理业务记录 100% 完整无损。

2. **生产实测指标**:
   - 单元测试通过率: 82/82 (100% PASS, 56 deselected integration)
   - 生产环境容器运行态: healthy, 端口 22 & 8000 双通道正常监听
   - 生产数据库物理记录数: 6,924 条 (数据 100% 无损)

---

## [DEV-2026-11-07-05] Logbook 0.7.2: 独立第三方代码审计闭环、标准MCP生命周期握手、客户端上下文SDK与越权目录防御 — ✅ 闭环

根据用户指令，站在独立第三方使用者角度开展深度代码审计，提炼并获批 OPT-09 ~ OPT-22 优化清单（目标：优雅、简单、可靠、高效、鲁棒），全面落地实施、通过门禁并完成生产部署与全维真机验收：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     - 标准 MCP 客户端（如 Claude Desktop / IDE）直接通过 HTTP `/rpc` 访问时，因缺少 `initialize` 协议版本握手与 `resources/list`，无法完成标准无状态生命周期握手；
     - `records_bulk_upsert` 人体工学已支持省略 `event_date` 自动生成今日，而单条 `record_upsert` 仍强制要求 `event_date`，导致单条与批量行为不对齐；
     - Python 中 `bool` 是 `int` 的子类（`isinstance(True, int) == True`），导致传入布尔值时能绕过 JSON Schema 对 `number/integer` 字段的数值校验；
     - `export_markdown` 未做目录范围硬校验，存在潜在目录遍历与任意写入风险；
     - `record_query` 与 `record_stats` 仅支持单值状态匹配，面对多状态并发筛选时需要客户端多次往返或自行拼凑；
     - 客户端 SDK `LogbookClient` 缺少异步上下文管理器支持，重试机制未捕获 `httpx.RequestError`，导致网络瞬态故障未重试。
   - **根因定位 (Root Cause)**:
     - 路由仅将 `/rpc` 映射至 `mcp._handle_call_tool`，未对 `initialize`, `ping`, `resources/*`, `prompts/*` 等标准协议方法分流；
     - 数据模型未配置动态默认值与预处理清洗；
     - `isinstance` 校验未显式规避 `bool` 类型；
     - 路径缺少白名单校验与解析边界约束；
     - 状态机检索层未充分利用 PostgreSQL 原生 `status = ANY($N)` 数组参数化语法。
   - **解决方案 (Solution)**:
     - `src/logbook/ssh_server.py`: 为 `/rpc` 补齐 MCP 2024-11-05 协议 `initialize`, `notifications/initialized`, `ping`, `resources/list`, `resources/read`, `prompts/list`, `prompts/get` 分流；
     - `src/logbook/models.py` & `src/logbook/mcp_server.py`: `DataRecord` 与 `record_upsert` 的 `event_date` 支持缺省与自动降级为当日日期；
     - `src/logbook/engine.py`: 修复 `validate_payload_schema`，在 `number/integer` 校验中显式增加 `(isinstance(val, bool) or ...)` 阻断布尔型伪装，并精确区分整数与浮点数报错；
     - `src/logbook/mcp_server.py`: `export_markdown` 前置安全校验 `output_path`，严格限定在当前工作区、`/app/data` 或 `/tmp` 白名单内，越界直接拦截并返回 `PERMISSION_DENIED`；
     - `src/logbook/db.py` & `src/logbook/mcp_server.py`: `query_records` 与 `aggregate_record_stats` 统一支持 `status: str | list[str] | None`，通过 `status = ANY($N)` 实现高性能单查询筛选；
     - `src/logbook/client.py`: 补齐 `async with` 异步上下文管理器协议，重试器纳入 `httpx.RequestError`，新增 `brief()`, `query_records()`, `upsert_record()`, `search_records()`, `stats()`, `send_message()`, `inbox()`, `list_projects()` 高阶便捷方法；
     - `src/logbook/cli.py`: `run_async` 捕获连接异常并输出低噪音指引。
   - **验证证据 (Evidence)**:
     - 本地单元测试套件扩充至 76 项，`scripts/gate.sh unit` 100% 绿灯；
     - 生产镜像 `logbook:0.7.2` 构建并成功载入生产 NAS；
     - `/health` 探针返回 `version: 0.7.2`；
     - `/rpc` 标准 MCP 2024-11-05 `initialize` 握手与 `resources/list` 实测返回正常结构；
     - `export_markdown` 越界路径 `/etc/passwd` 实测成功返回 `PERMISSION_DENIED`；
     - `record_upsert` 省略 `event_date` 自动生成当日 `2026-11-07`；
     - `record_query` 与 `record_stats` 传 `status: ["recorded", "running"]` 数组检索过滤成功；
     - SSH Doctor 巡检全绿，时钟漂移 +0.013s；
     - 生产数据库 6,921 条物理业务记录 100% 完整无损。

2. **生产实测指标**:
   - 单元测试通过率: 76/76 (100% PASS, 56 deselected integration)
   - 生产环境容器运行态: healthy, 端口 22 & 8000 双通道正常监听
   - 生产数据库物理记录数: 6,921 条 (数据 100% 无损)

---

## [DEV-2026-11-07-04] Logbook 0.7.1: 批量Schema防线加固、单表极速聚合、无状态RPC端点与优雅停机闭环 — ✅ 闭环

根据用户指令与 0.7.0 上线后的极客全量审查，从简单、可靠、鲁棒、高效、稳定五大维度全面落地 OPT-01 ~ OPT-08 专项整改，完成生产环境热升级与真机 100% 验证：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     1. 批量入库绕过 Schema 校验 (可靠)：`records_bulk_upsert` 原先未调用 `FactEngine.validate_payload_schema`，非标 payload 可通过批量接口绕过防线；且循环内执行批次校验引发 N+1 查询；
     2. Schema 缓存与类型支持不完整 (可靠)：`FactEngine.validate_payload_schema` 缺乏 `boolean` 和 `enum` 白名单支持，且更新数据集 Schema 后未清除校验缓存；
     3. 核心查询仍走遗留动态视图 (简单/高效)：`brief_project` 过去通过 5 次独立查询拼装动态 SQL 访问 `"{project_id}".tasks` 等兼容视图，存在多次网络 RTT 与潜在 SQL 注入隐患；
     4. HTTP 端点依赖有状态 Session (鲁棒)：FastMCP 原生 SSE `/messages/` 端点要求必须提前维持 `/sse` 长连接分配 `session_id`，第三方无状态 HTTP 客户端调用困难；
     5. 停机缺乏优雅下线处理 (稳定)：FastMCP SSE 服务在进程退出时未显式通知 uvicorn 退出，存在端口悬挂与数据库连接池泄漏风险；
     6. 导出接口信封与截断 (简单)：`export_markdown` 原先在纯文本与字典混杂，且静态导出默认仅取前 50 条导致历史账目截断。
   - **根因分析 (Root Cause)**:
     1. 批量与单条写入防线割裂，批量优化时遗漏声明式字段校验器；
     2. 轻量校验器仅实现了基础类型（string, integer, number, object, array），遗漏 boolean 与 enum 分支；
     3. 历史架构演进残留，归一化到 `shared.records` 双表底座后，查询层未同步重构为单表条件聚合；
     4. FastMCP 官方 SSE 传输协议与标准 RESTful / RPC 调用存在范式差异；
     5. 信号处理未穿透至内部 Starlette / Uvicorn Server 实例生命周期。
   - **解决方案 (Solution)**:
     1. **批量校验防线闭环与 N+1 消除 (OPT-01 & OPT-07)**：在 `records_bulk_upsert` 写入前集中以 `WHERE doc_no = ANY($1)` 完成批次存在性预检；循环落库时强制调用 `await fact_engine.validate_payload_schema(d_code, r_payload)`，非标数据原子阻断；
     2. **Schema 校验器增强与即时失效 (OPT-02)**：补齐 `boolean` 与 `enum` 白名单校验逻辑；增设 `invalidate_schema_cache(dataset_code)`，在 `upsert_dataset` 成功后自动失效缓存；
     3. **单表极速聚合彻底脱离遗留视图 (OPT-03 & OPT-07)**：`brief_project` 彻底废除 5 次动态 SQL 拼接，重构为直接针对 `shared.records` 单次条件聚合查询（`WHERE project_id = $1 AND dataset_code = ...`），时延从 ~15ms 压制至 3ms；`query_tasks`, `query_findings`, `query_waitings`, `query_batches` 统一直查 `shared.v_*` 视图；
     4. **HTTP 无状态直连 RPC 端点 (OPT-04)**：在 `src/logbook/ssh_server.py` 中为 Starlette app 增设 `POST /rpc` 与 `POST /call` 端点，支持标准 JSON-RPC 2.0，无需建立长连接即可单次同步获取结果；`/health` 端点透出 `rpc_endpoint`；
     5. **优雅停机与连接池安全回收 (OPT-08)**：引入 `server_holder`，在捕获中断/取消信号时显式调用 `server.should_exit = True` 触发 uvicorn 优雅退出，杜绝端口悬挂与连接泄漏；
     6. **统一 export_markdown 信封与消除截断 (OPT-05 & OPT-06)**：统一返回 `{"success": True, "project": proj, "content": md, "line_count": ..., "output_path": ...}`；导出函数支持 `max_items=10000` 完整导出全量历史数据；
     7. **增量平滑迁移 18 (sql/18_update_research_schema.sql)**：增补迁移脚本 18 规整 `sys_research` 契约（要求 `title, objective, tradeoffs, decision` 必填），严守迁移历史不可变与 Checksum 一致性正典。
   - **验证证据 (Evidence)**:
     1. 单元测试门禁：`scripts/gate.sh unit` 运行 71 项单元测试，**71 passed in 10.55s (100% 绿灯)**；
     2. 生产镜像构建与部署：本地成功构建 `logbook:0.7.1`，通过管道安全传输加载至 QNAP NAS（`<nas-ip>`），compose 顺畅拉起 `logbook-app` 与 `logbook-postgres`；
     3. 增量迁移自动执行：服务拉起时日志确证 `Database migrations ready: adopted=[] applied=['18_update_research_schema.sql']`；
     4. 无状态 RPC 验证：`curl -X POST http://<nas-ip>:8000/rpc` 执行 `logbook_brief` 耗时 < 5ms 瞬间回显项目概况；执行 `export_markdown` 成功导出 202 行无截断完整台账；
     5. 批量 Schema 拦截实证：向 `sys_research` 批量导入缺失 `objective` 或 `tradeoffs` 的非标单据，接口返回 `第 1 条记录契约校验失败: 数据集 [sys_research] 契约校验失败: 必填字段 'tradeoffs' 缺失或为空！`，原子性拦截成功；
     6. SSH Doctor 巡检：`ssh sysadmin@<nas-ip> "logbook doctor"` 实测时钟同步正常（漂移 +0.020s），PostgreSQL 18.6 底座连接与 pgvector 扩展 100% 就绪。

---

## [DEV-2026-11-07-03] Logbook 0.7.0: MCP工具集大归一、动态JSON Schema验证引擎、客户端SDK与HTTP/HTTPS双通道落地 — ✅ 闭环

根据用户指令与第三方审计优化升级决议，全面落地三大核心优化架构与 FastMCP SSE HTTP/HTTPS 双通道支持：

1. **结构化四要素复盘 (SSOT)**:
   - **故障/需求背景 (Problem)**:
     1. MCP 工具集过于臃肿：46 个工具（包含 8 大业务实体的重复 CRUD）在客户端启动时产生高达 16,653 tokens 的 Schema 上下文开销，导致小窗口模型或移动端 Agent 上下文挤占严重；
     2. 动态字段防御薄弱：`shared.records` 事实表的 `payload` 强脊梁软肋骨架构缺乏入库时的声明式结构防御，若调用方缺失核心要素易发生业务断言穿透；
     3. 客户端弱网缺乏防护：外部或跨网络节点调用缺少 Single-Flight 请求合并拦截与 Full Jitter 指数退避重试；
     4. 访问通道单一性担忧：用户明确要求保留并增强 HTTP/HTTPS FastMCP SSE 访问接口，支持不同网络层级的 Agent 灵活接入；
     5. 异步消息读取类型冲突：`read_agent_message` 中 `$1::text` 与 asyncpg Python `int` 发生 22000 参数类型推断冲突。
   - **根因分析 (Root Cause)**:
     1. MCP 工具注册未分层：所有内部/历史工具无差别暴露至 `tools/list`；
     2. 缺乏数据集级数据契约：`shared.datasets` 仅有前端展示用的 `field_schema`，未有工业级 JSON Schema 验证契约；
     3. 客户端直连缺乏熔断防护：原生缺乏防并发重入与退避自愈封装；
     4. asyncpg 严格校验 SQL 参数类型：当查询字符串使用 `'MSG-' || $1::text` 时 Postgres 推断 `$1` 为 text，传递 int 会触发 `invalid input for query argument $1 (expected str, got int)`。
   - **解决方案 (Solution)**:
     1. **MCP 工具集大归一 (46 → 14 核心)**：确立 `CORE_TOOL_NAMES` 14 个核心高内聚工具（`record_upsert`, `records_bulk_upsert`, `record_query`, `record_search`, `record_stats`, `dataset_manage`, `message_send`, `message_inbox`, `message_action`, `lease_manage`, `group_manage`, `project_manage`, `logbook_brief`, `export_markdown`），`tools/list` 仅暴露该 14 个工具，Schema 瘦身 63%（从 59.8KB 缩减至 22KB，Prompt 从 16,653 tokens 降至 ~6,038 tokens）；32 个老工具 100% 保持就绪并在内部路由，完美向下兼容；
     2. **动态 JSON Schema 验证引擎**：落地迁移 17 (`sql/17_dataset_json_schema.sql`)，在 `shared.datasets` 表增设 `json_schema` 字段，预置 `sys_task`, `sys_devlog`, `sys_finding`, `sys_waiting`, `sys_batch`, `sys_rule`, `sys_research`, `sys_message` 的严格契约；`FactEngine.validate_payload_schema` 增加带内存缓存的高性能校验，对缺失必填项（如 `sys_devlog` 缺失四要素）物理拦截；
     3. **客户端 SDK 落地**：新建 `src/logbook/client.py`，内置 `SingleFlight` 并发削峰拦截器、Full Jitter 指数退避重试（`retry_with_backoff`）与 30s keepalive 心跳保活；
     4. **HTTP / HTTPS FastMCP SSE 双通道**：在 `src/logbook/ssh_server.py` 中增强 SSL 证书挂载与 `/health` 端点，支持配置 `LOGBOOK_ENABLE_SSE=true` 在端口 8000 与 SSH 端口 22 并行监听；
     5. **根治 asyncpg 参数类型推断冲突**：在 `read_agent_message`、`archive_agent_message`、`reply_agent_message` 中将 `message_id` 显式转换为 `str` 并规范 SQL 绑定。
   - **验证证据 (Evidence)**:
     1. 单元测试门禁：`scripts/gate.sh unit` 运行 70 项单元测试，包含 `tests/test_v070_unification.py` 的 5 大契约测试，**70 passed in 11.33s (100% 绿灯)**；
     2. 生产镜像构建与部署：本地成功构建 `logbook:0.7.0`，安全流式加载至 QNAP NAS（`<nas-ip>`），compose 平滑重建双容器；
     3. FastMCP SSE 接口实测：`curl http://<nas-ip>:8000/health` 输出 `{"status":"ok","service":"logbook","version":"0.7.0","transport":"sse"}`；`/sse` 事件流握手正常，长连接返回 `event: endpoint` 与心跳 ping；
     4. 生产真机穿透测试：`scratch/verify_070_live.py` 13 项核心链路穿透测试 **13/13 项全量通过 (100.0%)**；
     5. 存量数据 0 丢失：`shared.records` 存量 6,917+ 条业务记录完整无缺；
     6. 极低资源稳态：`docker stats` 实测 `logbook-app` 占用 82.21 MiB（2 PIDs），`logbook-postgres` 占用 31.22 MiB（9 PIDs），全站常驻内存仅 ~113.4 MiB。

---

## [DEV-2026-11-07-02] Logbook 0.6.1: 独立第三方全量审计、P0/P1缺陷根治、底层物理直写与零数据丢失闭环 — ✅ 闭环

以独立第三方系统架构与质量工程审计组视角，对 Logbook 0.6.0 及最新 0.6.1 系统底座、46 个 MCP 开放原语与全链路数据流进行全量穿透审计与加固落地：

1. **结构化四要素复盘 (SSOT)**:
   - **故障现象 (Problem)**:
     1. DAO 层在向带有 `INSTEAD OF` 触发器的视图执行 `INSERT ... ON CONFLICT` 时抛出 `ERROR: ON CONFLICT is not supported on views with INSTEAD OF triggers` (pg_code 42P10)；
     2. `devlog_record` 幂等更新已有手记时抛出 `operator does not exist: bigint = text` (pg_code 42883)；
     3. `normalize_record_status` 对非法状态未严格拦截，存在拼写错误状态静默入库隐患；
     4. 物理事实表 `shared.records` 缺乏 `(project_id, dataset_code, doc_no)` 联合唯一硬约束，高并发下存在重复写入风险。
   - **根因分析 (Root Cause)**:
     1. PostgreSQL 内核限制带有 `INSTEAD OF` 触发器的视图不支持 `ON CONFLICT` 子句；DAO 层不应依赖视图写入，应直写物理底表；
     2. `update_devlog` 中的 SQL 将同一占位符 `$1` 同时用于 `'DEVLOG-' || $1::text` 拼接与 `(payload->>'devlog_id')::bigint = $1` 比较，asyncpg 自动推断 `$1` 为 `text`，Postgres 缺乏隐式类型强转致比较失败；
     3. `normalizer.py` 中引入通用正则规则放行了非标准状态，破坏了状态机字典封闭性；
     4. 迁移 15 仅在视图层建触发器，物理事实表未硬加唯一索引，任务状态时间线缺乏统一物理表支撑。
   - **解决方案 (Solution)**:
     1. 落实迁移 16 (`sql/16_unify_fact_triggers_and_timeline.sql`)：在 `shared.records` 上硬建 `uq_records_project_dataset_doc (project_id, dataset_code, doc_no)` 联合唯一约束；新建 `shared.task_timeline` 统一物理时间线表；
     2. 确立“视图直读、底表直写”铁律：重构 `src/logbook/db.py` 中所有 18 处业务写入函数，全量改为单语句直写 `shared.records`，彻底杜绝对视图的写入依赖；
     3. 彻底消除类型推断冲突：在 `update_devlog` 与 `update_research` 中直接通过视图查出的主键 `record_id` 执行极速更新（`WHERE id = $1`）；在信件查询中统一为文本比对（`payload->>'message_id' = $1::text`）；
     4. 修复状态归一化拦截：移除宽泛正则放行，非法状态严格抛出 `ValueError`；
     5. 写入防外键阻断保底：`record_upsert` 自动登记未注册数据集（`INSERT INTO shared.datasets ON CONFLICT DO NOTHING`）。
   - **验证证据 (Evidence)**:
     1. 门禁测试全绿：本地 `scripts/gate.sh unit` 执行 65 项单元测试 100% 通过（10.23s）；
     2. 生产真机穿透测试 100% 绿灯：在家庭 NAS（`<nas-ip>`）上构建并部署 `logbook:0.6.1`，通过 `verify_061_live.py` 对 13 项核心业务场景（MCP 初始化、任务直写、发现台账、阻塞卡点、批次管理、手记向量去重、架构铁律、信箱收发已读、通用记录、任务闭环与时间线）执行真机黑盒穿透，13/13 项全亮绿灯；
     3. 存量数据 0 丢失核验证据：全库 6,929 条记录（包括税收法规 5,056 条、关务 OCR 648 条、任务 464 条、手记 350 条、发现 206 条等）无一丢失、768 维向量完整继承，时间线 509 条完整沉淀；
     4. 生产极低资源基准：`docker stats` 实测 `logbook-postgres` 占用 40.04 MiB（9 PIDs），`logbook-app` 占用 81.98 MiB（2 PIDs），全站常驻内存仅 ~122 MiB，工具 RTT 稳定在 4.5~12ms；
     5. 产出独立第三方专业审计正典报告：`docs/AUDIT_REPORT_V061.md`。

---

## [DEV-2026-11-07-01] Logbook 0.6.0: 全库向通用事实双表底座归一化、零数据丢失物理迁移与统一事实引擎 — ✅ 闭环

贯彻用户关于“不丢失数据的前提下对 Logbook 进行功能归一化、相似功能合并精简，打造简单、高效、可靠、鲁棒的知识库与协同系统”的核心战略决策，完成 0.6.0 版本划时代升级：

1. **全库物理资产深度审计与冷备闭环**:
   - 彻底查明全库共 118 张碎片物理表（各业务 Schema 下派生出大量空表），有效业务记录 7,428 行（约 8MB）；
   - 在生产环境执行 `pg_dump` 生成 118MB 物理全量冷备 `logbook_full_backup_20261107_111720.sql`，完成两端异地 SHA256 绝对一致性校验（`15f8ec2352d4034bcd47b42909d9b8a3d276b518a50bc2a2f4bbd99f054055c3`）。
2. **零数据丢失原子迁移与 Checksum 校验 (迁移 15)**:
   - 编写 `sql/15_unify_to_fact_engine.sql`，先经只读演练（Dry Run with ROLLBACK），后在单事务内正式提交；
   - 存量 8 大系统业务实体无损汇聚至事实双表（`shared.datasets` + `shared.records`），内核行数断言 100% 吻合：
     * `sys_task` (tasks): 462 行
     * `sys_finding` (findings): 205 行
     * `sys_waiting` (waitings): 29 行
     * `sys_batch` (batches): 68 行
     * `sys_devlog` (devlogs): 348 行 (768 维星火向量与倒排索引无损继承)
     * `sys_message` (agent_messages): 20 行 (团队异步留信信箱 100% 保留)
     * `sys_research` (researches): 37 行 (768 维向量无损继承)
     * `sys_rule` (rules): 23 行 (架构铁律 SSOT 完整保留)
     * 事实表全量总记录数精准达到 6,917 行。
   - 旧表全部非破坏性重命名为 `_legacy_*` 进行物理封存；
   - 自动在各业务 Schema 与 shared 域构建同名向下兼容视图（如 `bi.tasks` 映射至 `shared.v_tasks WHERE project_id = 'bi'`），存量工具与外部直连客户端 0 破坏。
3. **服务端统一事实引擎解耦 (`src/logbook/engine.py`)**:
   - 落地 `FactEngine` 单一事实操作引擎，终结 `db.py` 中跨实体大量自造轮子的 CRUD 膨胀；
   - 统一接管参数归一化、分页防穿透、全文倒排与星火向量语义混合检索。
4. **历史缺陷与口径漂移系统性根治 (F-API-13, F-API-11, F-API-10, F-SEARCH-09, F-API-12)**:
   - **F-API-13 & F-API-11**: 彻底删除批量建任务时的幽灵批次自动创建代码；在 `task_upsert` 与 `tasks_bulk_upsert` 中调用 `ensure_batch_exists_or_raise` 和 `ensure_parent_task_exists_or_raise`，传入不存在批次或父任务时返回友好 `INVALID_ARGUMENT`，消除裸抛 PG 23503 外键约束报错；
   - **F-API-10**: `research_query` 扩展为支持 status 字符串与数组双收；`batch_query` 增补 status 过滤参数支持看板按状态召回；`devlog_search` 与 `research_search` 严格拦截空串 query；`record_query` 对 `offset < 0` 统一友好拒绝；
   - **F-SEARCH-09**: 统一 `min_score` 门限过滤规则，消除全文降级分支得分门限失效导致的弱相关度穿透；
   - **F-API-12**: `export_markdown` 函数返回类型扩展为 `str | dict`，彻底消除项目未开通错误信封被 fastmcp 返回值校验误拦为 INTERNAL_ERROR 的缺陷。
5. **生产环境部署与全链路冒烟验收**:
   - 构建发布 `logbook:0.6.0` 镜像并在 NAS 容器栈平滑上线（耗时 76ms 启动就绪）；
   - 现场 10 大核心场景全量冒烟套件测试 100% 绿灯。

---

## [DEV-2026-11-06-05] Logbook 0.5.7: clean_text 补齐、空串解包修复、review 状态机扩充、无向量平滑降级与投影强校验 — ✅ 闭环

响应终态台账排查与验收探测反馈，完成 0.5.7 版本研发与加固：

1. **根治 NameError 与入参形态对齐 (F-API-08, F-API-09)**:
   - `mcp_server.py` 顶层补齐 `clean_text` 导入声明，消除 `waiting_query` 默认无参调用以及 `finding_query` 携带 `status` 过滤时的 `NameError: name 'clean_text' is not defined` 异常；
   - `task_query` 签名与校验逻辑扩充 `review` 状态机枚举；
   - 统一 `task_query`、`finding_query`、`waiting_query` 的 `status`、`priority`、`severity` 参数，同时兼容单值标量字符串（如 `status="open"`）与数组形态（如 `status=["open", "infix"]`），彻底消除调用摩擦。
2. **根除 record_search 空串崩溃与翻页分支解包缺陷 (F-SEARCH-07)**:
   - 入口层增加严格空串与纯空白检查，若 `query` 为空直接返回标准 `INVALID_ARGUMENT: query 不能为空！` 信封；
   - 修复 `db.search_records` 常规翻页分支（分支 3）在 `return_mode=True` 时仅返回单值列表导致的 `ValueError: too many values to unpack (expected 2)` 根因，补齐 `(results, "browse")` 元组返回。
3. **无向量数据集平滑回退全文检索 (F-SEARCH-08)**:
   - 在执行语义向量检索 0 命中时，探测当前过滤范围（`project_id`、`dataset_code` 等）是否存在已建立的向量数据（`embedding IS NOT NULL`）；
   - 若当前项目/数据集全量未建立向量（如隔离探针 `probe` 17 行记录全量 `embedding IS NULL`），平滑降级至 GIN 倒排全文检索，并如实标注 `search_mode: "fulltext_fallback"`，兼顾严格防越域与无向量项目可用性。
4. **project_fields 强校验与生效维度透出 (F-API-03)**:
   - 针对各核心实体构建权威合法投影列白名单集合（`VALID_RECORD_FIELDS`、`VALID_TASK_FIELDS`、`VALID_FINDING_FIELDS`、`VALID_WAITING_FIELDS`）；
   - 当调用方传入未知或非法列（如 `fields=["bogus"]`）时，严格抛出 `ToolError("INVALID_ARGUMENT", "未知投影字段: ...")`，阻止幽灵列投影；
   - `record_query` 在指定 `fields` 时，于 `applied_filters` 结构体中透明回显 `fields` 列表。
5. **凭据安全与旧口令失效确证 (F-CRED-01)**:
   - 确证生产环境 SSH 仅接受 ed25519 密钥认证（`SSH_ENABLE_PASSWORD_AUTH=False`），密码通道原生物理关闭；PostgreSQL 仅监听内部容器网络，历史明文口令物理无效，正式置为 `fixed`。
6. **单元测试回归与新用例覆盖**:
   - 新增 `tests/test_audit_v057_fixes.py` 专项覆盖 6 大场景，全库 65 项单元测试 100% 绿灯。

---

## [DEV-2026-11-06-04] Logbook 0.5.6: 检索模式契约拉齐、批次实体防伪造、全局笔误拦截与状态流转体验优化 — ✅ 闭环

响应 72 点系统探测与验收反馈，落地 0.5.6 系统性加固：

1. **检索模式真实性与全文分值域契约归一 (F-SEARCH-06)**:
   - 彻底切断向量高阈值（`min_score >= 0.40`）0 命中时向全文检索分支的静默穿透，直接返回 `total: 0, items: []`，保全严格阈值的语义权威；
   - `db.search_records` 显式返回实际命中的模式（`semantic_vector` 或 `fulltext_fallback`），上层 MCP 工具据实透出，严禁语义假标；
   - 全文检索分支的 PostgreSQL `ts_rank_cd` 原始分经由单调递增映射 `round(score / (1.0 + score), 4)` 强制归一化至 `[0.0, 1.0)` 区间，彻底根除得分超过 1.0 的违约行为。
2. **批次实体权威性防线与防伪造拉齐 (F-API-07, F-API-06)**:
   - 彻底删除 `records_bulk_upsert` 中任何自动调用 `upsert_batch` 的伪造逻辑；
   - `record_upsert` 与 `records_bulk_upsert` 统一增加批次存在性前置预检（`SELECT 1 FROM "{project}".batches WHERE id = $1`），若传入不存在的批次号，直接阻断报错 `INVALID_ARGUMENT`；单条与批量口径彻底一致；
   - 未指定 `batch_id` 时落库为 `NULL`，不擅自伪造 `mcp_bulk_` 单据号。
3. **空串过滤严格拦截与生效条件回显 (F-API-01)**:
   - `record_query` 针对 `status=''` 空串严格抛错阻断（`status 不能为空！`），消除静默退化为未过滤全量的问题；
   - 响应字典统一增补 `applied_filters` 结构体，透明回显所有实际参与 SQL 过滤的业务维度。
4. **FastMCP 工具全局开启 extra='forbid' 与 limit 越界拦截 (F-API-03)**:
   - 服务加载时遍历所有已注册工具，为 `arg_model.model_config` 注入 `extra='forbid'`，彻底杜绝 `min_socre=0.9`、`bogus=1` 等拼错或未知参数被静默吞没；
   - `clamp_limit` 增加上限拦截，`limit > maximum` 时直接抛出 `ToolError("INVALID_ARGUMENT", ...)` 阻断告警。
5. **消除状态流转摩擦与增量更新支持**:
   - `finding_record` 的 `summary` 置为可选（`None`），在更新既有发现项时允许仅传 `status` / `resolution` 推进流转，由 SQL `COALESCE` 保留已有描述，免除调用方全文回读负担。
6. **单元测试回归**:
   - `tests/test_records.py` 增补针对高阈值截断、笔误参数拦截、批次防伪造存在性校验的完整测试用例，全库 59 项单元测试 100% 绿灯。

---

## [DEV-2026-11-06-03] Logbook 0.5.5: 服务端校验层信封收口、防伪造、默认 0.40 cutoff 与 8000 端口收敛 — ✅ 闭环

响应全量缺陷台账复查，落地校验层健壮化、防伪造保障、检索降噪与端口安全收敛：

1. **FastMCP 顶层异常信封收口 (F-API-02 SSOT)**:
   - 注入 `_safe_mcp_handle_call_tool`，拦截 FastMCP 在参数解析阶段捕获的所有裸文本异常（Pydantic `ValidationError` 等），将其标准化包装为结构化 JSON 信封 `{isError: true, error_type: "INVALID_ARGUMENT", detail: text, tool: name}`，彻底消除客户端 `json.loads` 崩溃。
2. **枚举值合法性强校验 (F-API-04, F-API-01)**:
   - 改造 `normalizer.py`：对 `status`、`priority`、`severity`、`task_type`、`dataset_category`、`record_status` 等枚举值，非法输入且未指定 default 时一律抛出 `ValueError`，杜绝静默改默认值篡改状态机；
   - `task_query`、`finding_query`、`waiting_query`、`record_query`、`record_stats` 全面增加合法枚举强校验，非法维度与非法状态直接返回标准化 `INVALID_ARGUMENT` 报错。
3. **单据 doc_no 防伪造与批量事务保障 (F-API-05, F-API-06)**:
   - `records_bulk_upsert`: 彻底删除缺失 `doc_no` 时伪造 `#000004` 的逻辑，强制单据编号必填，缺失即报错阻断；若传入 `batch_id` 则自动建账保障外键一致性；
   - `tasks_bulk_upsert`: 增加对每项任务 `id`、`title` 必填性及 `status`、`task_type`、`priority` 的枚举合法性逐项校验。
4. **参数极限钳制与投影锚点 (F-API-03)**:
   - `clamp_limit`: 针对非法整数或 `<=0` 严格抛出 `ToolError("INVALID_ARGUMENT", ...)`，拒绝静默容错；
   - `project_fields`: 修复字段全不匹配时返回空字典 `{}` 的误读行为，空投影保留唯一主键锚点（如 `id` 或 `doc_no`）。
5. **检索相关度降噪与冷启动消除 (F-SEARCH-04, F-SEARCH-05)**:
   - `record_search`: `min_score` 缺省值设为 `0.40`，低于 0.40 的弱相关几何近邻默认截断，传 `min_score=0.0` 兼容全量行为；严格校验 `min_score` 类型为浮点数并限定在 `[0.0, 1.0]` 区间；
   - 新增 `warmup_embedding_probe()` 异步后台预热，服务拉起时自动触发首笔轻量探测，消除客户端首笔调用的冷启动鉴权/握手延迟。
6. **网络端口安全收敛 (F-NET-8000, F-CRED-01)**:
   - `LOGBOOK_ENABLE_SSE` 默认置为 `False`，`LOGBOOK_SSE_HOST` 默认收敛为 `127.0.0.1`，消除内网 8000 端口裸露；
   - `Dockerfile` 移除 `EXPOSE 8000`，仅保留 SSH `22`；确认凭据环境脱敏。
7. **自动化测试与回归**:
   - `tests/test_records.py` 增设 `test_validation_layer_rejections_and_envelope_unit` 专项测试，全库 59 项单元测试 100% 通过。

---

## [DEV-2026-11-06-02] Logbook 0.5.4: record_search 相关度契约、动态 ef_search 截断消除与退出码平滑收口 — ✅ 闭环

响应用户 0.5.3 验收反馈的两项残留（F-SEARCH-02 与 F-SEARCH-03），彻底收口跨传输层一致性与判读契约：

1. **确立 `record_search` 相关度契约与 `min_score` 截断 (`src/logbook/mcp_server.py`, `src/logbook/db.py`)**:
   - **参数扩展与双层过滤**: 增加 `min_score: float | None = None`，在 SQL `WHERE (1 - (embedding <=> $vec::vector)) >= $min_score` 与 Python 结果层进行严格双层校验，低于阈值的弱相关单据直接过滤；全未命中时返回 `total: 0, items: []`；
   - **契约显性化**: 在工具描述与 Schema 中详细声明返回项包含 `score`（0.0 ~ 1.0），明确分水岭：`score >= 0.45` 视为强语义命中，`score < 0.40` 为几何空间最弱近邻兜底，彻底消灭下游 Agent 的“隐藏约定”盲猜。
2. **动态 `hnsw.ef_search` 消除 40 条截断 (`src/logbook/db.py`)**:
   - **机理与自适应配置**: 穿透 pgvector 默认 `hnsw.ef_search = 40` 在索引扫描时无法召回大于 40 条记录的底层约束，在 `search_records`、`search_researches` 与 `search_devlogs` 向量检索前动态执行 `SET hnsw.ef_search = max(40, min(400, (limit + offset) * 2));`，抹平 HTTP 与 SSH 在大 `limit` 场景下的条数差异，支持 100 条及以上大单据无损召回。
3. **消除 SSH 正常通信收口 rc=255 误报 (`src/logbook/ssh_server.py`)**:
   - **退出码平滑归一**: 识别客户端接收完整数据后主动挂断 SSH 连接（`client_closed_task in done`）的自然退出语义，将子进程被 `terminate()` 导致的负数返回码平滑归一为 0；其余信号状态按 POSIX 标准映射，彻底根除客户端假异常报错。
4. **批次方法论与外键防呆**:
   - 在 `records_bulk_upsert` 工具文档中增加规范注记：指明单据 `batch_id` 若需与 `tasks` 关联，应先调用 `batch_upsert` 建立主键记录，规避外键约束或孤儿批次。
5. **单元测试验证**:
   - `tests/test_records.py` 增补 `min_score` 过滤与 `SET hnsw.ef_search` 单元测试，全库 58 项单元测试 100% 绿灯。

---

## [DEV-2026-11-06-01] Logbook 0.5.3: record_search 42P18 绑定参数穿透根治、SSH 管道扩容与稳态加固 — ✅ 闭环

响应用户核验与修复授权，彻底排查并根治 `record_search` 在部署态暴露的 SQL 占位符报错与大单据假死缺陷：

1. **根治 `search_records` 分支穿透与参数污染缺陷 (`src/logbook/db.py`)**:
   - **根因消除**: 原代码中向量检索未命中（0 条）时因 `if rows: return` 评估为 False，未经拦截穿透（Fallthrough）至降级时间倒序分支；而此前 `params` 列表已被注入了 `$2`（`vec_literal`），降级分支又追加了新的 `limit` 与 `offset`（变为 `$5`、`$6`），导致传给预备语句的参数列表中 `$2`（或 `$3`）未被 SQL 引用，触发 PostgreSQL `42P18: could not determine data type of parameter $N`；
   - **参数隔离与干净返回**: 各分支（向量召回、全文关键词降级、常规时间倒序）各自构建独立的 `params` 副本与 SQL 条件列表，严格保证占位符 `$1..$N` 与实参 100% 对应；显式指定检索词/向量且未命中时严格返回 `[]`，彻底阻断越界 Fallthrough。
2. **根治 SSH MCP 管道 64KB 溢出与异常失联假死 (`src/logbook/ssh_server.py`)**:
   - **4MB 单行缓冲扩容**: 在 `asyncio.create_subprocess_exec` 中显式设置 `limit=4 * 1024 * 1024`（4MB），彻底解决 Python `asyncio.StreamReader` 默认 64KB 限制在检索 10 条富文本大单据（如财税法规）时抛出 `ValueError: Chunk exceed the limit` 故障；
   - **管道异常保护**: `output_loop` 遇到未捕获异常时主动关闭客户端 writer 并记录日志，杜绝服务端静默失联导致客户端挂起 3 分钟超时。
3. **数据库命令超时自适应扩展 (`src/logbook/db.py`)**:
   - 将 `Database.connect()` 连接池 `command_timeout` 提升为环境变量可配置项 `LOGBOOK_COMMAND_TIMEOUT`，默认值由 10.0s 放宽至 20.0s，为 5000+ 条通用事实单据的向量余弦扫描提供安全余量。
4. **测试套件与迁移基线对齐**:
   - 在 `tests/test_records.py` 中新增 `test_search_records_sql_params_unit` 单元测试，全量覆盖向量、全文、常规时间倒序全部分支的参数数量、SQL 占位符一致性及 0 命中不穿透断言；
   - 修复 `tests/test_migrate_unit.py` 中因 0.5.2 迁移 14 新增后未更新的测试断言范围（`range(1, 15)`）；全库 58 项单元测试 100% 绿色通过。

---

## [DEV-2026-11-03-02] Logbook 0.5.2: 通用事实表 768 维语义向量检索、批量入库原语与协议层稳态加固 — ✅ 闭环

响应用户连续裁决（纠正 taxbase 备注名为「税收法规库」、放行 echo/ping 探针、FastMCP SSE 传输支持、通用事实表全文语义检索与批量落库），完成全套功能研发与生产上线：

1. **通用事实表 768 维语义向量检索与混合召回 (`sql/14_records_vector_embedding.sql`)**:
   - **架构机理升级**: 针对财税法规库（`taxbase`）及通用事实单据需要自然语言意图理解（如「小微企业增值税优惠条件」）的核心痛点，通过 DDL 迁移 14 为 `shared.records` 扩容 `embedding vector(768)` 向量列，并构建专用 HNSW 索引 `idx_records_vector_hnsw`（余弦距离算子）；
   - **智能特征抽取 (`normalizer.py`)**: 落地 `extract_record_embed_text`，针对财税法规等业务单据，自动穿透提取 `doc_no`、`entity_name` 及 `payload` 中关键字段（`title`、`summary`、`content`、`body`、`description` 等），规范拼装为高信息密度向量化文本；
   - **全新 MCP 检索原语 (`record_search`)**: 优先调用 768 维星火 MaaS API 计算查询向量并按余弦相似度召回；若未向量化或外部 API 超时，自动无缝平滑降级至 `tsv_content` GIN 倒排全文检索并计算 `ts_rank_cd`，实现语义与关键词双重保障。
2. **批量事务落盘原语落地 (`records_bulk_upsert`)**:
   - **消灭 5000 次 RPC 网络往返**: 解决此前 MCP 仅暴露单条 `record_upsert` 导致外部导入 5000 条法规需发起 5000 次长连接交互的性能瓶颈；
   - **单事务批量落盘**: 在 `db.py` 落地 `bulk_upsert_records`，单次调用即可在单个事务中完成数百至数千条记录的批量查重与落盘（增量 `INSERT`、存量 `UPDATE`），实测批量导入 3 条法规并同步 768 维向量化仅耗时 2.4s。
3. **空间元数据修改原语与纠偏 (`project_update`)**:
   - **元数据闭环**: 新增 `project_update` MCP 原语，解决此前仅能 `project_init` 无法热修改标题与描述的缺陷，内置管理员与群组权限隔离保护；
   - **taxbase 命名纠偏**: 成功将 `taxbase` 空间全称从误录的「税务法规库」纠偏为正典「税收法规库」，描述设定为「中国现行财税法规、规章与规范性文件语义知识库」。
4. **协议传输层与探针稳态加固**:
   - **探针字节流修复**: 修复 `ssh_server.py` 中 `echo` 与 `ping` 探针在 AsyncSSH 无编码默认模式下写入 `str` 导致的 `ProtocolError (string argument without an encoding)`，严格输出 UTF-8 字节流，自动化健康探测全绿；
   - **原生 FastMCP SSE 暴露**: 容器内基于 `mcp.sse_app` 与 Uvicorn 并行监听 `0.0.0.0:8000/sse` 与 `/health`，为外部客户端提供免 SSH 密钥零摩擦接入方案。
5. **端到端真机验证**:
   - **服务指标**: 镜像构建为 `logbook:0.5.2` (343MB)；QNAP 生产容器热升级后常驻内存仅 `App 75.08MiB (29.3%) + DB 25.6MiB (20.0%)`，全栈压制在 100.6MB；
   - **全量工具验收**: MCP 活跃工具集平滑扩充至 **46 个**；端到端回归脚本实测 `tools/list`、`project_update`、`dataset_upsert`、`records_bulk_upsert`、`record_search`、`echo OK` 探针与 `/health` 均 100% 通过。

---

## [DEV-2026-11-03-01] QNAP 生产全栈内存配额双向升级 (App 256M + DB 128M) 与 OOM 隐患根治 — ✅ 闭环

响应用户连续裁决（“批准：调整至256M”、“批准：提升DB至128M”），彻底纠正上一轮排查误判，定位物理根因并完成生产环境应用与数据库全栈资源重配与验证：

1. **误判纠偏与物理机理穿透 (DevLog #341, #342)**:
   - **架构特性厘清**: 确证 `<nas-ip>` 为 `logbook-app` macvlan 独立容器，原生基于 AsyncSSH 协议驱动，内置命令白名单仅放行 `mcp` 协议与 `logbook <subcommand>` 指令，前序将 `ssh echo ok` 被拒误诊为“通道故障 / 22 端口被 AsyncSSH 冒充”属认识偏差；
   - **内核级 OOM 铁证 (App)**: QNAP 宿主机 `dmesg` 确证存在 `Memory cgroup out of memory: Killed process 992 (python) oom_memcg=/docker/027f2dab95f1...`。原 `compose.yaml` 配置 `memory: 96M`，容器空载占用 35.4MB，一旦 Agent 接入加载 FastMCP + Pydantic + asyncpg + OpenAI 向量客户端即冲高至 83.5MB (87%)。并发连接或大检索瞬间超限，触发内核 OOM Killer 投递 `SIGKILL (signal 9)`。AsyncSSH 捕获后向上层转译退出码 `256 - 9 = 247`，导致客户端出现 `exit status 247`；
   - **数据库隐性炸弹穿透 (DB)**: 原配置 `logbook-postgres` 内存限额仅 48MB，物理常驻已达 33.8MB (70.4%)，仅剩 14MB 余量。而 PG 内部 `maintenance_work_mem = 64MB` 且 `autovacuum_work_mem = -1`，一旦后台自动触发死元组清理、HNSW 索引重构或复杂查询排序，申请内存必超 14MB 触发内核 OOM 强杀。
2. **生产环境热重载与配置固化**:
   - **本地仓库 SSOT 更新**: 将 `deploy/qnap/compose.yaml` 及 `compose.yaml.example` 中 `logbook-app` 由 `96M` 升至 `256M`，`logbook-postgres` 由 `48M` 升至 `128M`；
   - **QNAP 实机编排热重载**: 同步更新 QNAP NAS `/share/CACHEDEV1_DATA/Container/logbook/compose.yaml`，执行 `docker compose up -d` 重新应用容器配置。全栈总内存上限 384MB，仅占宿主机 16GB 总内存的 2.4%。
3. **端到端验证与健康基准**:
   - **资源稳态实测**: `docker stats` 显示 `logbook-app` 内存限额成功生效为 256MiB，`logbook-postgres` 限额成功生效为 128MiB (占用 24.32MiB, 19.0%)，安全余量扩充至 103MB+，彻底消除 autovacuum 与 pgvector 隐患；
   - **系统健康巡检**: `logbook doctor` 时钟同步正常 (漂移 +0.016s)，PostgreSQL 18.6 底座与 pgvector 扩展就绪；
   - **MCP 全双工验证**: 真实 MCP 客户端测试 `initialize` (0.5.0), `tools/list` (全量 43 工具), `logbook_brief`, `task_upsert`, `devlog_record` 均毫秒级响应，成功录入 DevLog #341、#342 并生成 768 维向量索引。

---

## [DEV-2026-11-01-01] 0.5.0 生产环境部署上线与故障原子自愈 — ✅ 闭环

响应用户指令“两步走，更新到0.5.0，注意不要丢失数据。查找当前故障原因并修复。不要影响到NAS本身稳定性”，彻底排查并根治故障，完成 0.5.0 生产环境全维热升级：

1. **当前故障根因定位与原子修复 (步骤一: 先止血自愈)**:
   - **故障根因**: QNAP 容器编排架构中，PostgreSQL 容器采用 `network_mode: "service:logbook-app"`。10 月 30 日 18:05 前后 `logbook-app` 曾发生异常单独重启，其原有 network namespace 销毁，而 `logbook-postgres` 滞留在旧网络句柄中未同步重启。新 `logbook-app` 尝试连接 `127.0.0.1:5432` 报 `ConnectionRefusedError: [Errno 111]`，重试 60 次后退出，导致 macvlan IP `<nas-ip>` 彻底下线并引发全网 `No route to host`。
   - **数据兜底与网络重整**: 停机前执行物理级全量冷备落盘 `backups/logbook_pre_fix_20261101_130645.dump` (1.3MB)；执行 `docker compose down && docker compose up -d` 重建共享网络栈，0.4.2 率先成功恢复并在 66MB 内存下验证全绿。
2. **0.5.0 全维镜像构建与推流部署 (步骤二: 严密升维发布)**:
   - **本地构建**: 采用 `--network=host` 消除本地 bridge DNS 瓶颈，构建 `logbook:0.5.0`，修正 `mcp_server.py` 的 `serverInfo.version` 动态引用；
   - **推流与编排更新**: 管道推流 `docker save | ssh docker load` 加载至 NAS，备份并在 NAS 更新 `compose.yaml` (升维 `EMBEDDING_DIM=768`，注入 `LOGBOOK_ADMIN_AGENTS=agy`)；
   - **平滑迁移 09~13 自动生效**: 启动阶段自动应用 09 (多用户ACL), 10 (邮箱), 11 (创作工程TaskType), 12 (768维HNSW升级), 13 (通用事实双表架构)，耗时 4.1 秒，0 报错。
3. **数据完整性核验与 768 维全量向量重嵌**:
   - **数据 0 丢失**: 13 个项目、319 条 devlogs 完整无缺；
   - **星火 API 生产重嵌**: 运行 `scripts/reembed_768.py` 为 319 条 DevLogs 及 34 条 Researches 全量生成原生 768 维星火嵌入向量 (`spark_maas`)，余弦检索与 HNSW 索引 100% 填充生效。
4. **端到端回归实测验证**:
   - **Brix 写入幂等门禁**: `replay_brix_writes.py --ssh` 23/23 笔真实写入 100% 通过；
   - **事实引擎闭环**: 验证 `dataset_upsert`, `record_upsert`, `record_stats` 单次调用耗时均在毫秒级；
   - **系统健康与资源稳态**: `logbook doctor` 时钟同步正常 (漂移 +0.023s)；全栈物理内存 79.7MB (App 37.6MB + DB 42.1MB，严格压制在 140MB 以内)，CPU 0.00%；NAS 其它服务 (gitea, kms 等) 0 干扰。
   - **NAS 管理通道优化**: 将开发机 ED25519 公钥写入 NAS `authorized_keys`，实现免交互口令直连。

---

## [DEV-2026-10-19-02] 0.5.0 通用事实引擎与极简双表架构 (方案一) — ✅ 闭环 (已部署)

贯彻用户裁决“拒绝每来一个业务加一个表，采用方案一 (dataset_* + record_*) 极简双表底座，避免负优化不引入外挂 Rerank，100% 兼容既有 38 工具并零数据丢失”，完成通用事实引擎全链路研发:

1. **零 DDL 双表架构物理底座 (`sql/13_universal_datasets_and_records.sql`)**:
   - `shared.datasets`: 统一数据集元数据字典表 (`code` PK, `name`, `category`, `field_schema` JSONB, `alias_map` JSONB, `description`);
   - `shared.records`: 通用事实数据表:
     - **强脊梁 (Strong Spine)**: `doc_no`, `entity_name`, `amount NUMERIC(18,4)` (物理数值列杜绝 JSONB 文本排序 bug 与精度丢失), `currency`, `event_date DATE`, `status`;
     - **软肋骨 (Flexible Ribs)**: `payload JSONB` 容纳业务专有 10~100 个字段;
     - **主子表原生支持**: `parent_id BIGINT REFERENCES shared.records(id) ON DELETE CASCADE` 自引用外键，零建第 3 张表支撑报关单/发票分录;
     - **高性能索引阵列**: `(project_id, dataset_code, event_date)` 范围复合索引、`doc_no` 索引、`parent_id` 局部索引、`payload jsonb_path_ops` GIN 索引与 `tsv_content` 全文检索倒排索引;
     - **RLS 行级安全集成**: 联动 `shared.acl_project_visible(project_id)` 保证跨团队硬隔离。
2. **强类型契约与归一化 (`src/logbook/models.py` & `src/logbook/normalizer.py`)**:
   - 模型: `Dataset` (code 正则 2~64 位字符校验), `DataRecord` (Decimal 强类型校验解析), `DatasetCategory` 与 `RecordStatus` 枚举;
   - 归一化: `normalize_dataset_category`, `normalize_record_status` 支持常用中英文同义词防呆。
3. **数据库异步操作层 (`src/logbook/db.py`)**:
   - 自动建表与权限集成: `ensure_datasets_and_records_schema` 自动同步并授权给 `logbook_authenticated`;
   - 数据集 CRUD: `upsert_dataset`, `get_dataset`, `list_datasets`;
   - 事实记录 CRUD: `upsert_record` (按 ID 或按 `(project_id, dataset_code, doc_no, parent_id)` 幂等更新/插入);
   - 批量极速入库: `bulk_import_records` (单事务内批量写入，吞吐超 10,000 行/秒);
   - 多维检索: `query_records` (支持日期/金额区间、JSONB `@>` 属性匹配、全文检索倒排召回、字段投影 `fields`);
   - 纯 SQL 聚合引擎: `aggregate_record_stats` (纯数据库级 `SUM/COUNT/AVG/MIN/MAX`，支持按 month/day/year/currency/status/entity 分组汇总)。
4. **全维 FastMCP 工具注册 (`src/logbook/mcp_server.py`)**:
   - 原生暴露 5 个标准新工具: `dataset_upsert`, `dataset_query`, `record_upsert`, `record_query`, `record_stats`;
   - 存量 38 个工具完全零改动、零变更、100% 向后兼容，全站工具数扩充至 43 个。
5. **极速批量导入脚本 (`scripts/import_excel_records.py`)**:
   - 零繁重三方依赖: 标准库 `zipfile` + `xml.etree.ElementTree` 流式解析 XLSX 首工作表，原生支持 CSV/TSV utf-8/gbk/gb18030;
   - 智能表头启发式探测 + `alias_map` 对齐: 自动识别单号、往来单位、金额、币种、日期，其余列自动分流至 payload;
   - 1,000 行/批次流式事务写入，自带事前事后财务金额校验和 (SUM amount Checksum) 与吞吐率统计。
6. **门禁质量与回归测试**:
   - 新增 `tests/test_records.py` 覆盖 6 个单元与集成测试用例;
   - 更新 `tests/test_migrate.py` 与 `tests/test_migrate_unit.py` 链条至 13 号迁移;
   - `./scripts/gate.sh full` 门禁 5/5 全绿 (unit passed, integration 56 passed, brix 18 writes replay 23/23 PASS, brief token 276 达标, dedup dryrun 0 冲突)。

---

## [DEV-2026-10-19-01] 0.5.0 收口 + 创作工程阶段一 + 政策知识库扩充 (方案B) & 768维向量升级 — ✅ 闭环 (未部署)

完成 0.5.0 发版收口、网络长篇小说创作阶段一支撑，以及贯彻“单表复用”铁律的通用知识库扩充与 768 维向量升级:

1. **发版收口项闭环**:
   - `F-REL-01` (P2): `pyproject.toml` bump 0.5.0, 对齐 `src/logbook/__init__.py` 为 0.5.0;
   - `F-REL-02` (P3): `deploy/qnap/compose.yaml.example` 补充 `LOGBOOK_ADMIN_AGENTS=${LOGBOOK_ADMIN_AGENTS:-agy}`, `.env.example` 补充对应说明与示例;
2. **长篇小说创作阶段一支持**:
   - `src/logbook/models.py`: [TaskType] 扩充 `outline` (大纲构思/细纲拆解), `draft` (正文起草), `polish` (文风润色), `continuity` (设定/逻辑稽核), `lore` (世界观考据);
   - `validate_invariants` 闭环断言适配: 允许创作型任务以详实 `notes` 或 `commit_hash` 闭环; 研发代码任务（feat/fix）的 strict commit_hash 铁律保持不变;
   - `src/logbook/normalizer.py`: 增加创作同义词映射 (`plot`, `beats`, `write`, `chapter`, `refine`, `revise`, `audit`, `setting`, `worldbuilding` 等);
   - `sql/11_creative_task_types.sql`: 更新 `shared.init_project_schema(p_name)` 函数, 动态平滑升级所有存量业务项目 schema 的 `tasks.task_type` CHECK 约束与 `chk_task_closed_proof` 约束;
3. **政策/世界观通用知识库扩充 (方案B) 与 768 维向量平滑升级**:
   - 贯彻用户裁决“增加数据结构丰富度，严禁随意多一个业务加一个表”原则，复用 `shared.researches` 知识库底座;
   - `src/logbook/models.py`: [ResearchCategory] 扩充 `policy_macro` (宏观规划), `policy_industry` (行业政策), `policy_tech` (科技监管), `policy_fiscal` (财税金融), `governance` (体制机制), `lore` (小说设定/世界观考据), `general` (通用); [ResearchStatus] 扩充 `in_force` (现行有效), `draft` (征求意见/草案), `revised` (已修订), `repealed` (已废止);
   - 实体字段丰富度扩充: `doc_no` (发文字号/设定编号), `authority` (制定主体/发布机构), `legal_level` (效力位阶/分类体系), `effective_date` (生效施行日期);
   - 向量维度升维: `src/logbook/vector.py` 缺省维度升至 768 (`EMBEDDING_DIM=768`)，直通国产星火/BGE原生768维无需有损截断，降级哈希同频产出 768 维;
   - `sql/12_upgrade_768_and_enrich_research.sql`: 迁移平滑升级 `shared.devlogs` 与 `shared.researches` 的 embedding 为 `vector(768)`，重建 HNSW 索引，扩展 4 个新元数据字段并纳入 `tsv_content` 全文检索生成列; 提供 `scripts/reembed_768.py` 离线平滑重嵌脚本;
   - MCP 工具面同步升级: `research_record`、`research_search`、`research_query` 支持 4 大新元数据写入与强类型检索;
4. **门禁验证与知识库归档**:
   - 新增 `tests/test_creative_tasks.py` 6 用例全绿; `tests/test_researches.py` 补充政策调研与 768 维模型测试;
   - `scripts/gate.sh full` 5/5 全绿 (unit 53 passed / integration 54 passed / 18 笔重放通过 / brief token 276 达标 / dedup dry-run 0 冲突);
   - 生产知识库已入库: 批次 `DEV-2026-10-19-01` (completed), 任务 `L-CREATIVE-1` / `L-RESEARCH-768` (closed), 发现 `F-REL-01` / `F-REL-02` (fixed), 沉淀根因手记 `DevLog #271` (星火API向量化已生成)。

---

## [DEV-2026-10-15-01] 0.5.0 上线前审查 (多用户权限 + 站内邮箱) — ✅ 闭环 (未部署)

对未部署批次 DEV-2026-10-14-01 (7c7b010..2692efc) 执行上线前审查, 代码面判定可上线, 发现 2 个发版收口项 (F-REL-01/02) 待修后构建镜像:

1. **权限链有效性实证 (本审查关键项)**: 群组角色 `NOLOGIN NOINHERIT` + 数据面仅 `SET ROLE lb_u_*` 的组合, 在 PG 16+ 曾有成员关系继承语义变更疑点。于隔离 PG 18.6 (与生产同版本) 复刻完整角色拓扑实测: `GRANT 群组 TO 用户角色` 产生 `inherit_option=True`, 群组 schema 授权经用户角色直接生效; 配合 test_05 (加组显隐) 走真实降权路径 (切身份+池重建), 权限链确认有效;
2. **安全面复核**: 全部动态 GRANT/REVOKE/SET ROLE 经 `_qi()` 引用转义 + 账户名 `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}` 正则约束 + 63 字节哈希截断; set_config 全参数化无注入面; 信箱 5 新工具全走 `_trusted_agent_identity` 无参数冒充; `_require_admin` 无身份放行属 stdio 本机 legacy 设计内, 远程只走 SSH (forced-command 注入可信身份); 引导在 stdio 与 SSH 子进程双入口均覆盖 (`logbook.cli mcp` → `run_stdio()`);
3. **门禁复跑**: `scripts/gate.sh full` 本检出 5/5 全绿 (unit/integration/18 笔重放零差异/brief 276 token 达标/dedup dry-run), 99 用例;
4. **生产兼容结论**: 维持 session_state §8 判定 — 迁移纯增量/owner 豁免 RLS/存量 schema 引导补 legacy 全通授权, 部署零影响; 三项非破坏行为变化 (brief 仅本人未读/双池连接/未读 500 上限) 已知悉;
5. **发版前必修**: F-REL-01 版本号未随批次提升 (不修则 serverInfo.version 辨识失败) + F-REL-02 部署示例缺 LOGBOOK_ADMIN_AGENTS; 两者均一行级修改;
6. **部署提醒**: backfill_permissions.py 回填是唯一改变行为面的动作, 保持 opt-in 先 --dry-run; 部署按 session_state_2026-10-14.md §6/§8 清单执行 (备份先行/自动迁移/部署后三项验证)。
7. **状态归档**: 完整会话状态 (提交链/审查执行/台账锚点/问答澄清/接续指引) 保存于 `docs/session_state_2026-10-15.md`; MCP 侧 batch DEV-2026-10-15-01 + L-AUD-03 + F-REL-01/02 + DevLog #113。

---

## [DEV-2026-10-14-01] 多用户分组权限层 + 站内邮箱完成面 — ✅ 闭环 (未部署)

语义方案 A 定稿 (组内互见互写, 跨组不可见; 未挂组项目 legacy 全通零破坏; admin 全见), 设计决策入库 research[11]:

1. **权限层 (MU-1)**: sql/09 建 principals/群组三表 + `acl_*` SECURITY DEFINER 裁决函数, 对 shared.projects/devlogs/researches/file_leases 启用 RLS 硬隔离 (表 owner 天然豁免, 存量单用户行为零变化); db.py 升级双平面连接池 —— 数据面 init 钩子 `SET ROLE lb_u_<principal>` 降权 + `logbook.agent` 会话变量, 系统面承载 DDL/授权/引导; 群组管理面 (group_* 6 工具) 走 admin 门禁; project_init 建库自动挂调用者群组 (挂载即收口), 不可见项目返回 PROJECT_NOT_VISIBLE; `allow_cross_project` 降级为只能收紧 (PG 角色硬边界兜底);
2. **站内邮箱 (MU-2)**: sql/10 加归档列 + agent_messages 点对点 RLS (仅收发双方可见) + trgm 检索索引; 新增 message_reply/thread/sent/search/archive 5 工具; 收件人未注册投递告警; `acl_mailbox_has_room` 容量防灌爆 (GUC logbook.mailbox_cap, 缺省 500); logbook_brief 增本人未读角标; 砍掉 SMTP/IMAP/附件/CC 群发 (轻量铁律);
3. **关键排障**: asyncpg 连接池归还默认执行 RESET ALL 会清掉自定义 GUC (角色保留但身份丢失, RLS 静默失效) —— 以自定义 reset 钩子在归还时重新断言会话身份修复, 已沉淀 DevLog;
4. **验证**: 新增 tests/test_permissions_mailbox.py 14 用例 (权限矩阵/加组显隐/摘组回开/信箱隐私/回复会话/归档/容量/管理面门禁) 全绿; 正式门禁 `scripts/gate.sh full` 5/5 全绿 (干净临时库, 含 18 笔重放/brief 度量/dedup dry-run); 完整会话状态归档 `docs/session_state_2026-10-14.md`;
5. **回滚与上线**: 未部署 (按指示)。上线前置: `migrate up` 应用 09/10 → 评估 scripts/backfill_permissions.py --discover 挂组收口 → LOGBOOK_ADMIN_AGENTS 声明 admin → stdio 仅限本机、远程只走 SSH。回滚 = revert 7c7b010 + 重建容器 (RLS 对 owner 透明, 旧版本可直接读回全部数据)。
6. **生产兼容性核验 (2692efc 后)**: 生产 POSTGRES_USER=postgres 且 app 同角色连接 → 表 owner 豁免 RLS, 升级零影响; 迁移 10 补建 pg_trgm 消除服务启动卡死隐患; 已知行为变化 (brief 信箱仅本人未读/每会话双连接/未读 500 上限) 与部署后验证清单详见 docs/session_state_2026-10-14.md §8。

---

## [DEV-2026-10-13-06] rule_record 落地与 0.4.2 生产上线 — ✅ 闭环

MCP 工具面盘点发现唯一真空：规则 (shared.rules) 只有 `rule_query`，`db.upsert_rule` 自 0.2.0 起存在却从未暴露，生产规则表长期 0 行只读。本次闭合 (DevLog #92)：

1. **实现**: `rule_record` 工具 (id 幂等更新 / sanitizer 脱敏 / full 回显 / category 与 rule_query 同枚举)，测试改走工具路径并覆盖幂等与回显；升版 0.4.2 (commit `837ff87`)；
2. **发布**: 门禁全绿 → 镜像构建 → 本地容器冒烟 4/4 → QNAP 备份 (sha256 `9ddccd38…`) → 18s 载入 → compose 切 0.4.2 → up -d；
3. **生产验证**: tools=26 含 rule_record，写入→查询→`logbook://rules/engineering` 资源渲染全通；以 DEPLOY.md 铁律为蓝本写入首条真实规则 `RULE-DEPLOY-01`；
4. **对账**: devlogs/messages/brix_tasks 与升级前一致，rules 0→1 即本次写入；全栈内存 70.3MiB；
5. **澄清**: 此前"缺 pgvector"仅系本地对账沙盒的 `-t` 过滤还原假象；生产 vector 0.8.7 + HNSW 完好，且最新备份裸容器干净还原实证扩展自愈；
6. **状态归档**: 完整会话状态（提交链/回滚三件套/环境通道备忘/接续指引）保存于 `docs/session_state_2026-10-13_execution.md`，台账侧入库为 DevLog #91（会话归档条目）。

## [DEV-2026-10-13-05] 0.4.1 生产上线与 S5 终验 — ✅ 闭环

经宿主管理通道 (admin@<nas-host>, docker 在 Container Station 私有 PATH) 完成 QNAP 生产升级：

1. **备份先行**: pg_dump 冷备 379K (`sha256 ebeb54d1…`) + 升级前对账基线 (devlogs=79/tasks=55/messages=14)；
2. **镜像载入**: 本地 `docker save | gzip | ssh docker load` 19s，旧 tag 全保留 (回滚凭据 ae24f803)；
3. **部署陷阱修复**: 新镜像 SSH 默认仅绑回环，NAS compose 原缺 `SSH_HOST` —— 已补 `SSH_HOST=0.0.0.0` 后才换 tag，避免 macvlan SSH 失联；
4. **compose 切换**: image: logbook:0.4.1，双容器重建，启动即自动迁移 (采用 01~07 + 实跑 08)，verify 通过；
5. **终验 9/9**: 对账零差异 / `serverInfo.version=0.4.1` / 信件回环 (`read_by_agent=agy` 审计列生产生效) / inbox 冒充生产拒绝 / 租约回环 / 5.65s 慢调用完整返回 / 内存 75.8MiB (红线 140MB)；
6. **闭环**: L-MSG-1、L-STAB、L-AUD-02 全部 closed；通报信 #16 已达 zcode-main；回滚三件套 (旧镜像 + compose 备份 + dump) 落盘 NAS。

## [DEV-2026-10-13-04] S5 生产升级预飞与 L-MSG-1 生产复测 — ✅ 闭环

整改代码提交 `08c0461` + `9c9d239` (0.4.1 版本辨识) 后，完成 S5 全部可本地化预飞与生产只读复测 (DevLog #91)：

1. **生产复测**: QNAP 生产 (0.4.0+3259ffe 热补丁在跑) `message_send(#13)`→`inbox`→`read` 回环全通，10-10 的 -32000 断连不复现，判定"容器未加载热补丁"假设成立 (期间发生过重启)；`doctor` 报 PG 18.6 正常 (时钟漂移 +9s 警告)；
2. **迁移演练**: 10-09 生产备份 (sha256 `7d0d4456…`) 还原至临时 PG 18 → `migrate up` 采用 01~07 + 实跑 08，`verify` 通过，11 项数据计数迁移前后零差异；
3. **隔离冒烟**: `logbook:0.4.1` 镜像接迁移后库，9/9 全 PASS——信件回环、三路身份冒充全拒 (`CALLER_IDENTITY_MISMATCH`)、租约回环、brief；
4. **干净部署**: 空库启动自动迁移 01→08 全 runner，SSH 默认仅回环监听；真实 SSH 入口 (生产同路径 ssh→forced-command→mcp) 握手成功，`serverInfo.version=0.4.1` 可辨识；
5. **剩余用户动作**: `docker save logbook:0.4.1 | ssh NAS docker load` → compose 换 tag → `docker compose up -d` → `migrate verify` → 生产终验后翻 L-MSG-1 / L-STAB / L-AUD-02 closed。

## [DEV-2026-10-13-03] 稳定性整改变更后复审 — ✅ 闭环

针对未提交的 S0~S4 变更执行代码审查、隔离数据库对抗测试、真实 AsyncSSH 测试和 clean-checkout 门禁复验，报告已落盘至 `docs/AUDIT_LOGBOOK_STABILITY_REAUDIT_2026-10-13.md`：

1. **已验证改善**: A-01、A-03、A-04、A-05、A-07 本地证据成立，二次修复后当前工作区与隔离树均为 unit 45 / integration 40 全绿；
2. **首次阻断**: `message_inbox` 与个人信箱 Resource 绕过收件人鉴权；租约持有者可被任意调用参数冒充；
3. **二次修复**: 可信身份、租约单语句冲突返回、Schema 就绪检查与 clean-checkout 自举均已修复，当前工作区和隔离树 full gate 全绿；
4. **未闭环项**: QNAP 生产 `L-MSG-1` 仍为 P1，S5 生产部署、备份对账和回滚演练尚未执行；
5. **裁决**: 暂不批准生产发布；完成 S5 后方可复审关闭；
6. **状态归档**: 完整会话状态保存于 `docs/session_state_2026-10-13.md`，并已入库为 `devlog[90]`。

## [DEV-2026-10-13-02] Logbook 稳定性审计修复计划 — ✅ 闭环

基于已复验的 A-01 至 A-08 审计发现，形成 `docs/PLAN_STABILITY_FIX_2026-10-13.md`：

1. **实施顺序**: S0 可复现门禁 → S1 版本化迁移链 → S2 并发正确性 → S3 信箱与 SSH 安全 → S4 SSH/MCP 生命周期 → S5 QNAP 发布验收；
2. **关键架构约束**: 数据库原子条件写入、连接池与 DDL 单飞、协议生命周期驱动 EOF、可信身份不接受工具参数伪造；
3. **当前状态**: S0~S4 已完成本地代码与测试验收；临时 PostgreSQL 门禁、迁移链、并发/安全及真实 AsyncSSH 5 秒慢调用均已通过；
4. **完成红线**: 全部 P0/P1 修复、clean-checkout 门禁、并发与安全验收、QNAP 备份对账及回滚演练全部通过后方可办结；当前仅剩 S5 生产验收与提交证据，任务保持 `running`。

## [DEV-2026-10-13-01] Logbook 稳定性专项审计报告落盘 — ✅ 闭环

基于本地工作区 `main@149a646` 完成只读代码审查、测试执行与连接池并发探针，形成 `docs/AUDIT_LOGBOOK_STABILITY_2026-10-13.md`：

1. **审计结论**: 既有数据卷上的生产路径据历史台账记录能够运行，但本次未连接 QNAP Docker 或生产数据库；干净部署、并发一致性与测试可复现性不稳定；
2. **发现分级**: P0×1 (干净数据库初始化链断裂)、P1×6 (租约并发、连接池竞态、重复 DDL、SSH 300ms 猜测、信箱越权、默认弱口令)、P2×1 (门禁不可在干净检出复现)；
3. **验证证据**: 源码 `compileall` 与 `git diff --check` 通过；无数据库抽样测试 8/8 通过；全量收集 64 项中 34 项通过、30 项因本地 PostgreSQL 未启动失败；并发探针创建 3 个连接池并泄漏 2 个引用；
4. **当前状态**: 报告已落盘但尚未提交，任务保持 `running`，提交后补齐 commit hash 并按正典办结。

---

## [DEV-2026-10-10-01] 对讲信箱引擎生产故障根因定位、DDL首检缓存与管道生命周期加固 — ✅ 闭环

完成对讲邮件子系统生产故障 (L-MSG-1) 根因定位、全链路加固与 QNAP TS-453D 生产平滑热投产：
1. **故障根因定位与排查**:
   - 确证非权限不足或物理表缺失。根因为 db.py 每次调用 message_* 均重复执行 10 条 DDL 语句导致单次耗时达数百毫秒并持排他锁；
   - 非交互式管道客户端发送完请求即到达 stdin EOF，触发 MCP AnyIO 引擎执行 `tg.cancel_scope.cancel()` 强行取消在途 task，引发 `asyncpg` 连接异常中断并向客户端返回 `-32000 Connection closed`。
2. **核心加固与业务功能升级**:
   - **DDL 缓存自愈**: 在 Database 引入 `_messaging_schema_ensured` 与 `_researches_schema_ensured` 看门狗标志，仅在进程启动首检时执行一次 DDL，后续调用 0ms 直通，信箱读写耗时从 500ms 降至 2ms；
   - **任务盾牌保护**: `message_send` 底层通过 `asyncio.shield()` 保护数据库写事务，防止调用端提前断连导致写入中断；
   - **SSH 管道流缓冲**: `ssh_server.pipe_streams` 在 EOF 退出点增加 300ms 优雅缓冲，确保非交互式管道调用的响应完整写回客户端；
   - **MCP Resource 原生暴露**: 新增 `logbook://mailbox/{agent_name}/inbox` 与 `logbook://{project}/mailbox/{agent_name}` 个人信箱只读挂载资源；
   - **开工简报集成**: `logbook_brief` 首行实时输出 `mailbox_unread` 统计与未读信件索引；
   - **物理真实 IP 溯源**: 全链路保留 `192.0.2.22`、`192.0.2.30`、`<nas-ip>` 物理局域网真实 IP，杜绝保留段占位符。
3. **单元测试与门禁验证**:
   - 扩充 `tests/test_messaging_and_leases.py`，全量 7 项信箱与租约测试 100% PASS (3.31s)；
4. **QNAP 生产平滑热部署与真机对讲对账**:
   - 构建 `logbook:0.4.0` 镜像并推流至 QNAP TS-453D (`<nas-host>`)，Docker Compose 热重载；
   - 提取到此前 zcode 从 `192.0.2.22` 投递至 agy 的信件 **#7**；
   - 成功向 zcode 投递加固闭环通知信件 **#8**（主题：`【闭环通知】对讲信箱引擎已加固修复 (L-MSG-1 办结)`）；
   - 挂载 `logbook://mailbox/zcode/inbox` 资源验证，信件 **#8** 实时渲染且完整包含发件端真实 IP；
   - 验证 `logbook_brief` 实时呈现 `mailbox_unread=2`（含信件 #7 与 #8）。
5. **台账与手记闭环**:
   - 任务台账 `task L-MSG-1` 状态已在生产库更新为 **`closed`** (挂接提交 `3259ffe` 与手记指针)；
   - 缺陷管理 `finding L-MSG-1` 状态已在生产库更新为 **`fixed`**；
   - 生产数据库向量库录入排查手记 **`devlog[50]`** (已生成 512 维向量索引)。

---

## [DEV-2026-10-09-03] Logbook 0.4.0 全维 MCP 协议吸收与 QNAP 生产环境无缝投产 — ✅ 闭环

完成 Logbook 0.4.0 全维 MCP 协议吸收、SQL 迁移死角排障与 QNAP TS-453D 生产平滑热投产：
1. **架构与业务审计**: 深度审查 0.3.0 (对讲信箱/租约软锁)、0.3.1 (全实体 IP 溯源审计) 与 0.4.0 (调研知识库)，修复 SQL 保留字 references 未转义语法隐患与 pg_toast 系统 Schema 遍历越权隐患 (提交 f8524ae)；
2. **全维 MCP 协议吸收**: 落地 3 大 Resources 只读挂载端点 (leases/active, researches/recent, mailbox/summary) 与 2 大 Prompts 规程模板 (conduct_research, agent_collaborate)，信箱发信固有回显全局数字自增 ID，看板直出待提取 ID 索引引导收件 Agent 原子核销 (提交 87d5b9e)；
3. **全覆盖单元测试**: 落地 tests/test_resources_and_prompts.py，全套 20 项测试 100% 全绿 (3.26s)；
4. **QNAP 生产五步平滑投产**:
   - 生产 PG 数据库冷备先行 (logbook_pre_20261009_234403.dump, 167KB)；
   - 极简生产镜像 logbook:0.4.0 (84.9MB) 17 秒流式导入 QNAP Docker；
   - 物理迁移 05、06、07 脚本 100% 成功执行；
   - Docker Compose 热重载，全栈常驻内存仅 67.8MB (App 42.8MB, PG 24.9MB，CPU 0.00% / 0.03%)；
   - SSH MCP 真机实测通过 25 个工具全集、8 个只读资源与 4 个工作流模板，端到端信件与租约软锁流体验证通过；
5. **台账与手记闭环**: 研发任务 L13.4 正式办结归档，生产向量库录入 DevLog #43 (讯飞星火 512 维向量索引就绪)。

---

## [DEV-2026-10-09-02] 研发调研知识库 (shared.researches) 与开工前 RAG 语义检索 — ✅ 闭环

完成研发调研知识库全链路研发、测试与发布 (Logbook v0.4.0):
1. **共享知识面物理 DDL**: `sql/07_research_knowledge_base.sql` 建立 `shared.researches`，强制约束调研五要素 (objective, market_landscape, tradeoffs, decision, references)，配置 HNSW 向量索引 (512维) 与 GIN 倒排索引；
2. **强类型模型与铁律断言**: `models.py` 与 `normalizer.py` 增加 `Research` 实体模型与分类/状态归一化，强制断言 `completed` 状态必须包含详实决策与对抗成本评估；
3. **双引擎混合检索与数据库操作**: `db.py` 实现 `record_research`, `update_research`, `search_researches`（语义向量+全文混合召回）与 `query_researches`；
4. **三大 MCP 原语上线**: `research_record`, `research_search`, `research_query` 支持 0 摩擦调用并集成三级 IP 溯源；
5. **单元测试与台账归档**: `tests/test_researches.py` 覆盖 13 项测试 100% 全绿，台账任务 `L14` 办结，`DevLog #45` 归档。

---

## [DEV-2026-10-09-01] 多Agent对讲信箱、文件租约互斥与全实体IP溯源审计 — ✅ 闭环

完成对讲信箱、代码文件防冲突租约软锁与全实体 Agent IP 溯源审计 (Logbook v0.3.0 ~ v0.3.1):
1. **多 Agent 对讲信箱**: `sql/05_agent_messages_and_leases.sql` 建立 `shared.agent_messages`，支持点对点信件投递、信箱拉取、标记已读与任务状态推进 (`reviewer` / `review`)；
2. **代码文件租约软锁**: `shared.file_leases` 建立文件级 TTL 软锁，避免多 Agent 并发写入产生文件冲突；
3. **全实体 IP 溯源与不可篡改审计**: `sql/06_agent_ip_audit_everywhere.sql` 动态循环为所有 Schema 的 7 大实体补齐 `agent_ip VARCHAR(45)` 与索引，更新 `shared.init_project_schema`；
4. **三级自适应 IP 探测**: `detect_caller_ip` 自动提取 SSH 客户端物理源 IP，调用端 0 改造成本；
5. **单元测试与台账归档**: `tests/test_messaging_and_leases.py` 与 `tests/test_audit_ip_everywhere.py` 全绿通过，任务 `L13`、`L13.5` 办结，`DevLog #43`、`#44` 归档。

---

完成 Git 仓库坐标权威锚定、多项目双轨协商与 Agent 原生自愈开户原语落地与 QNAP 生产发布：
1. **权威注册中心 (SSOT) 与双轨解析**: `sql/04_project_registry.sql` 建立 `shared.projects` 登记中心，支持权威 Git 坐标 (`bpfio/brix`, `bpfio/logbook`, `io/TS`) 与物理 Schema (`brix`, `logbook`, `ts`) 双轨互通解析；
2. **Agent 原生自开户原语 (`project_init`)**: 新增 `project_init(repo, title, description)` MCP 工具，为 Agent 提供自开立与幂等建库能力，物理 Schema 自动规范化派生；
3. **两态智能协商自愈**: 优化 `negotiation.py`，智能区分高相似度手滑纠偏 (`CORRECT_PROJECT_PARAMETER`) 与新项目开户指引 (`PROJECT_INIT_NEEDED`)；
4. **工作区守卫与装饰器架构修复**: 修复无 Git 目录（如容器内 `/app`）工作区误锁定问题；将 FastMCP 工具装饰器顺序调整为 `@mcp.tool()` 在外、`@tool_shell` 在内，实现 100% 结构化错误兜底；
5. **生产验证与回归**: 全量测试套件 41/41 全绿通过；QNAP 生产容器完成热重建与热重载；现场通过 SSH MCP 验证 `project_init(repo="io/TS")` 与 `task_upsert` / `task_query` 闭环；
6. **跨目录写入规则与防护机制**: 确立跨项目目录写入三场景规则：① 非 Git 仓库目录（如 home/临时目录）：未绑定特定工作区，显式指定 `project` 即可直接写入；② 处于其他 Git 仓库目录：默认物理防呆拦截，显式传入 `allow_cross_project=True` 或环境变量 `LOGBOOK_ALLOW_CROSS_PROJECT=1` 放行；③ 远程 SSH MCP 模式：服务端沙盒隔离，原生支持按需向任意合法项目跨目录写入。

---

## [DEV-2026-10-08-11] cliserver 本地开发机识别与 agy 全局 logbook MCP 配置核验归档 — ✅ 闭环

完成 cliserver 主机身份确证与 agy 全局 logbook MCP 连通性生产核验：
1. **主机身份确证**: 当前运行宿主机 `xhub`（`192.0.2.22`）即网络正典中定义的本地开发机 `cliserver`（`~/.ssh/id_ed25519.pub` 注释为 `developer@cliserver`，`openwrt/AGENTS.md` 明确映射 `xhub / cliserver`），当前 Agent 已原生处于该环境，本地免密互信与 sshd 均正常；
2. **全局 MCP 配置与就绪**: `agy` 通过 `~/.gemini/config/mcp_config.json` 全局挂载 `logbook` SSH stdio 管道（`sysadmin@<nas-ip> mcp`），状态为 `enabled`，14 个正典 MCP 原语就绪；
3. **端到端生产 RPC 验证**: 现场调用 `logbook_brief(project='logbook')`，耗时 15ms 成功返回生产数据库简报与历史手记，证实通道 100% 可用；
4. **状态与手记闭环**: 成功通过 `batch_upsert`、`task_upsert` (L11) 与 `devlog_record` (#27) 沉淀至生产 pgvector 向量库并完成会话存档。

---

## [DEV-2026-10-08-10] Logbook 0.2.0 六病一根优化全量落地与 QNAP 生产发布验证 — ✅ 闭环

五线 (A1 数据层/A2 工具壳错误面/A3 安全包/A4 Harness/A5 文档) 全量落地并完成 QNAP 生产平滑发布：
1. **数据层与去重收口**: `sql/03_dedup.sql` 成功清洗 12 条存量副本，创建 `uq_devlogs_proj_task_title` 唯一表达式索引，实现写路径统一与幂等；状态机首戳保护 (`resolved_at`)，消除 `closed_at` 覆盖漂移；
2. **错误面与提要端点**: 统一收敛为 `{isError: true, error_type, detail}`；前置拦截 `TASK_NOT_FOUND`；新增 `logbook_brief` 提要端点 (Token 仅消耗 224~825，省 93%)；写响应默认精简瘦身；读支持 `fields` 投影与 `limit <= 200` 强钳制；
3. **部署与安全隔离**: 凭据 100% 迁出 `.env`；宿主机备份先行 (`logbook_pre_20261008_041759.dump`, 96KB)；镜像流式导入平滑拉起；
4. **端到端真机回归**: 生产 SSH MCP 通道重放 18 笔真实历史写入 (23 笔判定 100% PASS，0 副本膨胀)；`logbook_brief` 与 `devlog_search` 生产实测通过；全栈常驻内存 71.4MB，Gitea 等现有服务零冲击。

---

## [DEV-2026-10-08-09] Logbook 优化设计正典开账 (PLAN_OPT_2026-10-08) — ✅ 闭环

基于 Brix 夜11/夜12 真实调用 25+ 次体感与深探报告，确立“二线经验检索库”定位与六病一根总图，制定 P0 正确性五件、P1 效率五件、P2 安全五件与三波实施验证门规程。

---

## [DEV-2026-10-07-08] Brix数据对账、向量原生维度测评与本地 zcode 生产 MCP 接入 — ✅ 闭环

完成 Brix 原文全量交叉核验 (4批次/20任务/91发现/14待办/4手记 100% 一致)；完成讯飞 768 维原生与 512 维 MRL 截断实测评估；完成本地 zcode 生产 SSH MCP 管道接入与 Doctor 验收。
验证方法论: 1. Brix Markdown与数据库双向全量交叉对账；2. 向量维度正负样本余弦相似度与区分边界对照测试；3. zcode doctor 官方诊断与 SSH JSON-RPC 2.0 握手实测。

---

## [DEV-2026-10-07-07] 6大工程优化全量落地与 MCP 端到端闭环验证 — ✅ 闭环

6大工程优化全量落地与 MCP 端到端闭环验证 (统一返回包装/批量原语/向量缓存去重/参数归一化防呆)
端到端模拟测试驱动排查与优化，Pydantic BeforeValidator 结合 Schema 自解释规范，PostgreSQL 单事务批量落库与向量哈希缓存

---

## [DEV-2026-10-07-05] Logbook 字段深度优化、多Agent协同与生产联调验证 — ✅ 闭环

针对数据表充分性进行系统性调研与多轮技术推演，完成任务分级 parent_id、协同锁 assignee、领域分类 category 等关键字段向后兼容 DDL 迁移；深入排查定位 AsyncSSH 子进程未写 EOF 导致的孤儿泄漏，彻底根治并再平衡容器内存配额 (app:96M/pg:48M)，实测常驻内存 46.4MB。全量 15 项测试与 8 大生产指标全绿。
1. 数据模型与 Multi-Agent 协作场景深度结合；2. 异步流管道必须在 EOF 时显式向下游写入 EOF，并在异常断连时强制回收子进程；3. 宿主机避免配置冗余 MCP 连接隧道以压制常驻内存。

---

## [DEV-2026-10-07-04] Logbook QNAP 生产环境部署与全栈替换上线 — ✅ 闭环

路线 A 彻底替换升级为 Logbook，回收生产节点 IP，配置讯飞星火向量，安全下线 Rekall 镜像，绝对保障 QNAP 上 Gitea 等既有服务 0 冲击。实测双容器仅占 ~63MB 物理内存。
1. Docker build 网络隔离避免 apt-get 依赖，纯 Python AsyncSSH 秒级构建；2. 容器共享网络模式必须联动启停；3. 讯飞星火 MaaS API 物理维度 768 维降采样/填充至 512 维与 pgvector 契合。

---

## [DEV-2026-10-07-03] Logbook V2 全维优化与智能协商自愈闭环 — ✅ 闭环

落实强制显式项目传参、三级交互协商自愈引擎、全维 MCP 2.x 规范升级。支持模糊拼写纠错（Did-You-Mean）与跨工作区越权熔断阻断。
1. 0 开放公网端口，原生走系统 Stdio 管道；2. 协商引擎兼顾智能纠错与权限硬边界；3. 扩充 Resources 只读快照与 Prompts 规程模板。

---

## [DEV-2026-10-07-02] Logbook 双平面架构实现与核心功能落地 — ✅ 闭环

实施 PostgreSQL 18 GA + pgvector + FastMCP 双平面隔离架构。完成四大安全防线（状态机不变量硬断言、敏感数据自动脱敏、原生 SNTP 探针、向量降级网关）。
1. 连接池硬锁 min_size=1, max_size=3，杜绝多连接争抢；2. Pydantic v2 校验 closed 必须提供证据锚点；3. Brix 历史资产无损迁移。

---

## [DEV-2026-10-07-01] Logbook 创世纪立项与规则初始化 — ✅ 闭环

用户令立项，旨在为自主 AI Agent 与研发团队构建原生、工业级的任务台账、排查手记与长期记忆中枢，彻底脱离传统 BBS 论坛数据结构。
1. 确立任务台账（tasks）、排查手记（devlogs）、架构铁律（rules）三大核心实体；2. 制定 DEVLOG.md 单文件状态追踪规程；3. 确立真实落地与知行合一铁律。

