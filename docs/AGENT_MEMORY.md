# Logbook 项目长期记忆（agy 会话蒸馏）

> 来源：agy CLI 在 `/home/yupeng/logbook` 工作区的 15 个会话（2026-10-07 ~ 2026-11-25），
> 经 `~/.gemini/antigravity-cli/conversation_summaries.db` 抽取结论段，
> 于 2026-12-03 对照当前代码与 `docs/DEVLOG.md` 复核后蒸馏。
>
> 使用约定：本文件是"经验记忆"，不是事实源。与当前代码、`docs/DEVLOG.md` 冲突时，以后两者为准。
> 生产地址一律使用占位符，遵守 AGENTS.md 第五节脱敏铁律。

---

## 一、项目现状快照（2026-12-03 核实）

- 版本：`0.9.0` 单用户模式（`pyproject.toml` 与 `src/logbook/__init__.py` 已对齐）
- 运行模型：单用户。RLS 已关闭，数据面以属主直连，`LOGBOOK_AGENT_ID` 只做审计标注
- 形态：Python MCP 服务端，QNAP 生产双容器；SSH Stdio（AsyncSSH，22 端口）+ HTTP SSE（8000）双通道
- MCP 工具：14 个核心正典原语（0.8.0 起由 46 个归一）
- 存储：PostgreSQL 18.6 + pgvector；`shared.datasets`（元数据）+ `shared.records`（强脊梁 + JSONB 软肋骨）双表底座
- 内存配额：`logbook-app` 512M、`logbook-postgres` 128M（`deploy/qnap/compose.yaml:17`、`:51`）

## 二、架构由来：为什么从 DEVLOG.md 走到数据库

agy 在 2026-10-07 逆向分析了 `bpfio/brix` 的单文件 `docs/DEVLOG.md`，归纳出四个致命痛点：

1. 多 Agent 并行都要改文件顶部的台账行，Git 合并冲突频繁；
2. 文档随研发线性膨胀（20KB+），每次开工通读消耗大量上下文；
3. Markdown 表格无强类型约束与状态机校验（状态拼错、缺 commit 也标 closed）；
4. 深层排障经验沉在纯文本里，无法语义检索复用。

这四点直接促成了 logbook 的领域模型：tasks / findings / waitings / batches / devlogs / rules；
0.6.0 又归一为 `shared.datasets` + `shared.records` 双表，旧表以视图兼容。

## 三、生产拓扑与容量模型

- 拓扑：QNAP TS-453D 宿主机（管理面 `<nas-host>`）承载两个容器；
  `logbook-app` 持有 macvlan 独立 IP `<logbook-ip>`，对外暴露 22（AsyncSSH）与 8000（SSE）；
  `logbook-postgres` 通过 `network_mode: "service:logbook-app"` 共享 app 的网络命名空间
  （`deploy/qnap/compose.yaml:45`）。
- 内存模型：SSH 服务端基座约 80~90MB；每来一个 MCP 客户端连接，
  `ssh_server.py` 用 `asyncio.create_subprocess_exec` 拉起一个 `python -m logbook.cli mcp` 子进程，
  各加载 FastMCP + Pydantic v2 + asyncpg + 向量客户端，单进程约 40~60MB。
  即 `总内存 ≈ 90MB + N × 50MB`，N 为并发会话数。
- postgres 128M 的由来：`maintenance_work_mem` 默认 64MB，autovacuum 与 HNSW 修剪随时可能申请，
  48M 配额下空载即占 70%，余量仅 14MB，故 2026-11-03 提升至 128M。

## 四、事故档案（按发生顺序）

### 4.1 2026-11-03：96M 配额 OOM，客户端表现为 `exit status 247`

- 现象：MCP 调用随机中断，客户端报 `unexpectedly closed: exit status 247`。
- 根因：容器 96M 硬配额触发内核 Cgroup OOM Killer，对 Python 子进程投递 `SIGKILL(9)`；
  AsyncSSH 把 `-9` 按无符号单字节回传：`256 - 9 = 247`。
- 处置：`logbook-app` 96M → 256M（DEVLOG 任务 `L-OPS-256`，commit `8f2cc37`）。

### 4.2 2026-11-03：postgres 48M 逼近上限

