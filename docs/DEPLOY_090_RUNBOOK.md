# 0.9.0 部署与回滚手册（单用户模式）

> 适用：`logbook:0.8.8` → `logbook:0.9.0`，QNAP 生产双容器。
> 前置：**必须获得用户批准**；已有一份当日 `pg_dump` 备份。
> 变更：迁移 20（可见性短路）+ 21（关闭 RLS）+ 22（legacy 表归档）；工具面 14 → 9。
> 状态：**2026-12-04 已部署并验收通过**（DEV-2026-12-04-07；备份 `logbook_pre_0.9.0_20261204_0947.dump`）。
> 0.9.1 增量（同日已部署，DEV-2026-12-04-08）：迁移 23 `idx_records_doc_pattern` 文号前缀索引 + doctor 内存探针假告警修正；无数据变更。
> 0.9.2 增量（同日已部署，DEV-2026-12-04-10）：无新迁移；写入契约全路径校验 + 时效意图加权 + `scripts/backfill_embeddings.py` 向量补齐。上线后执行一次
> `docker exec logbook-app python /app/scripts/backfill_embeddings.py --project taxbase --dataset tax_regulation`（幂等，只补 `embedding IS NULL` 且非 cancelled）。
> 0.9.3 增量（同日已部署，DEV-2026-12-04-13）：迁移 24 `idx_records_text_trgm`（pg_trgm 表达式 GIN，生产索引 95MB，建索引 53s，启动时自动应用）+ 检索 `trgm` 通道 + **postgres 限额 128M → 256M**。切换步骤与 0.9.0 相同，额外一步：
> ```bash
> ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
>   cd /share/CACHEDEV1_DATA/Container/logbook && cp -p compose.yaml compose.yaml.bak_093 && \
>   sed -i "s#image: logbook:0.9.2#image: logbook:0.9.3#" compose.yaml && \
>   sed -i "s#memory: 128M#memory: 256M#" compose.yaml && docker compose down && docker compose up -d'
> ```
> 验收追加：`doctor` 必须出现"中文关键词索引: idx_records_text_trgm 命中"；`check_search_plan.py` 必须输出 `trgm_index=yes`。
> 回滚 0.9.3：改回 0.9.2 镜像与 128M 限额并 `down/up`；迁移 24 只新增扩展与索引，不需要反向迁移（如需彻底清理：`DROP INDEX shared.idx_records_text_trgm;`）。
> 0.9.4 增量（同日已部署，DEV-2026-12-04-17）：**无新迁移**、无数据结构变更、无内存/限额调整。新增检索 `title` 通道（法规简称归一，如 `税收征管法` → `税收征收管理法`，按 `doc_no` 前缀复用迁移 23 的 `text_pattern_ops` 索引，权重 2.5）。切换步骤同 0.9.0：
> ```bash
> ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
>   cd /share/CACHEDEV1_DATA/Container/logbook && cp -p compose.yaml compose.yaml.bak_094 && \
>   sed -i "s#image: logbook:0.9.3#image: logbook:0.9.4#" compose.yaml && docker compose down && docker compose up -d'
> ```
> 验收追加：金标阈值抬到 `--min-recall 0.90 --min-mrr 0.68`（期望 0.9231 / 0.6949，0.9.3 基线为 0.8846 / 0.6564）；MCP `serverInfo.version` 应为 `0.9.4`。
> 回滚 0.9.4：只需把镜像改回 `logbook:0.9.3` 并 `down/up`，无迁移、无数据回滚动作。

## 一、变更与兼容性

| 项 | 内容 | 兼容性 |
|---|---|---|
| 迁移 20 | `p_records_select` 增加 `logbook.acl_mode='open'` 短路 | 对 0.8.8 惰性：旧代码不写该 GUC，`current_setting` 为 NULL，退化为原表达式 |
| 迁移 21 | 6 张表 `DISABLE ROW LEVEL SECURITY`（视图按 relkind 自动跳过） | 只关开关，表/数据/策略全保留；回滚见 5.1 |
| 迁移 22 | `_legacy_*` 109 张表迁入 `archive_<schema>`；探针 22 行标记 cancelled | 数据零删除，`ALTER TABLE archive_x.t SET SCHEMA x` 可回迁 |
| 代码 | 数据面不再 `SET ROLE`、不再启动期建角色；schema 自愈不再 `ENABLE RLS` | 0.9.0 不依赖迁移顺序 |
| API | `record_search` 增 `channels`；移除群组/信箱/租约共 5 个工具 | 工具 14 → 9；旧客户端调用被移除的工具会收到 unknown tool |

## 二、上线前彩排（2026-12-03 已执行）

在真实生产备份（`logbook_20261203_1045_pre_chunk.dump`，18 号迁移状态）上完整升级：

| 步骤 | 结果 |
|---|---|
| `pg_restore` 到隔离库 | 成功：`tax_regulation=5057` / `records=7171` / `projects=31` |
| `logbook migrate up` | `applied=['19','20','21']`，01–18 校验和全匹配 |
| `check_search_plan.py --min-rows 5000` | `rls=False` `current_user=logbook` `gin_index=yes` → PASS |
| 真实查询「契税」旧路径（SET ROLE + RLS） | 894ms（`idx_records_scope` 扫 5,057 行） |
| 真实查询「契税」单用户路径 | 54–60ms 热（GIN 仅 26 候选） |
| 恢复后未 ANALYZE 时 | 613ms（缺统计信息 → 选错索引），已在 `restore_drill.sh` 中固化为恢复后 ANALYZE |

