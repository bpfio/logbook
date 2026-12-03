# Logbook 项目智能体开发准则与治理正典 (AGENTS.md)

> 本文件是 `bpfio/logbook` 项目所有参与开发与维护的 AI Agent 与开发者的单一事实源（SSOT）。
> 任何代码变更、接口设计与任务推进均须无条件遵守本正典约束。

---

## 一、 项目核心哲学与边界约束

1. **专注工业级研发正典，彻底拒绝 BBS/社交负累**：
   - 本项目唯一服务于：**任务台账（Task Ledger）**、**根因手记（Root Cause DevLog）**、**架构铁律（SSOT Rules）** 与 **Agent 长期记忆（Semantic Memory）**；
   - 严禁引入任何论坛概念：0 板块划分、0 帖子点赞（Upvotes）、0 盖楼回帖（Comments）、0 热度算法（Hot score）、0 聊天室；
2. **轻量极速，低内存底线**：
   - 生产宿主机目标为家庭 NAS（QNAP / 嵌入式 Linux）及边缘云服务器（2C2G 规格）；
   - 严格评估依赖与线程模型，进程常驻内存严格压制在 100MB 级别，禁止引入派生数百线程或预分配数百兆内存池的重量级黑盒动态库；
3. **真实落地与知行合一**：
   - 宣称支持的技术栈（PostgreSQL 17 + pgvector + 讯飞星火向量 API），必须在代码、配置与物理运行态中 100% 真实执行，严禁在文档中过度包装或虚标。

---

## 二、 核心领域模型（DDD Domain Entities）

系统物理存储与接口仅围绕以下三大正典实体构建：

### 1. 任务台账 (`tasks`)
* **核心职责**：管理工程生命周期中所有批次、需求、修复任务的状态机。
* **状态集规范**：
  * `planned`（已规划）
  * `running`（进行中）
  * `blocked`（阻塞：等待用户裁决或外部依赖）
  * `closed`（已办结并提交证据）
  * `wontfix`（经评估不修复并备案）
* **优先级划分**：`P0`（紧急故障/阻塞主线）、`P1`（严重缺陷/核心功能）、`P2`（中度问题/体验演练）、`P3`（轻微优化/文档注记）。
* **证据锚点**：每个 `closed` 状态任务必须提供对应的 `commit_hash`、`proof_link`（验证报告指针）。

### 2. 排查手记 (`devlogs`)
* **核心职责**：沉淀研发过程中的深度根因分析与复盘总结，作为跨 Agent 长期记忆。
* **结构化四要素（必填）**：
  * **故障现象（Problem）**：具体错误日志、复现路径与环境参数；
  * **根因定位（Root Cause）**：机理分析，穿透至代码行或系统内核；
  * **解决方案（Solution）**：明确修复逻辑与架构变更；
  * **验证证据（Evidence）**：复现与修复后的实测比对输出。
* **向量化检索**：自动调用嵌入模型生成 512 维向量，写入 pgvector 索引支持语义混合检索。

### 3. 架构铁律 (`rules`)
* **核心职责**：团队与跨项目通用工程红线与最佳实践。
* **标准要素**：
  * 规则标题、一句话核心原则（Summary）；
  * 错误示范（Bad Practice / Anti-Pattern）；
  * 正确做法（Good Practice / Best Practice）；
  * 执行细则与边界红线（Constraints）。

---

## 三、 开发前调研与防重复造轮子铁律

1. **调研先行**：开发任何功能前，必须全面调研现有成熟方案，严禁自造轮子；
2. **对抗成本评估**：技术选型时不仅评估优点，还要评估“我们要对抗该工具的什么默认行为与代价”；
3. **分层清晰**：对外 API 声明式强校验（Pydantic v2），内层数据流高效序列化。

---

## 四、 接口与通信规范

1. **Agent 优先（MCP Native）**：
   * 原生提供 Stdio / SSH JSON-RPC 2.0 MCP 接口；
   * 工具命名清晰自解释：`task_upsert`, `task_query`, `devlog_record`, `devlog_search`, `rule_query`；
   * 单次工具调用开销压制在 10ms 级别，支持批处理与多工具链式调用。
2. **人类终端（CLI & Web）**：
   * 提供低噪音、极简 ANSI 表格与终端高亮工具；
   * Web 界面以只读 Dashboard 和 Markdown 原生 HTML 直出为主，零高动态复杂前端框架包袱。

---

## 五、 数据安全与脱敏铁律

1. **零生产真实地址**：任何对外提交的代码、文档、示例或测试用例中，严禁出现真实公网 IP 或私有敏感域名；
2. **统一占位符规范**：统一使用 RFC 5737 文档专用保留 IP（`192.0.2.x`）、`127.0.0.1`、`<server-ip>` 或 `example.com`；
3. **凭据零入库**：密码、私钥、API Key 严格通过环境变量加载，禁止提交到 Git 仓库。

---

## 六、 任务台账与日志纪律（DEVLOG 纪律）

1. **开工必读**：每次批次或任务开工前，必须通读 `docs/DEVLOG.md` 了解当前所有未结任务与最新状态；
2. **动态维护**：开工时标记为 `running`，办结时必须附带提交 commit hash 和验证证据，不可遗漏；
3. **最新在前**：`docs/DEVLOG.md` 永远保持最新批次在顶部。

---

## 七、 项目长期记忆（agy 会话蒸馏）

完整档案见 [docs/AGENT_MEMORY.md](docs/AGENT_MEMORY.md)（事故机理、接口契约、代码坑位、会话索引）。开工时除 DEVLOG 外，建议先扫一遍"事故档案"与"MCP 接口契约"两节。以下为最高频的红线要点：

1. **生产拓扑**：QNAP 双容器，`logbook-app`（512M，AsyncSSH 22 + SSE 8000）与 `logbook-postgres`（128M）；postgres 通过 `network_mode: "service:logbook-app"` 共享 app 网络命名空间。
2. **内存模型**：约 90MB 基座 + 每并发 MCP 会话 40~60MB。app 发生 OOM 重启后，必须 `docker compose down && docker compose up -d` 对齐 netns，只重启 app 会让 postgres 留在旧 netns，引发 5432 拒绝连接与无限重启。
3. **故障语义**：客户端 `exit status 247` = 子进程被 `SIGKILL(9)`（`256 - 9`），先查 Cgroup OOM 与 dmesg；22 端口本为 AsyncSSH，裸 shell 被白名单断开属设计；客户端报错也要排除上游模型 401 等非 MCP 因素。
4. **写入契约**：`record_upsert` 顶层只收强脊梁字段，业务字段必须进 `payload`；局部更新用 `patch=True`；按 `id` 更新可省略 `doc_no`，新增必填；未声明参数会触发 FastMCP `extra_forbidden`。写超时先回读再重试（事务先提交，向量化在后）。
5. **向量维度**：现行 `shared.records` 为 768 维；本文件第二节"512 维"仅指旧 `devlogs` 表，描述新表时勿沿用。
