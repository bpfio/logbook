# 全量切片与向量化执行手册 (taxbase, 待批准)

> 对象：`taxbase / tax_regulation` 5,057 部法规 → `tax_regulation_article` 约 12,468 片。
> 原则：父单零修改；每步可回滚；先备份再动手；任一阶段异常立即停。

## 0. 前置检查（缺一不可）

```bash
# 备份存在且校验通过
sha256sum backups/logbook_20261203_1045_pre_chunk.dump

# 生产容器健康
ssh <host> 'logbook doctor'          # 期望: spark_maas 768 维 + RLS 4 条

# 父单基线（记下来, 结束时必须一字不差）
docker exec logbook-postgres psql -U logbook -d logbook -Atc \
  "SELECT count(*) FROM shared.records WHERE project_id='taxbase' AND dataset_code='tax_regulation';"
# 期望: 5057

# 无向量记录 (有记录没向量 = 永远召回不到, 需先补)
docker exec logbook-postgres psql -U logbook -d logbook -Atc \
  "SELECT doc_no FROM shared.records WHERE project_id='taxbase' AND dataset_code='tax_regulation' AND embedding IS NULL;"
# 2026-12-03 实测: 2 条 (PROBE-ALIAS-TEST 探针残留 + 铁路电子发票 2026年第22号)
# 处理: 真实法规用 reembed 补向量; 探针记录确认后可清理
```

## 1. 切片 dry-run（只读）

```bash
python scripts/chunk_regulations.py --project taxbase \
  --dataset tax_regulation --chunk-dataset tax_regulation_article \
  --report /tmp/chunk_dryrun.json
```

期望（2026-12-03 最终实测，`--min-chars 0` 全量入库）：5,056 部入集（1 部空正文跳过）、
共 16,330 片、平均 591 字、最大 800 字、`doc_no` 重复 0。
（早期"只切长文"的配置为 1,857 部 / 12,468 片，会导致条款集只覆盖 37% 语料，切勿再用。）
数字不符先停下查原因，不要直接 `--apply`。

分片长度分布（实测）：中位 714、p5 = 223、最小 5；`<300` 共 972 片（7.8%），`<120` 共 237 片（1.9%）。
这些短碎片多为条款尾部（如"第三十九条 本规定自发布之日起施行。"）或"条款失效，"这类批注行。
已评估"尾部并入上一片"的改法：碎片可降到 60 片，但最大片长会从 800 涨到 914，违反 800 上限，
收益有限，故**保留严格上限**。若后续金标显示短碎片干扰明显，再单独议。

## 2. 切片写库

```bash
python scripts/chunk_regulations.py --project taxbase \
  --dataset tax_regulation --chunk-dataset tax_regulation_article \
  --apply --batch-size 200 --report /tmp/chunk_apply.json
```

- 幂等：同一父单重跑不会产生重复子记录（`doc_no = <父单号>#A<序号>` 唯一）。
- 中断续跑：直接重跑同一命令即可。

**本地彩排实测（2026-12-03，备份库副本，非生产）**

| 动作 | 耗时 | 结果 |
|---|---|---|
| 首次 `--apply`（batch=200） | 72 秒 | inserted 12,466 / updated 2（先前试点 2 片） |
| 重跑同一命令 | 79 秒 | inserted 0 / updated 12,468（幂等成立，总数不变） |
| 校验 | — | 父单 5,057 未变；孤儿 0；重复 doc_no 0；12,468 片全部带 `validity` 字段 |

结论：写入与幂等路径已在生产数据副本上验证，生产端的变量主要是 NAS 磁盘/CPU 速度；
耗时大头仍是向量化（约 2.4~2.9 小时），不是写库。

**切片后立即核验**

```sql
-- 父单未变
SELECT count(*) FROM shared.records WHERE project_id='taxbase' AND dataset_code='tax_regulation';
-- 期望 5057

-- 切片数量与孤儿
SELECT count(*) FROM shared.records WHERE project_id='taxbase' AND dataset_code='tax_regulation_article';
-- 期望 ≈12468
SELECT count(*) FROM shared.records c
WHERE c.dataset_code='tax_regulation_article'
  AND NOT EXISTS (SELECT 1 FROM shared.records p WHERE p.id = c.parent_id);
-- 期望 0

-- 重复 doc_no
SELECT count(*) FROM (
  SELECT doc_no FROM shared.records
  WHERE project_id='taxbase' AND dataset_code='tax_regulation_article'
  GROUP BY doc_no HAVING count(*) > 1) t;
-- 期望 0
```