彩排库已销毁，生产未触碰。

## 三、部署步骤

```bash
# 1. 构建并载入镜像
docker build -t logbook:0.9.0 .
docker save logbook:0.9.0 | ssh admin@<nas-host> \
  '/share/CACHEDEV1_DATA/.qpkg/container-station/bin/docker load'

# 2. 先备份（当日 dump），再应用迁移
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  cd /share/CACHEDEV1_DATA/Container/logbook && \
  docker exec logbook-postgres pg_dump -U postgres -d logbook -Fc \
    > backups/logbook_pre_0.9.0_$(date +%Y%m%d_%H%M).dump'
# 注意：旧镜像 0.8.8 内没有 20–22 号迁移文件，不要指望在旧容器里迁移；
# 迁移由 0.9.0 容器启动时自动应用（日志出现 applied=[20_freeze_acl_mode.sql,...]）。

# 3. 切换镜像并双容器重建（必须 down/up，避免 netns 脱节）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  cd /share/CACHEDEV1_DATA/Container/logbook && \
  cp -p compose.yaml compose.yaml.bak_090 && \
  sed -i "s#image: logbook:0.8.8#image: logbook:0.9.0#" compose.yaml && \
  docker compose down && docker compose up -d'

# 4. 迁移后补统计信息（实测缺失时同一查询冷态 765ms，ANALYZE 后 1.0–1.7ms）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker exec -i logbook-postgres psql -U postgres -d logbook -c "ANALYZE shared.records"'
```

## 四、验收（全部通过才算成功）

```bash
# 1. 容器健康 + 迁移版本（期望 22）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker ps --format "{{.Names}} {{.Status}}" | grep logbook; \
  docker exec -i logbook-postgres psql -U postgres -d logbook -Atc \
    "select count(*) from public.schema_migrations"'

# 2. 检索计划基线（关键：rls=False 且 gin_index=yes）
#    只读模式：从真实记录取一行做探针，不写任何数据；records < 5000 行会直接失败（不再 SKIP）
scp scripts/check_search_plan.py admin@<nas-host>:/tmp/
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker cp /tmp/check_search_plan.py logbook-app:/tmp/ && \
  docker exec logbook-app python /tmp/check_search_plan.py --min-rows 5000'
# 期望输出示例: rls=False current_user=postgres records=23506 seeded=0 probe=taxbase … gin_index=yes docno_index=yes

# 3. doctor
ssh sysadmin@<logbook-ip> 'logbook doctor'
# 期望: 单用户模式 RLS 已关闭 / 伪向量闸门已关闭 / 全文索引 idx_records_tsv 命中 / 身份归属

# 4. 金标不回归
ssh sysadmin@<logbook-ip> 'logbook eval --json --dataset tax_regulation_article --aggregate-parent'
# 期望: recall_at_5 = 0.80, mrr_at_5 = 0.5767

# 5. 工具面（期望 9 个；不含 group_manage / message_* / lease_manage）
#    通过 MCP tools/list 核对

# 6. 归档校验（期望 0 张遗留、109 张归档）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker exec -i logbook-postgres psql -U postgres -d logbook -Atc \
    "select (select count(*) from pg_tables where strpos(tablename, $$_legacy_$$) = 1 and strpos(schemaname, $$archive_$$) <> 1) as leftover, (select count(*) from pg_tables where strpos(schemaname, $$archive_$$) = 1) as archived"'
```

## 五、回滚

### 5.1 恢复 RLS（保留代码）

```bash
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker exec -i logbook-postgres psql -U postgres -d logbook' <<'SQL'
ALTER TABLE shared.records        ENABLE ROW LEVEL SECURITY;
ALTER TABLE shared.projects       ENABLE ROW LEVEL SECURITY;
ALTER TABLE shared.file_leases    ENABLE ROW LEVEL SECURITY;
ALTER TABLE shared.agent_messages ENABLE ROW LEVEL SECURITY;
SQL
```

注意：0.9.0 代码不再 SET ROLE，恢复 RLS 后需同时回退镜像才能恢复隔离语义。

### 5.2 回滚镜像

```bash
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  cd /share/CACHEDEV1_DATA/Container/logbook && \
  sed -i "s#image: logbook:0.9.0#image: logbook:0.8.8#" compose.yaml && \
  docker compose down && docker compose up -d'
```

迁移 20/21 可留在库中：0.8.8 不写 `logbook.acl_mode`，短路恒为 NULL；RLS 被关闭后
0.8.8 的 SET ROLE 不再产生过滤，功能等价于单用户——若需完整恢复多用户隔离，按 5.1 执行。

### 5.3 数据回滚

本版本不修改业务数据，无需数据回滚。

## 六、停止条件

1. `check_search_plan.py` 输出 `gin_index=no` 或 `rls=True`；
2. 金标 recall@5 < 0.75 或 MRR < 0.55；
3. `doctor` 报 RLS 仍启用或全文索引未命中；
4. 容器重启次数增加或 OOM 计数上升。
