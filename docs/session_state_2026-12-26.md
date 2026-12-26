# 会话状态归档 — 2026-12-26（0.9.5 Streamable HTTP、安全加固与生产验收）

> 归档时点：2026-12-26，功能与部署记录提交至 `a1de443`，本状态文件随下一次 docs 提交入库。
> 生产：`logbook:0.9.5` + `pgvector/pgvector:pg18`，`schema_migrations=24`。

---

## 一、本轮结论

- 增加了官方 MCP SDK Streamable HTTP 入口，默认路径 `/mcp`，旧版 `/sse` 继续保留。
- SSH 口令认证永久关闭，只保留公钥认证。
- 单条事实写入改为事务内 advisory lock 串行化，修复并发唯一键竞争和 `parent_id` 身份误判。
- Payload Schema 校验改为失败关闭，覆盖批量数据库入口，缓存增加 5 秒跨进程 TTL。
- 清理 3 处已删除 `batch_upsert` 的无效提示。
- 精排曾按用户要求改为默认开启，随后用生产数据复测确认负收益，最终恢复默认关闭。
- 版本号升至 `0.9.5`，已部署生产并完成验收。
- 用户对项目的核心期望明确为：**不追求最先进，优先保证可靠、可预测、可恢复、可验证。**

---

## 二、提交链

| commit | 内容 |
|---|---|
| `d023768` | Streamable HTTP `/mcp`、SSH 口令关闭、原子 upsert、Schema fail-closed、精排默认调整 |
| `246bf45` | 恢复精排默认关闭；补齐 `record_search.channels` 五通道工具描述 |
| `df38d79` | 版本号与 CHANGELOG 升至 `0.9.5` |
| `a1de443` | 记录 0.9.5 生产部署与验收结果 |

---

## 三、代码变更摘要

### 1. Streamable HTTP

- 使用锁定依赖 `mcp 2.3.0` 的 `streamable_http_app()`，默认注册 `/mcp`。
- `/sse`、`/rpc`、`/health` 等旧入口保留，与新端点共享同一 HTTP 服务。
- `/health` 返回 `mcp_endpoint` 与 `transports=["streamable-http","sse"]`。
- 路径可由 `LOGBOOK_STREAMABLE_HTTP_PATH` 修改。

### 2. SSH 安全

- `password_auth_enabled()`、`password_auth_supported()` 恒为 `False`。
- `validate_password()` 对所有输入返回拒绝。
- 遗留 `SSH_ENABLE_PASSWORD_AUTH`、`SSH_PASSWORD` 即使存在也不生效。
- 缺少有效公钥时服务启动失败。

### 3. 写入一致性

- `db.upsert_record` 在事务中获取 `pg_advisory_xact_lock`，串行化同一事实键的并发写。
- 单号身份只由 `(project_id, dataset_code, doc_no)` 决定，`parent_id` 只作为更新字段。
- 单条与批量数据库入口都执行 Schema 校验。
- Schema 读取异常、非法 JSON、非对象 Schema 均拒绝写入。
- Schema 缓存默认 TTL 5 秒，使不同 MCP 进程可感知数据集更新。

### 4. MCP 工具面

工具数与名称不因 Streamable HTTP 改变，仍为 9 个：

```text
dataset_manage
export_markdown
logbook_brief
project_manage
record_query
record_search
record_stats
record_upsert
records_bulk_upsert
```

`record_search.rerank` 默认值为 `false`，工具描述已补齐 `vector/fulltext/exact/trgm/title` 五通道。

---

## 四、生产部署

### 构建与切换

- NAS 无法访问外网，标准 Dockerfile 拉取 `ghcr.io` 失败。
- 使用现有 `logbook:0.9.4` 作为离线基础镜像，保留原依赖，仅覆盖 0.9.5 的 `src/`、`sql/`、向量补齐脚本和金标文件。
- 构建得到 `logbook:0.9.5`，镜像 ID `e4eb90bbd62c`。
- 切换前创建数据库与 Compose 备份，执行 `compose down/up` 同时重建 app 与 PostgreSQL。
- 无数据库迁移和数据结构变化。

### 备份

- `backups/logbook_pre_0.9.5_20261226_1255.dump`，约 83MB，文件头 `PGDMP` 校验通过。
- `compose.yaml.bak_095`。
- 旧镜像 `logbook:0.9.4` 及更早版本保留。

### 回滚

恢复 `compose.yaml.bak_095`，或把镜像改回 `logbook:0.9.4`，执行：

```bash
docker compose down
docker compose up -d
```

本次无迁移，不需要数据库回滚。PG 备份仍作为兜底。

---

## 五、生产验收结果

