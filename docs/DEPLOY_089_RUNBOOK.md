# 0.8.9 部署与回滚手册（冻结可见性参数面）

> 适用：`logbook:0.8.8` → `logbook:0.8.9`，QNAP 生产双容器。
> 前置：**必须获得用户批准**；已有一份当日 `pg_dump` 备份；`shared.project_groups` 为空。
> 变更：迁移 `sql/20_freeze_acl_mode.sql` + `db.py` 可见性二值模式 + `record_search.channels`。

## 一、变更与兼容性

| 项 | 内容 | 兼容性 |
|---|---|---|
| 迁移 20 | `p_records_select` 增加 `current_setting('logbook.acl_mode', true) = 'open'` 短路 | 对 0.8.8 完全惰性：旧代码不写该 GUC，`current_setting` 返回 NULL，策略退化为原表达式 |
| 代码 | 无挂组时数据面不降权（open）；挂组时自动回受限态 | 0.8.9 可在旧策略下运行；两者互不依赖，顺序可交换 |
| API | `record_search` 新增 `channels` 字段 | 只增不改，旧客户端无感 |

结论：迁移与镜像可分开上线；任一失败都能单独回退。

## 一之二、上线前彩排（2026-12-03 已执行）

在真实生产备份（`logbook_20261203_1045_pre_chunk.dump`，18 号迁移状态）上完整走了一遍升级：

| 步骤 | 结果 |
|---|---|
| `pg_restore` 到隔离库 | 成功，`tax_regulation=5057` / `records=7171` / `projects=31` |
| `logbook migrate up` | `applied=['19','20']`，01–18 校验和全部匹配，无漂移 |
| `check_search_plan.py --min-rows 5000` | `acl_mode=open` `current_user=logbook` `gin_index=yes` → PASS |
| 同一真实查询「契税」旧路径（SET ROLE + RLS） | 894ms，走 `idx_records_scope` 扫 5,057 行 |
| 同一真实查询新路径（open，无 RLS） | 8.6ms，走 `idx_records_tsv` 仅 26 个候选 |
| 代码路径 `db.search_records`（fulltext） | 123ms，返回 `channels=['fulltext']` |

彩排库已销毁，未触碰生产。

## 二、部署前检查（只读）

```bash
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker exec -i logbook-postgres psql -U postgres -d logbook \
    -c "select count(*) as project_groups from shared.project_groups;" \
    -c "select count(*) as groups from shared.groups;" \
    -c "select count(*) as records from shared.records;"'
```

期望：`project_groups=0`、`groups=0`、`records=23505`（允许小幅增长）。
若 `project_groups>0`：停止，说明已有项目挂组，本次冻结前提不成立。

再确认一份新鲜备份存在：

```bash
ssh admin@<nas-host> 'ls -lht /share/CACHEDEV1_DATA/Container/logbook/backups/*.dump | head -3'
```

## 三、部署步骤

```bash
# 1. 本地构建并载入镜像
docker build -t logbook:0.8.9 .
docker save logbook:0.8.9 | ssh admin@<nas-host> \
  '/share/CACHEDEV1_DATA/.qpkg/container-station/bin/docker load'

# 2. 应用迁移（0.8.8 仍在跑，迁移对新旧代码都安全）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker exec logbook-app python -m logbook.migrate up'

# 3. 切换镜像并双容器重建（必须 down/up，避免 netns 脱节）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  cd /share/CACHEDEV1_DATA/Container/logbook && \
  cp -p compose.yaml compose.yaml.bak_089 && \
  sed -i "s#image: logbook:0.8.8#image: logbook:0.8.9#" compose.yaml && \
  docker compose down && docker compose up -d'
```

## 四、验收（全部通过才算成功）

```bash
# 1. 容器健康 + 迁移版本
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker ps --format "{{.Names}} {{.Status}}" | grep logbook; \
  docker exec -i logbook-postgres psql -U postgres -d logbook -Atc \
    "select count(*) from shared.schema_migrations"'   # 期望 20

# 2. 检索计划基线（关键判据：必须 gin_index=yes）
scp scripts/check_search_plan.py admin@<nas-host>:/tmp/
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker cp /tmp/check_search_plan.py logbook-app:/tmp/ && \
  docker exec logbook-app python /tmp/check_search_plan.py --min-rows 5000'
# 期望: acl_mode=open expected=open project_groups=0 / gin_index=yes / PASS

# 3. doctor 三项断言
ssh sysadmin@<logbook-ip> 'logbook doctor'
# 期望: 可见性模式 open / 伪向量闸门已关闭 / 全文索引 idx_records_tsv 命中

# 4. 金标不回归
ssh sysadmin@<logbook-ip> 'logbook eval --json --dataset tax_regulation_article --aggregate-parent'
# 期望: recall_at_5 = 0.80, mrr_at_5 = 0.5767 (与部署前一致)

# 5. 关键词延迟: 用 agent 身份调用 record_search "小微企业 增值税 免税 月销售额"
#    期望单次 < 1s (部署前同路径 13s)
```

## 五、回滚

### 5.1 只回滚策略（保留 0.8.9 代码）

```bash
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  docker exec -i logbook-app cat /app/sql/19_public_safe_visibility.sql | \
  docker exec -i logbook-postgres psql -U postgres -d logbook'
```

策略表达式恢复为 19 号版本；`db.py` 的 open 模式不受影响。

### 5.2 回滚镜像

```bash
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  cd /share/CACHEDEV1_DATA/Container/logbook && \
  sed -i "s#image: logbook:0.8.9#image: logbook:0.8.8#" compose.yaml && \
  docker compose down && docker compose up -d'
```

迁移 20 可留在库中：对 0.8.8 的查询计划无影响（GUC 未设置时短路恒为 NULL）。

### 5.3 数据回滚

本版本不修改任何业务数据，只改策略定义，无需数据回滚。

## 六、停止条件

出现以下任一情况立即停下并回滚，不要继续调参：

1. `check_search_plan.py` 输出 `gin_index=no`；
2. 金标 recall@5 < 0.75 或 MRR < 0.55；
3. `doctor` 报 RLS 策略缺失或可见性模式与库状态不一致；
4. 容器重启次数增加或 OOM 计数上升。
