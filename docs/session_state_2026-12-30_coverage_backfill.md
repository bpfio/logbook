# 小说工坊覆盖补齐（2026-12-30）

用户要求把 `novel_corpus` 110 部作品的素材卡片、书籍卡片和知识核对三层全部补齐。

## 结果

### novel_material 素材卡片

| 项目 | 数值 |
|---|---:|
| 补齐范围 | NC-B44 至 NC-B110（67 部） |
| 新增卡片 | 6,644 张 |
| 补齐后总卡片 | 10,631 张 |
| 覆盖作品 | 110 部 |
| 新增向量 | 6,644 / 6,644 |
| 单书卡片数 | 4–120 |

- 抽取沿用 `novel-craft/scripts/extract_material_cards.py` 的 `heuristic_v1`（每书 ≤120、每记录 ≤2、全局去重）。
- 为英文公版作品增加英文词表与英文引号判据（`TAG_PATTERNS_EN`），原中文词表不变。
- 写入通过 `records_bulk_upsert(with_embedding=true)` 分批 100 条，自动重试部分失败的批次。
- 验证：`record_stats` 110 个书名 / 10,631 条；`record_search`「山海经 异兽 神话 山川」命中 `MC-B44-*`。

### references/book_cards 书籍卡片

| 项目 | 数值 |
|---|---:|
| 原有 | 22 张（NC-B01 至 NC-B22） |
| 新增 | 88 张（NC-B23 至 NC-B110） |
| 补齐后 | 110 张 |

- 全部按 `_template.md` 结构填写，状态 `candidate`。
- 元数据取自 corpus 切分统计（chapters/chars/avg_chars），证据索引引用真实篇名。
- 88 张分 4 组并行撰写并统一校验（11 个二级段落完整、无空文件）。

### novel_knowledge 知识核对

- 新增 23 条：KN-0031 至 KN-0053。
  - 官制 6 条（KN-0031–0036）
  - 地理 6 条（KN-0037–0042）
  - 年代 5 条（KN-0043–0047）
  - 度量衡 6 条（KN-0048–0053）
- 所有引文先在本地规范语料逐段校验（53 段，0 失败）后入库。
- 全部完成向量化；补齐后总计 53 条。

## 引用校验与注意点

- 《尚书·周官》属古文尚书篇章，成书与真伪有讨论（已在 notes 标明）。
- 《资治通鉴》本地文本出现“江南四道”，疑为“江南西道”之讹，已在 notes 标明。
- 《白话史记》条目注明是现代白话译本，引用古文时须回查原文。

## 验证与提交

- novel-craft 仓库：`8fcaefc1cd56cca0141e02b69930c1756c21411b`（补齐），`3730cc95fc4d2630a27af7ba6131b140dc21d122`（写入提交哈希）
- `python3 scripts/validate_repo.py` 通过（136 PASS / 0 FAIL）
- 书籍卡片 110、素材卡片 10,631、知识条目 53、`novel_corpus` 26,784 条有效记录。
- 检查点：`NC-20261230-CP14`

## 已知限制

- `novel_material` 带 `dataset_code` 过滤的 HNSW 向量检索存在召回不稳定：部分查询在过滤 dataset 后返回 0 条，去掉过滤可命中 `novel_corpus` 同类记录。属检索层（pgvector HNSW 过滤召回）问题，数据与向量写入不受影响。
- 新增 88 张书籍卡片为 candidate，基于元数据、语料抽样与通行文学史认识，未逐章校读。
- 素材卡片为启发式抽取，未做人工质检。

## 复现脚本存档

已从 `/tmp/novel_backfill/` 转存到本地语料目录
`/home/yupeng/novel/novels_txt/backfill_20261230/`：

- `expansion_material.py`
- `upload_cards.py`
- `knowledge_expand.py`
- 配套数据：`book_meta.json`、`card_tasks.json`、`expansion_cards.json`、`upload_progress.json`、`knowledge_records.json`

本次会话状态收尾检查点：`NC-20261230-CP15`。
