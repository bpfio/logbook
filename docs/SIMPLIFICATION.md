# Logbook 减法清单（2026-12-03）

> 原则：先冻结、再隔离、最后才删除；任何一步都不动历史数据。
> 依据：生产库使用量实测 + 代码引用统计。

## 一、盘点证据

| 维度 | 实测 |
|---|---|
| principals（账户身份） | 1 |
| groups / project_groups | 0 / 0 |
| projects | 31 |
| records | 7,171 |
| 前 5 个项目记录占比 | 约 95%（taxbase 5,133 / ts 667 / bi 476 / brix 271 / logbook 116） |
| sys_message 总量 | 20 条，最后写入 2026-10-17 |
| file_leases 总量 | 6 条，最后写入 2026-11-06 |
| 迁移 15+16 行数 | 1,520 行（8 个 v_* 视图 + 8 个 INSTEAD OF 触发器 + 项目级视图模板） |
| `v_*` 视图在代码中的引用 | 11 处，全部集中在 `db.py` |

结论：多租户 RBAC、信箱、租约、兼容视图层，都是"为多 Agent 多租户未来"预留的能力，实际使用远低于设计预期。

## 二、T1 已完成（冻结，可逆）

1. 信箱：`message_send` / `message_inbox` / `message_action` 标注 DEPRECATED；`logbook_brief` 不再输出未读计数与信件索引；README 去宣传。
2. 租约：`lease_acquire` / `lease_release` / `lease_query` / `lease_manage` 标注 DEPRECATED；协同 prompt 改为 git 分支/worktree 指引。
3. 数据与代码零删除，接口保留兼容；新增调用仍可用，只是不再推荐。

### T1.5 已完成：脚本与测试脱离兼容视图

- `scripts/dedup_devlogs_dryrun.py`、`scripts/backfill_permissions.py`、`tests/test_permissions_mailbox.py` 已从 `shared.devlogs` / `shared.researches` / `shared.agent_messages` 视图改为直查 `shared.records`。
- 结果：应用代码中对 8 个 `v_*` 兼容视图的依赖只剩信箱读取路径（已冻结）；其余视图仅剩迁移校验引用。
- 门禁：unit 全绿；integration 40/41（唯一失败为 `public_safe` 可见性，生产同样未实现）。

## 三、T2 候选（结构减法，需逐项批准）

### 1. 移除兼容视图层（收益最大）

- 目标：`db.py` 中 11 处 `v_*` 引用改为直查 `shared.records`；新装库不再创建 8 个视图与 8 个 INSTEAD OF 触发器。
- 预计削减：迁移 15/16 中约 600~800 行兼容 SQL，以及每次重建视图的授权补丁。
- 风险：历史项目 schema 里的同名视图仍依赖 v_*；需要一次性迁移或在删除前确认无外部依赖。

### 2. 权限模型降维

- 目标：默认单用户模式（唯一 principal + admin 标志），group/project_groups/RLS 作为可选能力，不参与默认路径。
- 依据：0 个组、0 条组成员关系。
- 收益：去掉 RLS 判定、角色继承、项目级 GRANT 的连锁复杂度；门禁里的身份类失败会大幅减少。
- 风险：未来真要多用户时需重新启用；属于产品决策。

### 3. 项目清理

- 目标：把长期空置项目标记 archived，不删除数据；开工简报默认只列活跃项目。
- 依据：31 个项目中 20+ 个记录数低于 60。

## 四、红线

- 不物理删除业务数据；归档优先。
- 每步减法后 `gate unit` 必须全绿，集成门禁不得新增失败。
- 生产写入与部署逐阶段确认；改动前保留 pg_dump 基线。

## 五、建议顺序

1. 先做 T2-1（视图层），它是代码复杂度与迁移行数的主要来源；
2. 再做 T2-2（权限降维），需要产品决策；
3. T2-3（项目归档）随时可做，风险最低。

---

## 六、0.9.0 单用户收口（2026-12-03 执行）

产品目标明确为**单用户、极简、高可靠**，多用户 ACL 从"冻结"改为"下线"：

| 动作 | 内容 | 保留项 |
|---|---|---|
| 关闭 RLS | 迁移 21：6 张表 `DISABLE ROW LEVEL SECURITY` | 表、数据、策略定义全部保留，注释内含回滚语句 |
| 移除角色降权 | 数据面不再 `SET ROLE`，不再启动期建角色/同步组成员 | `logbook.agent` 仍写入会话，仅作审计标注 |
| 下线群组工具 | 删除 `group_manage`（工具面 14 → 13） | `groups`/`project_groups`/`principal_groups` 数据保留 |
| 删除过时脚本/测试 | `backfill_permissions.py`、多用户 ACL 测试 | 历史在 git 中可追溯 |

收益：全文检索不再被逐行可见性函数挤出 GIN 索引（生产备份实测 894ms → 8.6ms）；
启动链路少一次 ACL 引导；连接池不再有模式切换与换池逻辑。

---

## 七、0.9.0 三步删除（2026-12-04 执行）

| 步骤 | 删除内容 | 保留项 |
|---|---|---|
| 1. 信箱 + 租约 | 4 个 MCP 工具、4 个 resources、db 层 11 个方法、2 个测试文件、client 便捷方法 | `agent_messages` / `file_leases` 表与历史数据 |
| 2. ACL 死代码 | `ensure_acl_bootstrap` / `ensure_principal` / `is_admin` / `probe_project` / `group_*` / `pg_role_name` 等约 840 行 | groups / principals 表与数据；策略定义 |
| 3. 数据归档 | 迁移 22：`_legacy_*` 109 张表迁入 `archive_<schema>`；探针 22 行标记 cancelled | 数据零删除，可原样回迁 |

代码规模：`src/` 8,973 → 7,263 行（-19%）；`db.py` 2,769 → 1,873；`mcp_server.py` 2,415 → 1,620。
工具面：14 → 9。gate 6/6 全绿，真实备份彩排（迁移 19–22）通过。