## 3. 向量化（断点续跑）

```bash
python scripts/embed_chunks.py --project taxbase --dataset tax_regulation_article \
  --apply --concurrency 8 --batch-size 50 --checkpoint /tmp/embed_ckpt.json --resume \
  --max-failures 20
```

- 实测 5.5 秒/片、8 并发下 743 片耗时 623.7 秒；12,468 片预计 **2.9 小时**。
- `--max-failures 20`：连续失败到阈值即停，避免把降级写满库。
- 中断后续跑加 `--resume`。

**断点续跑语义（2026-12-03 修复并验证）**：`--resume` 不再从 `last_id` 之后开始，
而是回到 NULL 向量记录重新扫描——否则某一批里失败的记录会被 `last_id` 永久跨过，再也补不回来。
本地以打桩嵌入在 12,468 片上验证：首跑 300 片 5 片失败，`--resume` 后 `after_id=0`，
失败项与后续未处理项一并补跑（NULL 数量持续下降）。
注：打桩环境下速率约 40~47 片/秒（无网络瓶颈），真实速率由星火 API 决定（实测约 5.5 秒/片）。

**向量覆盖核验**

```sql
SELECT count(*) AS total, count(embedding) AS with_vec
FROM shared.records
WHERE project_id='taxbase' AND dataset_code='tax_regulation_article';
-- 期望 with_vec = total
```

说明：`embed_chunks.py` 只写 `embedding` 列（不碰 payload），并且只接受
`is_semantic_embedding()` 为真的结果——即 `source == "spark_maas"`。
因此"`with_vec` 等于总数"本身就是真向量覆盖 100% 的证明；伪向量在脚本入口已被拒绝。

## 4. 金标复测

```bash
logbook eval --dataset tax_regulation_article --aggregate-parent --candidates 50 \
  --min-recall 0.8 --min-mrr 0.6 --report /tmp/eval_chunk.json
logbook eval --dataset tax_regulation --candidates 50 --report /tmp/eval_whole.json
```

验收线：`recall@5 >= 0.8` 且 `MRR@5 >= 0.6`（`--min-recall/--min-mrr` 未达标时退出码 3，可直接接 CI）。
当前基线（整篇）：recall@5 = 0.75、MRR@5 = 0.56。
若切片后仍不达标，再评估精排（需先轮换密钥）与 `min_score` 校准。

## 5. 回滚

```bash
# 逻辑回滚（推荐）: 切片状态置 cancelled, 检索默认不再返回
python scripts/rollback_chunks.py --mode cancel --confirm

# 物理删除（二次确认, 父单不受影响）
python scripts/rollback_chunks.py --mode delete --confirm
```

**回滚语义（2026-12-03 修复并实测）**

- `--mode cancel` 现在真正下线：`record_search` 默认排除 `status='cancelled'`，只有显式传
  `status=['cancelled']` 才可见（此前只改状态、检索照旧返回，等于假回滚）。
- 反悔成本为零：把 `status` 改回 `recorded` 即恢复，向量与 payload 均未动。
- 上万行一次性 UPDATE 会因 HNSW 索引维护耗时 ~28 秒，超过 20 秒命令超时；
  已改为每批 2000 行，单批 ~4 秒，总量 12,468 行约 30 秒完成。

数据库级兜底：把备份 dump 恢复到独立库，核对后再切换；禁止直接覆盖生产库。

## 6. 停止条件

出现以下任一情况立即停止并回报，不继续：

1. 父单数量或内容发生变化（应为 5,057 且零修改）；
2. 出现孤儿切片或重复 `doc_no`；
3. 向量化连续失败达到 `--max-failures`；
4. 出现 `deterministic_fallback` 写入；
5. 单批耗时显著超过 5.5 秒/片（>2 倍）。
