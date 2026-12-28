# Logbook

> **Agent-Native 工业级研发任务台账、根因排查手记与长期记忆中枢**  
> *Industrial-grade Engineering Task Ledger, Root Cause DevLog, and Agent-Native Knowledge Engine.*

---

## 💡 为什么需要 Logbook？

在由人类工程师与多个自主 AI Agent（如 Claude, Cursor, Antigravity）深度协作的现代研发团队中，现有的记录与协同工具有着明显的结构性缺陷：

1. **传统项目管理工具（Jira / GitHub Issues / 飞书项目）**：
   - 过于沉重且偏向人类 GUI 点击交互；
   - 缺乏针对代码底层排查的“故障四要素”强类型约束；
   - Agent 自动化集成开销大，网络通信包袱重。
2. **本地单文件日志（`DEVLOG.md`）**：
   - 多 Agent 并发执行批次任务时极易引发 **Git Merge Conflict**；
   - 随着项目演进，平面文本体积迅速膨胀，Agent 每次通读消耗数千 Context Token；
   - 无法对历史复杂的深层排查经验进行跨项目、毫秒级语义向量检索。
3. **传统社区与论坛系统（BBS / Wiki）**：
   - 领域模型严重错位：充斥着点赞（Upvotes）、盖楼（Comments）、热度算法和聊天室等娱乐冗余；
   - 无法满足结构化 SQL 查询（如：*“列出当前处于 blocked 状态的所有 P1 缺陷”*）。

**Logbook 为解决上述根本痛点而生：彻底剔除一切社区社交负累，以纯粹的“任务状态机 + 根因四要素 + 架构铁律 + 向量混合召回”重塑研发正典。**

---

## 🏛 核心架构与项目分区 (Single-User, Project-Scoped)

```
                            ┌────────────────────────────────────────┐
                            │  AI Agent (Cursor / Claude / agy)      │
                            │  & 研发工程师 (CLI / SSH / FastMCP)     │
                            └───────────────────┬────────────────────┘
                                                │ (MCP 2.x / JSON-RPC 2.0)
     ┌──────────────────────────────────────────┴──────────────────────────────────────────┐
     │                             Logbook 研发中枢三大正典                                 │
     ├─────────────────────────┬──────────────────────────┬────────────────────────────────┤
     │   1. 任务台账 (tasks)    │   2. 排查手记 (devlogs)   │   3. 工程铁律 (rules)          │
     ├─────────────────────────┼──────────────────────────┼────────────────────────────────┤
     │ · 任务编号 (F14/W12)    │ · 归属任务 (task_id)      │ · 规则名称 (SSOT)              │
     │ · 状态机 (planned~closed)│ · 故障现象 (problem)     │ · 核心原则 (summary)           │
     │ · 优先级 (P0~P3)        │ · 根因定位 (root_cause)  │ · 错误示范 (bad_practice)      │
     │ · 关联批次 (batch_id)    │ · 解决方案 (solution)    │ · 正确做法 (good_practice)     │
     │ · Commit 证据指针       │ · 768 维向量 (pgvector)  │ · 边界约束 (constraints)       │
     └─────────────────────────┴──────────────────────────┴────────────────────────────────┘
                                                │
                ┌───────────────────────────────┴───────────────────────────────┐
                │             单用户底座 (PostgreSQL 18.6 GA + pgvector)          │
                ├───────────────────────────────┬───────────────────────────────┤
                │        共享事实面 (shared)     │      项目模式 (proj_{name})    │
                ├───────────────────────────────┼───────────────────────────────┤
                │ · shared.records (通用事实表)  │ · tasks/devlogs 等兼容视图     │
                │ · shared.projects (注册中心)   │ · 按 project_id 过滤           │
                │ · HNSW 768 维 + tsvector 索引  │ · 无独立数据副本               │
                └───────────────────────────────┴───────────────────────────────┘
```

### 1. 任务台账 (`tasks`)
* **状态机流转**：`planned`（计划）→ `running`（进行中）→ `blocked`（阻塞待决）→ `closed`（已办结）/ `wontfix`；
* **证据锚定**：办结状态强制要求提交 `commit_hash` 或 `proof_link` 证据指针；
* **耗时审计**：自动基于高精度授时计算任务耗时 `duration_seconds`。

### 2. 排查手记 (`devlogs`)
* **根因四要素**：严格要求录入“故障现象 (Problem)”、“根因剖析 (Root Cause)”、“修复方案 (Solution)”、“验证证据 (Evidence)”；
* **语义长期记忆**：768 维语义向量 + 全文倒排双索引（pgvector + tsvector），支持向量/全文/融合（hybrid）三种召回模式。

### 3. 工程铁律 (`rules`)
* **单一事实源 (SSOT)**：统一定义反面模式（Bad Practice）与最佳实践（Good Practice），开工前自动对齐。

---

## 🛡 工业级多项目隔离与交互协商引擎

