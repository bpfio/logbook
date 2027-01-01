# 会话状态 2027-01-01 经典迁移评测扩展

本轮把经典技法迁移评测从四题扩到八题，为《礼记》《周易》《春秋》《左传》各补一道固定题（CL-005 至 CL-008），并为扩展四题完成三轮盲评迭代。小说工坊提交 `8ede89d`。

## 新增四题

| 练习 | 经典 | 技法 | 文体 |
|---|---|---|---|
| CL-005 共井记 | 礼记 | 往来的双向义务 | 骈散相间 |
| CL-006 青溪堰论 | 周易 | 穷变通久 | 史论 |
| CL-007 南冈岁时记 | 春秋 | 时令骨架与以序相衬 | 笔记 |
| CL-008 砚泉遗稿序 | 左传 | 立德立功立言 | 序跋 |

初稿由独立上下文只读题面写成。后置修订只读对应经典卡，用一至两条动作做局部改写。每轮盲评由两名全新上下文评审完成，A/B 映射密封。

## 三轮结果

| 轮次 | 目录 | 核心均分 | 决策 |
|---|---|---|---|
| 第一轮 | `2027-01-01_post-draft-ext` | 4.347 → 4.481 | `positive_transfer_below_promotion_gate` |
| 第二轮 | `2027-01-01_post-draft-ext-v2` | 4.347 → 4.594 | `candidate_with_one_case_regression` |
| 第三轮 | `2027-01-01_post-draft-ext-v3` | 4.138 → 4.472 | `validated_for_fixed_technique_transfer_benchmark_ext4` |

第一轮没有核心维度达到 0.5 门槛。第二轮总门槛通过，但 CL-008 单题回落 0.112，未宣布通过。第三轮针对第二轮评审问题再修，由 R27、R28 盲评，四题逐题上升，CL-006 +0.700、CL-007 +0.525，句法 +0.562、用词 +0.750、自然融合 +0.500，全部晋升门槛通过，硬门槛零失败。三轮评审不同，绝对分不跨轮比较。

## 校验

- `python3 scripts/validate_classics_distillation.py --source-records ...`：PASS（works=12, source_verification=true, shijing_verification=true）
- `python3 scripts/validate_repo.py`：PASS
- `scripts/validate_classics_distillation.py` 的 `TRANSFER_WORKS` 扩到八部，`RUN_CASE_SCOPES` 增三条扩展轮次

## 未决

- 大学、中庸、论语、孟子尚无专属迁移题
- 真实读者评审、古籍点校本核验未做
- 结论只适用于 CL-005 至 CL-008 固定四题与后置应用流程
