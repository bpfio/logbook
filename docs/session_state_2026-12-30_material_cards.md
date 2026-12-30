# novel_knowledge 向量补齐 + novel_material 素材卡片层（2026-12-30）

## 背景

评估「logbook 能不能做小说素材库」时发现两个缺口：`novel_knowledge` 30 条
没有向量（`record_search` 返回 0 条）；`novel_corpus` 只有章节块，没有按
素材类型的卡片层。

## 一、novel_knowledge 向量

- 原状态：30 条，embedding IS NULL。
- 用容器内 `scripts.embed_chunks`（concurrency 8、batch 24）补齐：
  **30/30 ready，0 failed，耗时 3.8 秒**。
- 验收：`record_search`「古代官职称谓 礼制 怎么核对」→ `semantic_vector` 返回
  3 条，top 为 KN-0026（0.4516）。

## 二、novel_material 素材卡片层

### 数据集

- 项目 `novel_craft`，数据集 `novel_material`（已注册元数据与 JSON Schema）。
- 3987 张卡片，43 部作品全覆盖，合计 726,445 字。
- 字段：`card_id`、`snippet`（同 `text`）、`snippet_chars`、`types`、`score`、
  `signals`、`book_id`、`title`、`author`、`volume`、`chapter_no`、
  `chapter_title`、`source_doc_no`、`source_part`、`source_sha256`、`method`。
- doc_no 由源记录派生：`NC-B02-C0202` → `MC-B02-C0202-S01`，可重复生成覆盖。

### 抽取规则（heuristic_v1）

1. 段落切分，候选长度 30–420 字；长段落按句切 300 字窗口。
2. 词表打 8 类标签：环境、氛围、神态、动作、冲突、心理、意象、对白
   （广谱标签需命中 ≥2 个不同词）。
3. 长度 + 标签数 + 比喻词 + 引号打分，score ≥ 2.5。
4. 全局按片段文本去重；每章 ≤2 张、每书 ≤120 张。

类型分布：对白 3323、环境 3015、意象 2099、动作 860、冲突 821、
心理 635、神态 626、氛围 373。

### 写入与向量

- `novel-craft/scripts/extract_material_cards.py` 经 `/rpc` 读 `novel_corpus`
  并调用 `records_bulk_upsert` 写入，798 批全部成功。
- `scripts.embed_chunks` 补向量：**3987/3987 ready，0 failed**。

### 验收

- `record_search(project=novel_craft, dataset_code=novel_material,
  query="雪夜 孤独 心理描写")` → `MC-B02-C0013-S01`，《诡秘之主》，0.5026。
- `record_query(payload_filter={"types": ["氛围"]})` 可按类型筛选。
- `source_doc_no` 可回查 `novel_corpus` 原文。

## 三、文档

- novel-craft `references/material_library.md`（字段、查询方式、使用规则、重建方法）
- novel-craft `SKILL.md` 工作流第 7 条与模块路由加入 `novel_material`
- novel-craft `README.md` 文档链接

## 四、局限

启发式标签未做人工质检，可能误标；卡片是抽样（每书 ≤120、每章 ≤2），
不是全书摘要。引用前回读原文。