### 1. 强制显式项目传参 (Mandatory Project Argument)
所有 MCP 工具调用均将 `project: str` 作为**第一必填参数**，坚决消灭单项目默认回退或 Agent 隐式脑补。

### 2. 三级交互协商自愈引擎 (Interactive Negotiation Engine)
当 Agent 或工程师意外输入拼写错误的项目名（例如将 `brix` 错敲为 `briz`）时：
1. **即时模糊计算**：系统通过 `difflib` 计算 Levenshtein 相似度并提取相似合法项目候选集 `['brix']`；
2. **物理工作区感知**：探测当前运行目录的 git remote URL / 工作区根路径；
3. **结构化协商响应**：通过 MCP 2.x `isError=True` 返回结构化协商报错与修复指导，驱动 Agent 0 人工干预自愈纠正：
   ```json
   {
     "status": "negotiation_required",
     "error": "Project 'briz' not found.",
     "suggestions": ["brix"],
     "workspace_hint": "Detected workspace matches existing project 'brix'. Did you mean 'brix'?",
     "action": "Please re-call the tool with the correct project name."
   }
   ```
4. **越权阻断防护**：若 Agent 试图跨物理工作区篡改非所属项目数据，坚决抛出 `PermissionError` 终止执行。

### 3. 隐私脱敏与授时同步保底
* **脱敏保底**：内置 `Sanitizer` 自动拦截公网 IP 与私网 IPv4/IPv6，统一转换为 RFC 5737 (`192.0.2.x`) 与 RFC 3849 (`2001:db8::x`) 保留地址，自动擦除 Bearer / API Token；
* **高精度授时**：内置 SNTP 客户端与北京时间（UTC+8）自动校准，防止分布式 Agent 时钟漂移。

---

## 🚀 MCP 2.x 全维原语支持 (9 个核心正典工具)

Logbook 原生实现全套 MCP 2.x 规范，彻底摒弃过度工程化，全面收敛至 9 个高内聚核心正典原语。
0.9.0 起为**单用户模式**：行级安全关闭，身份只做审计标注，不再有角色与群组权限层。

### 1. 通用事实表操作原语 (Universal Fact Engine)
* `record_upsert(project, dataset_code, doc_no, payload, with_embedding=False, ...)`：原子登记/更新业务事实单据（数据集 JSON Schema 契约：必填字段与类型约束）；需要同步向量时显式开启，失败不会伪装成完整成功
* `records_bulk_upsert(project, records, with_embedding=False, strict_embedding=False)`：单事务批量写入（复合键 `(dataset_code, doc_no)` 幂等更新）；默认建议先快速入库再离线补向量，同步模式使用受限并发并回显 stages、失败原因与完整性状态
* `record_query(project, dataset_code, status, doc_no, ...)`：结构化多维事实查询（支持状态数组、时间范围、金额范围与字段投影）
* `record_search(project, query, dataset_code, limit, min_score, search_mode, rerank, aggregate_parent)`：768 维向量 + 全文双通道检索；`search_mode` 缺省为 `hybrid`（RRF 融合；文号精确命中单独加权至首位，空格分隔的关键词走子串 OR），可选 `legacy`（向量优先）/`semantic`/`fulltext`；`rerank` 缺省关闭，传 `true` 可启用，未配置 `RERANK_API_KEY` 或调用失败时保留原序并回显 `rerank=false`；`aggregate_parent=true` 时条款结果按父法规聚合（保留最高分片段并回显命中片数）；响应回显 `search_mode`、`embedding_source`、`rerank`、`aggregated`
* `record_stats(project, dataset_code, status, ...)`：单表直查条件聚合统计（总数、总金额、状态分布等，时延 ~3ms）

大数据写入、向量补齐、结构化日志和隔离压测的升级说明见
[docs/BULK_WRITE_UPGRADE_2026-12-28.md](docs/BULK_WRITE_UPGRADE_2026-12-28.md)。

### 2. 元数据字典与项目治理
* `dataset_manage(action, dataset_code, name, schema, ...)`：业务数据集元数据与 JSON Schema 契约治理 (`register`, `update_schema`, `list`)
* `project_manage(action, repo, title, description, ...)`：项目租户全生命周期管理 (`init`, `update`, `list`, `query`)

> 群组/RBAC、信箱、文件租约能力已于 0.9.0 全部下线（工具移除，表与历史数据保留）；
> 单用户下身份仅用于审计归属，并发协作改用 git 分支或独立 worktree。

### 3. 全局概览与正典导出
* `logbook_brief(project)`：一次调用返回全项目 open tasks/findings/waitings + running 批次 + 最近 devlog 标题的 brief digest，单包严格 ≤2K token
* `export_markdown(project, output_path)`：双向无损将事实数据导出为 100% 格式对齐的 DEVLOG.md（带路径白名单安全隔离）

### 5. 上下文 Resources (只读 URI)
* `logbook://{project}/tasks/active`：该项目当前活跃/进行中任务
* `logbook://{project}/waitings/open`：该项目当前待决/阻塞项
* `logbook://rules/engineering`：全团队工程铁律单一事实源