- 空载 33.8MiB / 48MiB（70.4%），`shared_buffers` 懒加载会自然爬坡，autovacuum 可瞬时申请 64MB。
- 处置：48M → 128M（`L-OPS-DB128`）。

### 4.3 2026-11-25：256M 仍被击穿，引发 netns 断裂与重启死循环

- 触发：9 个 Python 进程（1 主 + 8 会话子进程）RSS + Swap 合计超 400MB，击穿 256M。
- 连锁：`logbook-app` 被 OOM 杀死后由 Docker 自动拉起，获得新网络命名空间；
  `logbook-postgres` 已运行 9 天，仍留在旧 netns → 双容器网络断裂。
- 表现：app 启动时连 `127.0.0.1:5432` 迁移校验失败（`ConnectionRefusedError`），重试 60 次后退出，
  反复重启 31+ 次，22 端口始终未监听，所有 MCP 连接被拒绝。
- 处置：`compose.yaml` 512M（备份 `compose.yaml.bak_20261125_oom`）+
  `docker compose down && docker compose up -d` 强制对齐 netns；
  `compose.yaml.example` 同步 512M，保持 SSOT；commit `2aacf29`，检查点 `CHK-20261125-OOM-HEAL`。
- 铁律：**app 发生 OOM 重启后，必须双容器协同重建（down/up），只 `up -d` 或只重启 app 会留下 netns 脱节。**

### 4.4 2026-12-29：GIN pending list 清理超过超时预算，批量写入永久 180 秒超时

- 触发：`novel_corpus` 7785 条、约 25MB 正文入库后，`idx_records_text_trgm` 涨到 523MB、`idx_records_tsv` 322MB（表本体 37MB）。
- 表现：`records_bulk_upsert` 与 `record_upsert` 全部在 180.1 秒返回 `TIMEOUT 操作超时`；`record_stats` / `record_query` 亚秒正常。
- 根因：INSERT 命中 `gin_pending_list_limit=4MB` 触发 GIN pending list 清理，trgm 清理实测 270 秒 > `LOGBOOK_BULK_TIMEOUT=180`，语句被取消、清理随事务回滚，下一条 INSERT 再次触发，形成死循环。`pg_stat_activity` 显示 `active / IO / DataFileRead`，`pg_locks` 无未授予锁（不是锁等待）。
- 处置：手工 `SELECT gin_clean_pending_list('shared.idx_records_text_trgm')`（867 页 / 270 秒）、tsv（22 页 / 28 秒）、payload（75 页 / 0.78 秒），随后写入 1.2 秒恢复，补齐 2 条语料至 7787/7787。
- 代码侧：`LOGBOOK_BULK_TIMEOUT` 默认 180→600、`LOGBOOK_BULK_TOTAL_TIMEOUT` 300→900，新增 `logbook clean-gin` / `Database.clean_gin_pending_lists()`，bulk 超时错误带清理提示。
- 铁律：**大文本入库结束后先跑 `logbook clean-gin`。写卡先看 `pg_stat_activity.wait_event`：`IO/DataFileRead` 是索引维护，`Lock/*` 才是锁等待，两条排查路线完全不同。**

## 五、agy 踩过并纠正的误判（排障时先排除）

1. 22 端口由 AsyncSSH 应答不是入侵或故障，是容器设计；该容器本就不装 OpenSSH。
2. 裸 `ssh <logbook-ip> "echo ok"` 认证后立刻断开，是命令白名单（仅 `mcp` 与 `logbook <subcommand>`）在拦截，不是通道坏了。
3. 客户端"崩溃"未必是服务端问题：2026-11-25 一次实际是 CodeBuddy 上游模型 401，
   MCP 侧日志显示 `doConnect OK ... tools: 14`。先分层定位再下结论。
4. `exit status 247` 优先查 Cgroup OOM 与 dmesg，不要先怀疑网络。
5. 单次检索慢/超时，先看是否返回了巨型 `payload`（法规全文可达数百 KB），而不是先怀疑 pgvector 索引失效。

## 六、MCP 接口契约（以 v0.8.1 代码为准）

