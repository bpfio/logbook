# GIN pending list 超时修复与升级计划（2026-12-29）

## 一、背景与根因

`novel_corpus` 写入 7785 条（约 25MB 正文）后，`records_bulk_upsert` 与
`record_upsert` 全部在 180.1 秒返回 `TIMEOUT 操作超时`，只读查询正常。

生产实测证据：

- `pg_stat_activity`：插入后端 `active`，`wait_event_type=IO`，`wait_event=DataFileRead`；`pg_locks` 无未授予锁。
- 表 `shared.records` 本体 37MB，`idx_records_text_trgm` 523MB，`idx_records_tsv` 322MB。
- `gin_clean_pending_list('shared.idx_records_text_trgm')`：867 页，270 秒；`idx_records_tsv` 22 页，28 秒；`idx_records_payload` 75 页，0.78 秒。

机理：INSERT 命中 `gin_pending_list_limit=4MB` 触发 GIN pending list 清理，
trgm 清理 270 秒超过了 `LOGBOOK_BULK_TIMEOUT=180`，语句被取消并回滚，
清理副作用一并回滚；下一次 INSERT 再触发同一清理，形成死循环。

## 二、修复目标

1. 批量写入不再因为清理时间超过超时预算而永久卡死。
2. 提供主动清理 GIN pending list 的命令，作为大文本批量入库后的固定步骤。
3. 超时错误能提示排查方向，不再只返回“操作超时”。

## 三、改动清单

| 文件 | 改动 |
|---|---|
| `src/logbook/db.py` | `LOGBOOK_BULK_TIMEOUT` 默认 180→600；`LOGBOOK_BULK_TOTAL_TIMEOUT` 300→900；新增 `GIN_MAINTENANCE_INDEXES`、`bulk_executemany()` 超时提示、`Database.clean_gin_pending_lists()` |
| `src/logbook/cli.py` | 新增 `logbook clean-gin` 命令 |
| `src/logbook/mcp_server.py` | `tool_shell` 的空超时兜底补充 request_id / stage_timings / clean-gin 提示 |
| `tests/test_gin_maintenance.py` | 3 项单测：三个索引清理、缺失索引跳过、超时提示 |
| `CHANGELOG.md` `docs/AGENT_MEMORY.md` `docs/DEVLOG.md` | 变更记录、事故档案 4.4、坑位条目 |

## 四、验收

- `pytest -m "not integration"`：176 passed / 41 deselected。
- 生产 `/health` 版本与镜像一致，容器 restarts=0。
- `record_stats` novel_corpus = 7787，total_amount = 25,275,841。
- 一条小记录写入 < 5 秒成功。
- `docker exec logbook-app logbook clean-gin` 正常输出（清理页数可为 0）。

## 五、部署

1. QNAP 上以当前镜像 `logbook:0.9.5-vgw-2186b12` 为基座，离线覆盖 `src/` 构建新镜像 `logbook:0.9.5-ginfix-<commit>`。
2. 备份 `compose.yaml`，切换镜像标签。
3. 双容器 `docker compose down && docker compose up -d`（保持 netns 一致）。
4. 验证 `/health`、容器状态、日志、写入。

## 六、回滚

恢复 `compose.yaml` 备份中的旧镜像标签，再执行双容器 `down/up`。
本轮没有数据库迁移和业务数据变更。