### 6. 规程 Prompts (模板指令)
* `/start_batch`：开工前通读任务台账与阻塞项的标准指导模板
* `/record_devlog`：规范化填写排查手记四要素的辅助模板

---

## 💻 极简研发 CLI

```bash
# 1. 运行系统环境自检 (DB 连接、时区、NTP 漂移、Docker 内存限制)
logbook doctor

# 2. 查阅指定项目任务看板
logbook status brix

# 3. 查阅指定任务详情
logbook show brix F14

# 4. 双向无损转换: 从 Markdown 导入到 Logbook 数据库
logbook import brix docs/DEVLOG.md

# 5. 双向无损转换: 从 Logbook 数据库导出为 Markdown
logbook export brix docs/DEVLOG_EXPORT.md

# 6. 启动 FastMCP 服务 (Stdio 管道)
logbook mcp

# 7. 金标检索评测 (候选池 → 父单聚合 → recall/MRR)
logbook eval --dataset tax_regulation --candidates 50
logbook eval --dataset tax_regulation_article --aggregate-parent --search-mode hybrid
```

---

## ⚡ 极速启动与配置

### 1. 一键启动全栈服务 (Docker Compose)

只需一行命令即可在本地或云服务器启动轻量 PostgreSQL 18 底座与 Logbook App 服务：

```bash
docker compose up -d
```
> 实测全栈常驻物理内存仅 ~100MB（App ~40MB + DB ~60MB），针对 2C2G 边缘云及家庭 NAS 深度优化。
> 
> * 嵌入式 NAS（QNAP / 群晖）生产编排模板见 [`deploy/qnap/compose.yaml.example`](./deploy/qnap/compose.yaml.example)。

### 2. 配置 MCP 客户端 (以 Claude Desktop / Cursor / Antigravity 为例)

#### 方式 A：Stdio 本地直连 (开发测试首选)
在客户端配置文件（如 `claude_desktop_config.json` 或 `mcp_config.json`）中写入：
```json
{
  "mcpServers": {
    "logbook": {
      "command": "uv",
      "args": ["--directory", "/path/to/logbook", "run", "python", "-m", "logbook.cli", "mcp"],
      "env": {
        "DATABASE_URL": "postgresql://logbook:logbook_dev_secret@127.0.0.1:5432/logbook",
        "APP_ENV": "production"
      }
    }
  }
}
```

#### 方式 B：SSH 安全远程管道 (多 Agent 协同 / 生产首选)
跨主机、容器或多开发节点可通过 SSH 原生隧道安全接入，天然自带调用端 IP 溯源审计：
```json
{
  "mcpServers": {
    "logbook": {
      "command": "ssh",
      "args": ["-o", "BatchMode=yes", "sysadmin@<your-server-ip>", "mcp"]
    }
  }
}
```

#### 方式 C：Streamable HTTP 与旧版 SSE 监听
HTTP 服务默认关闭并仅监听回环地址。设置 `LOGBOOK_ENABLE_SSE=1` 后，同一端口同时提供
Streamable HTTP 与旧版 SSE 两种传输：
* Streamable HTTP 端点：`http://<your-server-ip>:8000/mcp` (默认路径，可用 `LOGBOOK_STREAMABLE_HTTP_PATH` 修改)
* 旧版 SSE 端点：`http://<your-server-ip>:8000/sse`
* 探针端点：`http://<your-server-ip>:8000/health`

Codex 0.180.0 等仅支持 Streamable HTTP 的客户端应直接配置 `http://<your-server-ip>:8000/mcp`。
HTTP 入口本身不带认证，远程暴露时必须置于可信网络、反向代理认证或 TLS 访问控制之后。

### 3. 向量嵌入模型配置 (真向量优先, 失败显式降级)

Logbook 原生支持 768 维语义向量，嵌入通道优先级如下：
1. **OpenAI / Ollama / 本地兼容接口**：配置 `EMBEDDING_API_URL` 与 `EMBEDDING_API_KEY`；
2. **讯飞星火 MaaS 接口**：配置 `SPARK_API_KEY`（国内无代理极速直连）。

**降级语义（重要）**：嵌入失败时不会伪造向量。检索自动退回全文通道，并在响应中回显
`embedding_source`（如 `none`）与 `search_mode`（如 `fulltext_fallback`），调用方可判断是否真做了语义检索。
内置的确定性哈希"伪向量"默认**禁用**，仅在离线测试时显式设置 `LOGBOOK_ALLOW_PSEUDO_VECTOR=1` 才启用，
且不会写入索引参与线上召回。`logbook doctor` 提供嵌入探针，直接显示当前 source、维度与耗时。

---

## 📄 研发正典纪律

本项目严格执行 [`AGENTS.md`](./AGENTS.md) 与 [`docs/DEVLOG.md`](./docs/DEVLOG.md) 中规定的研发正典纪律。所有 Agent 开工前必须先行通读台账。

---

## 📜 许可证

[Apache-2.0 License](./LICENSE)