- `record_upsert`（`src/logbook/mcp_server.py:1418`）
  - 顶层只收强脊梁字段；业务属性必须放 `payload`，平铺到顶层会被 Pydantic `extra_forbidden` 拒绝。
  - `patch=True`（`:1432`）为局部合并，避免整份 payload 覆盖导致静默丢字段；缺省仍是全量覆盖。
  - 按 `id` 更新可省略 `doc_no`；新增必须提供 `doc_no`。
  - 写超时先回读：事务先提交，向量化在后，网络抖动时"报错但已落库"很常见。
- `record_query`（`:1599`）
  - 支持 `id` 标量或数组（`:1647`）；`payload_filter` 走 PostgreSQL `@>` 包含检索。
  - `order_by`（`:1617`）缺省 `id_desc`（`event_date DESC, id DESC`，最新在前），可传 `asc/id_asc` 正序追溯。
- `record_search`（`:1818`）
  - 768 维 HNSW 余弦召回，`min_score` 缺省 0.40；`status` 支持数组。
  - `search_mode`：`hybrid`（缺省：向量+全文等权 RRF；文号精确命中走独立通道权重 3.0；空格分隔的多关键词在候选池内按命中词占比加成，不做全库子串扫描）/`legacy`（向量优先、零命中才降级全文）/`semantic`/`fulltext`；响应回显 `search_mode` 与 `embedding_source`。
  - 精排默认关闭，`rerank=true` 显式启用（需 `RERANK_API_KEY`）；最终分为 `0.4*原分 + 0.6*精排分`，缺密钥或失败时保留原序并回显 `rerank=false`。
  - `aggregate_parent=true`：条款数据集按 `payload.parent_doc_no` 聚合到父法规，保留最高分片段并回显 `matched_chunks`/`chunk_doc_nos`；内部会先把候选池放大到 `limit*3`（上限 200）再截断。
  - 大文本数据集建议用 `fields` 投影，别把整段法规全文拉回客户端。
- 数据集字段契约不要猜：用 `dataset_manage(action="query", code=...)` 或资源 `logbook://schema/fields`。

## 七、代码级坑位（历史事故，已修复，改动时防回归）

