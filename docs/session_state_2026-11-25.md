# 会话状态归档 — Logbook 生产环境 OOM 自愈、网络命名空间对齐、512M稳态加固与 ZCode 双通道联测

> 本文档归档 `DEV-2026-11-25-01` 会话完整状态，作为跨会话接续的单一事实源 (SSOT)。
> 台账锚点:
> - batch: `DEV-2026-11-25-01` (completed / closed)
> - tasks: `L-OPS-OOM512` (closed)
> - findings: `F-OPS-NETNS` (closed)
> - devlogs: `[DEV-2026-11-25-01]`
> - host: QNAP TS-453D (`192.168.1.33`)
> - service_ip: `192.168.1.68` (macvlan `qnet-static-eth1-79e6cc`)
> - runtime_containers:
>   - `logbook-app`: 镜像 `logbook:0.8.1`，内存上限提升至 `512M`，常驻物理内存 ~92.8MB
>   - `logbook-postgres`: 镜像 `pgvector/pgvector:pg18`，内存上限 `128M`，常驻物理内存 ~31.1MB
> - verification:
>   - 本机 SSH MCP (`sysadmin@192.168.1.68:22 mcp`): 14 核心正典工具 100% 响应
>   - 本机 SSE HTTP (`http://192.168.1.68:8000/sse`): 200 OK / 14 核心正典工具 100% 响应
>   - ZCode 客户端: 验证 `~/.zcode/cli/config.json` (SSE) 与 `~/.zcode/cli/setting.json` (Stdio) 双通道均就绪

---

## 1. 会话背景与排查全貌

用户发起需求指令：“检查logbook mcp是否正常”。

1. **初始状态探测**：
   - 本机尝试连接 `sysadmin@192.168.1.68:22` 遭拒：
     ```text
     ssh: connect to host 192.168.1.68 port 22: Connection refused
     ```
   - ping `192.168.1.68` 延迟 ~0.6ms，证明底层网络及宿主机 macvlan 虚拟网卡正常；
   - 登录宿主机 QNAP TS-453D (`192.168.1.33`) 查看容器状态，发现 `logbook-postgres` 稳态运行 9 天，而 `logbook-app` 陷入死循环重启（`RestartCount: 31+`），错误日志显示：
     ```text
     RuntimeError: database migration failed after 60 attempts: [Errno 111] Connect call failed ('127.0.0.1', 5432)
     ```

---

## 2. 根因剖析与 Linux 内核快照证据

1. **内核 OOM Killer 强杀快照**：
   - 宿主机 `dmesg` 明确记录了事故起因：
     ```text
     [11264458.543967] oom-kill:constraint=CONSTRAINT_MEMCG... task_memcg=/docker/58c3cc127256... task=python,pid=17175
     [11264458.579520] Memory cgroup out of memory: Killed process 17175 (python)
     ```
   - 崩溃现场驻留了 **9 个并发 Python 进程**（1 个 `ssh_server` 主进程 + 8 个 `python -m logbook.cli mcp` 会话子进程），物理内存与换出页合计突破 400MB，击穿原配置的 256MB 硬配额。

2. **Docker 网络命名空间断裂机理 (Netns Desync)**：
   - `logbook-postgres` 采用 `network_mode: "service:logbook-app"` 共享 app 的网络命名空间；
   - 当 `logbook-app` 遭 OOM 强杀后，Docker 独立拉起新 app 容器并分配了全新的网络命名空间 `net:[4026532959]`；
   - 未发生重启的 `logbook-postgres` 进程仍旧驻留在已失效的旧网络命名空间 `net:[4026532856]`；
   - 结果：`logbook-app` 内部发往 `127.0.0.1:5432` 的连接必然被 `Connection Refused` 拒绝；app 因启动自检超时退出重启，无法进入最终的 Port 22 监听阶段。

---

## 3. 处置方案与加固落地

遵循全局规则《第十条：方案先行与执行前审批铁律》，完成无害排查后向用户提报方案，获得显式“批准”后执行落地：

1. **配额提升防 OOM**：
   - 修改 QNAP 生产环境编排文件 `/share/CACHEDEV1_DATA/Container/logbook/compose.yaml`；
   - 将 `logbook-app` 的内存硬限制由 `256M` 提升至 `512M`，消除多 Agent 并发访问下的爆仓风险；
   - 同步保留备份文件 `compose.yaml.bak_20261125_oom`，并同步修改本地仓库模板。
2. **编排原子重启对齐 Netns**：
   - 执行 `docker compose down && docker compose up -d`；
   - 协同重建双容器网络沙箱，使两者重新共享同一网络命名空间；
   - 启动日志显示数据库迁移秒级通过：`Database migrations ready: adopted=[] applied=[]`，SSH 服务成功绑定 `0.0.0.0:22`。

---

## 4. 全链路验证与验收实测

1. **容器稳态指标**：
   - `logbook-app`: Up，常驻物理内存 92.86MiB / 512MiB (占用率 18.14%)；
   - `logbook-postgres`: Up，常驻物理内存 31.13MiB / 128MiB (占用率 24.32%)。
2. **协议穿透实测**：
   - **SSH Stdio (Port 22)**:
     - 握手成功：返回协议版本 `2024-11-05` 与服务端 `logbook-mcp-server:0.8.1`；
     - 工具枚举：`tools/list` 正常返回 14 个核心正典工具；
     - 业务调用：`logbook_brief(project='logbook')` 返回成功并正确格式化各项目任务概况。
   - **SSE HTTP (Port 8000)**:
     - 端点探测：`GET /sse` 返回 HTTP 200 与流式事件端点 `/messages/?session_id=...`；
     - 会话交互：`POST /messages/` 成功完成 `initialize` 与 `tools/list` 交互。
3. **ZCode 客户端兼容性确认**：
   - 确证本机 ZCode 使用的 `config.json` (SSE) 与 `setting.json` (SSH Stdio) 两个物理接入端点均处于 100% 连通与就绪状态。

---

## 5. 跨会话后续接续指引

- **生产服务**：目前运行平稳，双容器已进入免维护静止稳态；
- **资源监控**：若未来并发 Agent 会话数进一步扩充至 10 个以上，可继续在 512MB~1GB 范围内弹性调配；
- **配置一致性**：本地与生产已保持 SSOT 同步。
