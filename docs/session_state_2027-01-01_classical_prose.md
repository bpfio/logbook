# 会话状态 2027-01-01 古文经典深读

本轮补齐十二部经典深读卡，扩容校验链路，把 54 条技法写入 logbook 新数据集 `classical_prose` 并完成向量化。小说工坊改动已提交推送（`6d4f16d`、`82edfcc`）。

## 经典深读卡

| 项目 | 数值 |
|---|---:|
| 经典盘点与深读卡 | 12 部 |
| 技法 | 54 条 |
| 逐字核验例证 | 62 条 |

新增《礼记》《周易》《春秋》《左传》四部深读卡并登记 `curriculum.json`。`validate_classics_distillation.py` 的 `DEEP_WORKS` 扩至十二部，`GUSHIWEN_CATEGORIES` 补《礼记》《春秋》《左传》，并新增《周易》`zhouyi_evidence.json` 逐字校验分支。`build_classical_prose_analysis.py` 的 manifest 清单补 `classics/liji.json`、`classics/zhouyi_evidence.json`、`classics/zhouyi.json`、`classics/chunqiu.json`、`classics/zuozhuan.json`。

## logbook 写入

| 项 | 内容 |
|---|---|
| 数据集 | `classical_prose`（新注册） |
| 记录 | 54 条技法记录，doc_no 取技法 id |
| 向量 | 54/54 embedded，`aliyun_maas`，768 维 |
| 台账 | sys_devlog `nc-20270101-devlog-01`、sys_research `NC-20270101-RESEARCH-01`、sys_task `NC-20270101-TASK01`、session_checkpoint `NC-20270101-CP16` |

payload 保存 work、work_title、technique_id、technique_name、mechanism、use_when、writing_actions、avoid、examples、practice、source_corpus、central_goal。

向量检索验收：`外交辞令 劝说 对方 逐层换位 得失` 首条命中 `zuozhuan-dialogue-persuasion`，得分 0.6525；`借自然物象写品格并收束到行动` 首条命中 `zhouyi-image-action`，得分 0.5482。

## 归并到 novel_knowledge

按“归并到现有数据集”的要求，54 条技法已改写为 `novel_knowledge` 的核对记录，编号 `KN-0065` 至 `KN-0118`，`category=古文技法`。

| 项 | 内容 |
|---|---|
| 数据集 | `novel_knowledge`，由 64 条增至 118 条 |
| 记录 | 54 条，claim_id 与 doc_no 同号 |
| 字段 | statement 写机制与写法，quote 取首条逐字例证，notes 写适用场景、练习、中心目标与出处，tags 带作品、技法 id 与技法名 |
| 向量 | 54/54 embedded，`aliyun_maas`，768 维，失败 0 |
| 旧副本 | `classical_prose` 54 条置为 `cancelled`，`merged_into` 指向对应 `novel_knowledge:KN-xxxx` |
| 数据集说明 | 两个数据集 description 均补归并说明，原 field_schema 与 json_schema 不变 |

检索验收：`外交辞令 劝说 对方 逐层换位 得失` 在 `novel_knowledge` 首条命中 `KN-0107`（0.6567）；`观象取则 天行健 君子以自强不息` 首条命中 `KN-0097`（0.7124）；指定 `classical_prose` 数据集检索返回 0 条。

## 校验与评测

- `python3 scripts/build_classical_prose_analysis.py`：12 works / 12 deep cards / 54 techniques / 62 verified examples
- `python3 scripts/validate_classics_distillation.py`：PASS（works=12, deep_cards=12, source_verification=true, shijing_verification=true）
- `python3 evaluation/check_classical_prose_regression.py`：PASS，12 cases
- `python3 evaluation/check_classical_prose_new_composition.py`：PASS，6 cases
- `python3 scripts/validate_repo.py`：PASS

已落盘的固定题评测证据：

| 题集 | 基线 | 技能版 |
|---|---:|---:|
| 12 题六类文体回归核心分 | 4.079 | 4.618 |
| 6 题今人新制核心分 | 4.233 | 4.431 |
| 6 题今人新制专项 | 3.975 | 4.342 |
| 4 题经典技法后置迁移核心分 | 4.341 | 4.591 |

## 提交

- novel-craft `6d4f16d`：十二部经典深读卡、校验扩容、文档同步
- novel-craft `82edfcc`：新增 `scripts/sync_classical_prose_logbook.py`
- 本文件随后独立提交

## 未决事项

- 《礼记》《周易》《春秋》《左传》尚无专属后置技法迁移题与盲评
- 经典迁移评测只覆盖《诗经》《尚书》《史记》《孙子兵法》四部四题
- 真实读者、古文教师与研究者评价尚未进行
- 来源为网络校录，正式引用需点校本；《周易》文本有繁简异体，需核点校本

## 恢复工作入口

1. `python3 scripts/build_classical_prose_analysis.py`
2. `python3 scripts/validate_classics_distillation.py --source-records /home/yupeng/novel/gushiwen_data/records.jsonl --shijing-markdown /home/yupeng/novel/novels_txt/markdown/诗经.md`
3. `python3 scripts/sync_classical_prose_logbook.py`
4. 检索经典技法用 `novel_knowledge` 的 `category=古文技法` 记录（`KN-0065` 至 `KN-0118`）；`classical_prose` 仅作 cancelled 留档

## 会话终态

本轮会话全部成果已落盘、入库并推送。小说工坊提交 `6d4f16d`、`82edfcc`，本仓库提交 `61d5654` 及随后的终态提交。logbook 会话检查点为 `NC-20270101-CP16`，收尾检查点为 `NC-20270101-CP17`，归并后新增 `NC-20270101-CP18`。长期目标处于 paused，未完成事项见上文。