| 坑位 | 机理 | 现状 |
|---|---|---|
| `record_search` 报 `42P18` | 向量召回 0 命中时 fallthrough 到降级分支，`params` 被重复追加，SQL 未引用 `$2` 导致 PG 无法推断类型 | 0.5.3 修复（`L-REC-FIX`），各分支独立构建参数 |
| 大单据导致 SSH 管道假死 | `StreamReader` 默认单行上限 64KB，超限抛 `ValueError: Chunk exceed the limit`，连接永久挂起 | 已显式 `limit=4MB`（`src/logbook/ssh_server.py:387`） |
| 查询 10s 超时 | `command_timeout` 硬编码 10s，taxbase 大 payload 回表易超时 | `LOGBOOK_COMMAND_TIMEOUT` 缺省 60s；批量写单语句另有 `LOGBOOK_BULK_TIMEOUT`（180s）。NAS 机械盘单条 UPDATE 实测 229ms（HNSW 维护），20s 会误杀批量 |
| 更新丢字段 | `payload = $11::jsonb` 全量覆盖 | 0.8.1 增 `patch=True` 浅合并 + 重新 Schema 校验 |
| 按 `id` 更新却必须带 `doc_no` | 读写字段不对称 | 0.8.1 解耦，按 id 更新可省略单号 |
| `extra_forbidden` 频发 | FastMCP 严格校验未声明参数（如给 `dataset_manage` 传 `project`） | 0.8.0 起为高频工具补宽容参数，仍应只传文档声明的字段 |
| 向量检索偶发"慢 100 倍" | asyncpg 预编译第 6 次执行后切通用计划，HNSW 退化为全表扫描（5,057 行 250ms→2.5ms） | 数据面连接初始化 `SET plan_cache_mode=force_custom_plan`（`db.py:_init_data_conn`） |
| 宽投影检索走全表扫描 | SELECT 带 `payload` 且 `LIMIT>=25` 时规划器改走 `Seq Scan`（390ms） | 融合通道事务内 `SET LOCAL enable_seqscan=off` + 锁 `hnsw.ef_search` |
| `hnsw.ef_search` 调大反而更慢 | 40→45 触发计划翻转，执行 14ms→300ms | 提升召回必须连同执行计划一起验证，勿只调参 |
| 全表扫描 / 大 DDL 拖垮生产库 | postgres 容器内存上限 128MB，shared_buffers 装不下 37MB 的 `shared.records`；全库子串扫描冷缓存 2–10 秒，加生成列触发的整表重写 + HNSW 重建直接被 OOM 杀掉（signal 9，崩溃恢复约 40 秒） | 检索热路径禁止全表扫描与在线重写；中文关键词改进放在已召回的 ≤100 条候选内做覆盖度加权；必须改 schema 时先在隔离库评估内存与锁 |
| 评测 recall 被"尺子"压低 | 聚合前按 5 条截断，同父多片挤占名额，recall@5 实际是 recall@2 | 候选池与展示位分离（`evaluation.py`），聚合后再截断 |
| MCP 长连接空闲后首调失败 | 客户端会话断开，服务端本身正常（stdout 为纯 JSON-RPC） | 改用短连接通道（`scripts/eval_remote.py`）或给 SSH 配 `ServerAliveInterval` |
| 部署前无法测新检索 | 缺生产密钥/未部署，本地算不出查询向量 | 用生产 Top800 真实得分 + 备份库向量最小二乘反解查询向量（留出验证 err≤0.01），本地复现检索做策略对比 |
| 数据集 Schema 形同虚设 | 0.9.1 及以前 `validate_payload_schema` 只在 `is_patch=True` 分支调用，纯新增写入绕过校验 | 0.9.2 已修复：`db.upsert_record` 新增/全量覆盖/patch 三路径统一校验；历史不合规行（如 463 条 sys_task 缺 task_id/title）在 patch 更新时会被拦截，需先补 payload（DEV-2026-12-04-10） |
| `min_score` 与全文分不同量纲 | 余弦阈值被套到 ts_rank 归一化分上（文号命中仅 ~0.17），默认 0.40 会把全文结果筛空；嵌入不可用时检索直接全空 | 已修（DEV-2026-12-03-23）：向量通道不可用或命中 fulltext 时豁免阈值，纯向量仍按余弦过滤 |
| 评测失败要能归因到数据 | 只看 `rank=None` 分不清"排序差"与"文档没向量/不存在/已取消" | `logbook eval` 现输出 expect_state 与四类失败：expect_missing / expect_no_vector / expect_cancelled / miss_out_of_pool / ranked_low |
| RLS 可见性判定挤掉全文索引 | 数据面带 `LOGBOOK_AGENT_ID` 时 `SET ROLE` 触发 RLS，策略逐行调用 `acl_project_visible`（内含 3 个子查询），规划器放弃 `idx_records_tsv` 改走全扫：16,330 行 47ms → 970ms 热 / 13s 冷。实测三种 GUC 白名单写法（`current_setting` / `= ANY(...)`）仍是 Seq Scan，只有不套 RLS 才回到 27ms | 0.8.9 冻结为二值模式：无任何项目挂组 = open，数据面不降权；有挂组 = restricted，保留原语义。挂组/摘组自动换池（`db.refresh_acl_mode`）。**不要在挂组的项目上做中文全文检索压测，先看 acl_mode** |
| 门禁探针"虚绿" | `check_search_plan.py` 空库走 SKIP，正常门禁里断言从未执行；且拿 `doc_no` 当查询词时，simple 分词把 `PLANPROBE-1` 拆成 `'planprobe' & '-1'`，2 万行下规划器选 Seq Scan（34ms）→ 误报 `gin_index=no` | 已修（DEV-2026-12-04-05）：探针改用与 `db._search_fused` 同形的 SQL；`--seed` 在隔离库播种 2 万行（生产量级）并在结束时清理；只读模式从真实记录取整行词元做高选择度查询；数据量不足直接失败。**门禁里的"通过"必须来自真实断言，SKIP 不算通过** |
| 文号前缀把索引拖成全扫 | `starts_with(doc_no, prefix||'#')` 写进相关子查询，每行执行一次（生产 SubPlan rows=16330），23,506 行 Seq Scan 733ms；默认排序规则的 btree 也不支持 LIKE 前缀 | 已修（DEV-2026-12-04-08）：SQL 改常量 `doc_no LIKE '父单号#%'`（Python 侧转义 `%/_/\`），迁移 23 建 `(project_id, doc_no text_pattern_ops)`；实测 `BitmapOr`，单查询 0.16ms，生产热态 830ms→17ms。**前缀匹配必须用 text_pattern_ops 索引 + 常量模式** |
| doctor 内存探针永远失败 | doctor 在 `logbook-app` 容器内执行，容器里没有 docker CLI，`docker stats` 永远拿不到输出 → 常亮黄灯 | 已修（DEV-2026-12-04-08）：`shutil.which('docker')` 判定，无 CLI 时明确输出"跳过（容器内无 docker CLI）"；要看内存去宿主执行 |
| 中文多关键词检索全表扫描 | `to_tsvector('simple', …)` 不切中文，整句是一个 lexeme，空格分隔关键词对 tsquery 基本零命中；补字面匹配只能 `payload ILIKE`，481MB 表 / 128MB 缓存实测 3 词 5.8 秒 | 0.9.3 已修（DEV-2026-12-04-13）：迁移 24 建表达式 GIN `idx_records_text_trgm`（`text`+`body` 两个 payload 键，95MB），`db.trgm_tokens()` 只收 >=3 字符关键词，`_search_fused` 新增 `trgm` 通道并入 RRF。实测 3 词 5.8s → 索引执行 234ms / 服务端检索 160ms。**pg_trgm 对 <3 字符的 LIKE 模式抽不出三元组，2 字词送进去反而退回全扫，必须过滤** |
| trgm 索引探针假红灯 | 连接 `search_path="$user", public`，`to_regclass('idx_records_text_trgm')` 返回 NULL | 用 schema 限定名 `shared.idx_records_text_trgm`；同理 `pg_relation_size()` 也要带 schema |
| postgres 内存上限 | 0.9.2 及以前 128M，trigram(95MB)+HNSW(85MB) 会互相挤掉缓存 | 0.9.3 起 256M（`compose.yaml` 与生产同步）；实测稳态 84MiB/256MiB |
| 中文整句/简称检索 | 用户说"税收征管法"，库里是"中华人民共和国税收征收管理法"，两者不共享前缀；正文引用该法的公告反而字面全中，字符重叠无法区分"法律本体"与"引用文件" | 0.9.4 已修（DEV-2026-12-04-16）：`db.law_name_variants()` 归一简称 → `title` 通道按 `doc_no` **前缀** 命中（复用 text_pattern_ops 索引，权重 2.5）。**字符 n-gram 覆盖度方案实测 recall 0.8846→0.7308，已否决删除，别再试**；`%名称%` 全表写法 520ms，必须用前缀 |
| GIN pending list 清理超过 bulk 超时 | 25MB 文本入库后 trgm GIN 523MB、tsv 322MB；INSERT 触发 pending list 清理 270s，超过 `LOGBOOK_BULK_TIMEOUT=180`，清理回滚、下一条 INSERT 再触发，写入永远 180s 超时；只读正常容易误判为锁 | 2026-12-29 已修：`logbook clean-gin`（`Database.clean_gin_pending_lists()`）主动清 pending list，bulk 超时默认 600s、总预算 900s；大文本批量入库后必须执行。**判断先看 `pg_stat_activity.wait_event`，不要只看有没有锁** |

## 八、工程纪律（agy 的稳定实践，建议沿用）

1. 先读 `docs/DEVLOG.md` 顶部，再动代码；方案先行，生产写操作先获批。
2. 收口三件套：DEVLOG 任务置 `closed` + commit + 验证证据；复杂事故另写 `docs/session_state_YYYY-MM-DD.md`。
3. 编排配置双写：`deploy/qnap/compose.yaml` 与 `.example` 必须同步，避免 SSOT 漂移。
4. 门禁：`bash scripts/gate.sh unit`（必要时 `full`），全绿才提交。
5. 版本号三处对齐：`pyproject.toml`、`src/logbook/__init__.py`、镜像 tag。
6. 对外文档与提交一律脱敏：真实内网地址替换为 RFC 5737 保留地址（`L-PUB-080` 做过全量清洗）。

## 九、已知口径漂移（改动前先核实）

- 向量维度：`AGENTS.md` 第二节写"512 维"，指的是旧 `devlogs` 表（`sql/01_init.sql:45`）；
  现行事实底座 `shared.records` 为 768 维（`src/logbook/db.py:1354`、`src/logbook/models.py:189`）。
  描述新表时用 768 维，勿沿用 512。
- 提交哈希：部分会话记录的 hash 与 DEVLOG 登记不完全一致（可能经过重写/合并），
  引用时以 `git log` 与 DEVLOG 为准。

## 十、开工会话索引（便于回读原始上下文）

全部位于 `~/.gemini/antigravity-cli/conversations/<id>.db`，摘要库为同目录 `conversation_summaries.db`。

| 日期 | 会话 | 主题与可复用价值 |
|---|---|---|
| 2026-10-07 | `3181e4ad` | brix DEVLOG 逆向 → logbook 数据模型设计（架构由来） |
| 2026-10-08 | `4def99d4` | L10 五线优化收口（去重、状态机、错误面） |
| 2026-10-08 | `393fa323` | 本机即 `cliserver`(hostname `xhub`)；agy 的 logbook MCP 配置与联通验证 |
| 2026-10-08 | `3824592d` | 远端 zcode 接入 logbook 的 stdio/SSH 配置范式 |
| 2026-10-10 | `ac8b1f41` | v0.3.0 信箱/租约（L13）落地状态 |
| 2026-10-19 | `46054218` | MCP 健康检查方法（rule_query/brief/task_query/devlog_search） |
| 2026-10-19 | `79100d68` | 0.5.0 上线前审查、gate 5/5、F-REL-01/02 |
| 2026-11-01 | `3898624d` | 容器停机排查范式（ping/ARP/SSH 三段定位） |
| 2026-11-03 | `94039356` | 96M OOM、exit 247 数学推导、三大误判纠正 |
| 2026-11-09 | `bc8ce5b5` | record_search 42P18、64KB 管道、10s 超时的根因穿透 |
| 2026-11-16 | `85d74247` | 读写不对称、payload 覆盖、doc_no 绑定的逐行核验 |
| 2026-11-25 | `f80fdb7b` | 256M OOM → netns 断裂 → 512M 修复全过程与 9 进程快照 |
| 2026-11-25 | `82d89179` | "MCP 又崩了"实为 CodeBuddy 401 的误判复盘 |
| 2026-10-19 | `4a74a18e` | agy 配额机制（与项目无关，可跳过） |
| 2026-10-19 | `22d9a442` | CodeBuddy 升级（与项目无关，可跳过） |

> 注：表中 15 条对应工作区 `file:///home/yupeng/logbook` 的全部 agy 会话；
> 最后两行为非项目主题，仅保留索引以备追溯。

