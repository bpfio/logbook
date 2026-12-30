# Logbook / 小说工坊 2026-12-30 会话状态总归档

> 快照时间：2026-12-30 CST
> 仓库：`bpfio/logbook` main、`bpfio/novel-craft` main

## 一、总览

本次会话收尾覆盖 2026-12-29 晚到 12-30 早的语料工作：第一批 7787 条
向量补齐、Postgres 内存调优、第二批 21 部作品入库与向量补齐。
当前 `novel_corpus` 共 43 部、11399 条、36,970,259 字符，向量全部就绪。

## 二、最终状态

| 项目 | 值 |
|---|---:|
| novel_corpus 条数 | 11399 |
| 字符数 | 36,970,259 |
| 作品数 | 43（NC-B01 至 NC-B43） |
| embedding ready | 11399 |
| embedding NULL / failed | 0 / 0 |
| 维度或范数异常 | 0 |
| markdown / normalized_txt | 43 / 43 |

## 三、本轮提交链

### logbook

| commit | 内容 |
|---|---|
| `09beabc` | 记录 7787 条向量补齐与 PG 内存调优 |
| `759dfa5` | 记录第二批语料入库与向量补齐 |

### novel-craft

| commit | 内容 |
|---|---|
| `a0997ce` | 标记 7787 条向量补齐完成 |
| `45bfb03` | 记录第二批语料：43 部、11399 条 |

## 四、关键变更

1. **Postgres 内存调优**（生产 compose，备份 `compose.yaml.bak_nc_embed_mem_20261229_1235`）：
   `logbook-postgres` 内存 256M → 2G；新增 `shared_buffers=1GB`、
   `effective_cache_size=3GB`、`work_mem=32MB`、`maintenance_work_mem=256MB`、
   `checkpoint_timeout=15min`、`checkpoint_completion_target=0.9`。
   调优前 HNSW 向量写入每批 24 条要 6–9 分钟，调优后 48–140 秒。
2. **生产镜像缺 `scripts/embed_chunks.py`**：镜像里只有 `backfill_embeddings.py`
   转发入口，用 `docker cp` 补到 `/app/scripts/embed_chunks.py`。
   驱动在容器 `/app/data/nc_embed_driver.py`，宿主看护
   `/share/CACHEDEV1_DATA/Container/logbook/nc_embed_watchdog.sh`，
   8 并发、batch 24、断点续跑。
3. **第二批语料**：`/srv/ftp/novel-upload/incoming` 42 个文件（41 本书 + 1 个 exe）。
   20 本与已入库重复未重写，21 本新书入库（NC-B23 至 NC-B43，3612 条）。
   `convert_to_md.py` 追加 21 条 BOOK_SPECS 与 9 个切章模式
   （tangshi、lincoln、zizhi、zuozhuan、zhangjuzheng、shuotang、liaozhai、
   jingang、shiji）。
4. **向量补齐时间线**：第一批 7787 条 12:33 起步、15:54 完成；
   第二批 3612 条 16:33 起步、18:53 完成。讯飞免费嵌入接口延迟在
   0.5 秒到 30 秒之间波动。

## 五、验证

- 全量 768 维、L2 范数 1.0，异常 0 条。
- 相邻章余弦相似度 0.8465，跨书 0.4874。
- `record_search` 语义检索两轮验收：
  - 「林黛玉在葬花时说出的话」→《红楼梦》第二十八回，score 0.6261
  - 「资治通鉴 赤壁之战 孙权 刘备 曹操」→《资治通鉴》汉纪赤壁段，score 0.6827
- logbook 数据库 `sys_devlog`：`nc-20261229-devlog-11`（id 34786）、
  `nc-20261229-devlog-12`（id 38399），均 verified。

## 六、未决事项

- 莫言语料未补入，「乡土魔幻浓烈」预设仍为 pending。
- 官制、地理、年代和度量衡知识记录仍需扩充。
- 研究层尚未用外国历史或现代职业样本做一次完整试运行。
- 人类目标读者尚未通读《借潮》。
- logbook GIN 索引（trgm 523MB / tsv 322MB）偏大，可评估部分索引或语料分表。
- 生产镜像未包含 `scripts/embed_chunks.py`，app 容器重建后需重新 docker cp。
- 第二批 20 本重名书未做正文哈希比对。

## 七、恢复入口

1. 读 `novel-craft/docs/会话状态.md` 与本文。
2. 查 logbook 检查点 `NC-20261230-CP10`。
3. 生产 QNAP 192.168.1.33，compose 目录
   `/share/CACHEDEV1_DATA/Container/logbook`。
