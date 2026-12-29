# Logbook GIN pending list 超时修复与部署（2026-12-29）

## 现象

`novel_corpus` 写入 7785 条（约 25MB 正文）后，`records_bulk_upsert` 与
`record_upsert` 全部在 180.1 秒返回 `TIMEOUT 操作超时`，只读查询正常。

## 根因

- `pg_stat_activity`：插入后端 `active` / `IO` / `DataFileRead`，`pg_locks` 无未授予锁。
- `shared.records` 本体 37MB，`idx_records_text_trgm` 523MB，`idx_records_tsv` 322MB。
- INSERT 命中 `gin_pending_list_limit=4MB` 触发 GIN pending list 清理，trgm 清理实测 270 秒，超过 `LOGBOOK_BULK_TIMEOUT=180` 后被取消回滚；下一次 INSERT 再触发同一清理，形成死循环。
- 手工 `gin_clean_pending_list`：trgm 867 页 / 270 秒，tsv 22 页 / 28 秒，payload 75 页 / 0.78 秒；清理后写入 1.2 秒恢复，补齐 `NC-B13-C0004`、`NC-B13-C0005`，`novel_corpus` 达到 7787 / 7787。

## 修复（commit 00cd3d7）

- `LOGBOOK_BULK_TIMEOUT` 默认 180 → 600，`LOGBOOK_BULK_TOTAL_TIMEOUT` 300 → 900。
- 新增 `Database.clean_gin_pending_lists()` 与 `logbook clean-gin`。
- `bulk_executemany()` 超时带 `clean-gin` 提示；`tool_shell` 空超时兜底补 request_id / stage_timings 提示。
- 新增 `tests/test_gin_maintenance.py` 3 项单测；非集成测试 176 passed / 41 deselected。

## 部署

| 项目 | 值 |
|---|---|
| 新镜像 | `logbook:0.9.5-ginfix-00cd3d7`（ID `9f20c57fca6b79da6c0838669ff4ba6e82400a46ecce2122d54489f8c04a7db4`） |
| 基础镜像 | `logbook:0.9.5-vgw-2186b12` |
| Compose 备份 | `compose.yaml.bak_ginfix_20261229_1145` |
| 构建目录 | `/share/CACHEDEV1_DATA/Container/logbook/build_ginfix_00cd3d7` |
| 部署动作 | `docker compose down && docker compose up -d` |

## 验收

- 双容器 running，restarts=0；部署后 5 分钟 ERROR 日志 0。
- `/health` 200，版本 0.9.5。
- `record_stats` novel_corpus = 7787，total_amount = 25,275,841。
- 写入测试（`novel_probe` 1 条）= 0.4 秒成功；测试数据随后已删除。
- 生产 `python -m logbook.cli clean-gin`：trgm 11 页、tsv 5 页、payload 1 页。
- 迁移状态 current 01–25，pending=[]。

## 回滚

恢复 `compose.yaml.bak_ginfix_20261229_1145` 中的 `logbook:0.9.5-vgw-2186b12` 镜像标签，
再执行双容器 `docker compose down && docker compose up -d`。本轮无数据库迁移与业务数据变更。