---

## 十一、冻结边界（2026-12-03 定谳）

设计目标：简单、可靠、高效。以下能力不再演进，只保留兼容。

| 模块 | 状态 | 理由与边界 |
|---|---|---|
| 信箱（工具 + 3 个 resources + db 层） | **已删除** | 0.9.0 移除；表与历史数据保留 |
| 租约（工具 + resource + db 层） | **已删除** | 0.9.0 移除；并发隔离改用 git 分支/worktree |
| 群组 `group_manage`（9 个动作） | **已下线** | 0.9.0 移除工具；groups / project_groups / principal_groups 表与数据保留 |
| 行级安全 RLS | **已关闭** | 迁移 21 `DISABLE ROW LEVEL SECURITY`；策略定义保留，可逆（见迁移内注释） |
| 多用户账户 / PG 角色降权 | **已移除** | 不再 SET ROLE、不再启动期建角色；单用户下无收益且会挤掉 GIN 索引 |
| `search_mode` | 收敛 | 只推荐 `hybrid` / `fulltext`；`legacy`/`semantic`/`vector`/`keyword`/`auto` 为冻结兼容态 |
| `public_safe` | 保留 | 用户明确要求：`sys_devlog` 中标记 public_safe 的记录跨项目可读 |
| 历史表 `_legacy_*` | **已归档** | 迁移 22 迁入 `archive_<schema>` 归档区（109 张），数据零删除 |
| 探针数据 | 标记取消 | `probe` 项目 22 行置为 `cancelled`，检索默认排除，不删除 |

冻结不等于删除：表、数据、API 全部保留，只是不再新增能力。任何解冻都需要单独评审，并重跑
`scripts/check_search_plan.py` 与金标评测。
