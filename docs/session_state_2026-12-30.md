# Logbook / 小说工坊 2026-12-30 会话状态总归档

> 快照时间：2026-12-30 CST
> 仓库：`bpfio/logbook` main、`bpfio/novel-craft` main

> 后续更新（2026-12-30）：在本文快照完成后，`novel_corpus` 又扩充了
> 67 部公开领域作品。当前有效语料为 110 部、26,784 条记录、
> 118,604,302 字符，另有 12 条旧版本分片为 `cancelled`。最新状态见
> [语料扩充与入库状态](session_state_2026-12-30_corpus_expansion.md)。
> 110 份完整 Markdown 已备份到私有 `bpfio/novel-craft/corpus/markdown/`。

## 一、总览

本次会话收尾覆盖 2026-12-29 晚到 12-30 早的语料工作：第一批 7787 条
向量补齐、Postgres 内存调优、第二批 21 部作品入库与向量补齐。
当前 `novel_corpus` 共 43 部、11399 条、36,970,259 字符，向量全部就绪。
随后又补齐 `novel_knowledge` 30 条向量，并新增 `novel_material` 素材卡片层
（3987 张卡片，43 部覆盖，768 维向量齐）。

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
| novel_material 卡片 | 3987（43 部，768 维 ready） |
| novel_knowledge | 30（768 维 ready） |

## 三、本轮提交链

### logbook

| commit | 内容 |
|---|---|
| `09beabc` | 记录 7787 条向量补齐与 PG 内存调优 |
| `759dfa5` | 记录第二批语料入库与向量补齐 |
| `e99786f` | 2026-12-30 会话状态总归档 |
| `fa9b6ab` | DEVLOG 补 12-29/30 语料与向量条目 |
| `b6dd72c` | 记录 novel_knowledge 向量与 novel_material 卡片层 |

### novel-craft

| commit | 内容 |
|---|---|
| `a0997ce` | 标记 7787 条向量补齐完成 |
| `45bfb03` | 记录第二批语料：43 部、11399 条 |
| `5f95bc7` | 2026-12-30 会话状态更新 |
| `e90d2a4` | 回填会话状态提交哈希 |
| `30965c2` | novel_material 素材卡片层：脚本、文档、SKILL 路由 |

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

## 六、素材卡片层（2026-12-30 追加）

- `novel_knowledge` 30 条补齐 768 维向量（30/30 ready，3.8 秒）；
  `record_search`「古代官职称谓 礼制 怎么核对」返回 3 条，top KN-0026 0.4516。
- 新数据集 `novel_material`：从 `novel_corpus` 按 `heuristic_v1` 抽取 3987 张
  卡片（43 部、726,445 字、768 维 ready），8 类标签：环境/氛围/神态/动作/
  心理/冲突/意象/对白。
- 卡片含 `snippet`（30–420 字）、`types`、`score`、`signals`、`source_doc_no`
  及书名/章节出处；doc_no 由源记录派生（`NC-B02-C0202` → `MC-B02-C0202-S01`）。
- 抽取规则：段落 30–420 字、长段按句切 300 字窗、词表标签、打分 ≥ 2.5、
  全局去重、每章 ≤2、每书 ≤120。
- 验收：`record_search`「雪夜 孤独 心理描写」→ `MC-B02-C0013-S01`（诡秘之主）
  0.5026；`payload_filter {"types":["氛围"]}` 可筛选。
- 相关文件：`novel-craft/scripts/extract_material_cards.py`、
  `novel-craft/references/material_library.md`、
  `docs/session_state_2026-12-30_material_cards.md`；
  `sys_devlog` 记录 `nc-20261230-devlog-01`（id 42388）。

## 七、未决事项

- 莫言语料未补入，「乡土魔幻浓烈」预设仍为 pending。
- 官制、地理、年代和度量衡知识记录仍需扩充。
- 研究层尚未用外国历史或现代职业样本做一次完整试运行。
- 人类目标读者尚未通读《借潮》。
- logbook GIN 索引（trgm 523MB / tsv 322MB）偏大，可评估部分索引或语料分表。
- 生产镜像未包含 `scripts/embed_chunks.py`，app 容器重建后需重新 docker cp。
- 第二批 20 本重名书未做正文哈希比对。
- 素材卡片为 `heuristic_v1` 启发式抽取，未做人工质检，类型标签可能误标。

## 八、恢复入口

1. 读 `novel-craft/docs/会话状态.md` 与本文。
2. 查 logbook 检查点 `NC-20261230-CP11`。
3. 生产 QNAP 192.168.1.33，compose 目录
   `/share/CACHEDEV1_DATA/Container/logbook`。