| 项目 | 实测 |
|---|---|
| 应用镜像 | `logbook:0.9.5`，running，restarts=0 |
| PostgreSQL | `pgvector/pgvector:pg18`，running，restarts=0 |
| 应用版本 | `0.9.5` |
| 迁移 | 24，启动日志 `adopted=[] applied=[]` |
| 数据 | 23,724 条记录，36 个项目，部署前后不变 |
| 应用内存 | 89.51 / 512 MiB |
| PostgreSQL 内存 | 196.9 / 256 MiB（76.9%） |
| `/health` | version=0.9.5，`mcp_endpoint=/mcp`，两种 transport |
| MCP Streamable HTTP | 官方 `mcp.Client` 成功列出 9 工具并调用 `record_search` |
| 工具 Schema | `record_search.rerank.default=false` |
| 真实查询 | “税收征管法对滞纳金怎么规定”首条命中《中华人民共和国税收征收管理法》 |
| SSH | `password_auth=False` |
| doctor | 时钟、PostgreSQL、RLS、索引、向量完整性、嵌入链路均通过 |
| 检索计划 | `gin_index=yes docno_index=yes trgm_index=yes`，PASS |
| 金标 | `recall@5=0.9231`，`MRR@5=0.6949`，`rerank=false` |
| 部署后日志 | 抽查窗口内无 error、traceback、critical、OOM |

doctor 中唯一提示为 `LOGBOOK_AGENT_ID` 未设置，属于当前运行形态的预期提示。

---

## 六、rerank 评估与设计诊断

### 实测结论

生产配置包含精排密钥，API 可用。相同 26 题金标对比：

| 模式 | recall@5 | MRR@5 |
|---|---:|---:|
| 不启用精排 | 0.9231 | 0.6949 |
| 启用精排（早期实测） | 0.8462 | 0.6231 |
| 启用精排（后续诊断复跑） | 0.8846 | 0.6244 |

关闭精排结果稳定优于当前启用方式。两次启用结果存在波动，说明线上精排输出或版本稳定性也需要单独观察。

### 逐题诊断

精排改变 10/26 道题：

- 改善：第 2、19、22、26 题。
- 回退：第 7、8、9、12、16、18 题。

第 7 题“增值税期末留抵退税需要满足什么条件”：

- 正确答案《财政部 税务总局公告2025年第7号》原始排名第 1。
- 送给精排的正确答案文本只有 75 字，且从句子中间截断。
- 竞争文档《财政部 税务总局公告2022年第14号》文本有 224 字，结构完整。
- 精排给正确答案 0.748，给竞争文档 0.941，正确答案降至第 15。
- 只读原型验证把顺序改为“先对 88 个条款片段精排，再按父法规聚合”后，正确答案恢复第 1。

### 已识别的设计问题

1. 当前在父单聚合后只拿一个片段做精排，丢失其他命中条款和完整上下文。
2. 混合检索按 `rank_score` 排序，精排融合却使用原始 `score`，两套分值基准不一致。
3. 精排输入缺少法规标题、年份、有效状态，无法延续时效/效力领域规则。
4. 当前 0.4/0.6 权重可能过高，但不能仅靠调权重修复上下文缺失。

### 当前决策

- 精排默认关闭，生产正常路径不调用 rerank API。
- 以后若重新评估，应先实现“片段级精排后聚合”，补充元数据，并用金标证明不低于 `0.9231 / 0.6949`。
- 在此之前不调整算法、不扩大依赖。

---

## 七、可靠性现状与未决事项

### 当前可靠性基础

- 五通道检索以确定性 RRF 和领域规则为核心。
- 精排默认关闭，普通查询不依赖精排服务。
- 嵌入失败有全文/文号/标题/trgm 降级。
- 写入有事务、advisory lock、Schema fail-closed。
- 有 doctor、检索计划、金标、备份与回滚手册。

### 未决事项

1. 当前开发环境无 PostgreSQL/Docker，新增的数据库集成测试并未在本地完整实跑。下一次发布前应在完整门禁环境执行 `gate.sh full`。
2. 生产仍保留 `RERANK_API_KEY`、`RERANK_ENDPOINT`、`RERANK_MODEL`。默认不会调用，但显式 `rerank=true` 仍会访问外部服务。若要求彻底断开，应从生产配置移除这些键。
3. 语义检索仍依赖外部 768 维嵌入 API。关闭精排不等于完全零外部依赖。
4. `/mcp` 与 `/sse`、`/rpc` 没有内置认证，必须限制在可信网络或认证代理之后。
5. PostgreSQL 内存约 196.9/256 MiB。若持续上升接近 230 MiB，需要把限额提升到 384M。
6. 0.9.5 上线后只完成短时验收，仍需观察长时间重启计数、OOM 与内存曲线。
7. 部署前旧 SSE 日志曾出现 Starlette ASGI `response already completed` 错误，部署后短时日志干净。该历史问题是否彻底消失仍需观察。

---

## 八、恢复工作入口

```bash
# 本地仓库
cd /home/yupeng/dev/logbook
git log --oneline -8

# 本地非集成测试
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m pytest -q -m "not integration"

# 生产只读检查（宿主机使用实际部署路径）
docker ps --filter name=logbook
docker exec logbook-app python -m logbook.cli doctor
docker exec logbook-app python /tmp/check_search_plan.py --min-rows 5000
docker exec logbook-app python -m logbook.cli eval \
  --project taxbase --dataset tax_regulation_article \
  --aggregate-parent --json
```

`/mcp` 连接地址：

```text
http://<logbook-ip>:8000/mcp
```

---

## 九、交接结论

0.9.5 已稳定完成部署与验收，核心检索可靠性在当前数据上保持原有水平。Streamable HTTP 已可用于 Codex 0.180.0，旧 SSE 仍兼容。安全与写入一致性缺陷已收口。精排保持默认关闭，后续只在可靠性导向下、并且有金标正向证据时再考虑重新设计。
