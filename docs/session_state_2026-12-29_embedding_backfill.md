# novel_corpus 向量补齐（2026-12-29）

## 结果

`novel_corpus` 7787 条记录全部完成 768 维向量写入：

| 指标 | 值 |
|---|---:|
| total | 7787 |
| embedding IS NULL | 0 |
| embedding_status = ready | 7787 |
| embedding_status = failed | 0 |
| 维度异常 / 范数异常（abs(norm-1) > 0.01） | 0 |

抽样核对：相邻章 `26712` 与 `26713` 余弦相似度 0.8465，跨书 `26712` 与 `33000` 为 0.4874，量级合理。

端到端检索验证：`record_search` 查询「林黛玉在葬花时说出的话」，
`search_mode=semantic_vector`、`channels=["vector"]`、`embedding_source=spark_maas`，
首条命中《红楼梦》第二十八回葬花段落（score 0.6261）。

## 执行过程

- 生产镜像里只有 `scripts/backfill_embeddings.py`（转发包装），缺少真正的
  `scripts/embed_chunks.py`，用 `docker cp` 补到 `/app/scripts/embed_chunks.py`。
- 驱动脚本 `/app/data/nc_embed_driver.py`（容器内）+ 宿主机看护
  `/share/CACHEDEV1_DATA/Container/logbook/nc_embed_watchdog.sh`（setsid 后台）。
  每轮反复调用 `python -m scripts.embed_chunks --project novel_craft --dataset novel_corpus
  --concurrency 8 --batch-size 24 --apply --checkpoint /app/data/nc_embed_ckpt.json --max-failures 200`，
  异常退出由看护 60 秒后重启；完成后 driver rc=0，看护于 15:54:11 退出。
- 进度日志：容器内 `/app/data/nc_embed_round.log`；宿主
  `/share/CACHEDEV1_DATA/Container/logbook/nc_embed_driver.log`。
- 过程中累计 11 条 API 失败（`embedding_status=failed`、`embedding IS NULL`），
  末轮重试全部成功，最终 failed=0。

## 发现的第二个瓶颈：数据库写入

首个小批量（24 条）只要 83 秒，随后批次在 70 秒与 580–690 秒之间交替：

- 现象：`pg_stat_activity` 中 `UPDATE shared.records SET embedding = $1::vector ...`
  长期 `active` / `IO` / `DataFileRead`，无锁等待；单个 24 条批次 6–9 分钟。
- 环境：`logbook-postgres` 容器内存限制 256MB，`shared_buffers=128MB`，
  而 `shared.records` 索引合计约 960MB（trgm 528MB + tsv 322MB + hnsw 86MB），
  磁盘 `dd` 实测 ~2MB/s；HNSW 增量写入触发大量随机读，缓存几乎全失效。
- 单条 `UPDATE` 实测对比：只写 `embedding` 72KB WAL / 毫秒级；
  完整语句（含 hash/status/updated_at）在冷缓存时为 MB 级 WAL、秒级。
- 修复：调大 postgres 内存与缓存（见下），批次耗时回到 48–140 秒。

## 生产配置变更

`/share/CACHEDEV1_DATA/Container/logbook/compose.yaml`（备份
`compose.yaml.bak_nc_embed_mem_20261229_1235`）：

- `logbook-postgres.deploy.resources.limits.memory` 256M → 2G
- `command` 新增：`shared_buffers=1GB`、`effective_cache_size=3GB`、`work_mem=32MB`、
  `maintenance_work_mem=256MB`、`checkpoint_timeout=15min`、`checkpoint_completion_target=0.9`
- 执行 `docker compose up -d`，只重建 `logbook-postgres`（`logbook-app` 未动），
  `/health` 200，`SHOW shared_buffers` = 1GB。
- `deploy/qnap/compose.yaml.example` 同步更新 PG 配置模板。

## 收尾

- 15:53 起讯飞嵌入接口排队突然清空，单条延迟从 ~25s 降到 ~0.5s（p50 174–583ms），
  剩余约 4500 条在一分多钟内补完。
- 最终 `embedding_status`：7787 ready / 0 failed；`record_search` 语义检索验收通过。
- 回滚：恢复 compose 备份并 `docker compose up -d`（无数据库迁移与 schema 变更）。
