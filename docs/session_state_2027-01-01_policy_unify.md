# 会话状态 2027-01-01 晋升门槛口径统一

`evaluation/validation_policy.md` 原写“技能侧平均分不低于基线，且至少一个任务提升达到 0.5 分”，与 `classical_prose_genre_rubrics.json` 的 `pass_policy.skill_version_rule`（“至少一个核心维度提升 0.5 分”）不一致。ext5-v2 的 CL-024 单题 +0.650 撞上了这一冲突。

已改为“至少一个核心维度提升达到 0.5 分（按该评测评分表的核心维度平均分计算；单题提升不单独作为晋升依据）”，并补一条口径说明，声明与 `aggregate.json` 的 `at_least_one_core_dimension_gain_0_5` 一致，且 ext5-v2 的 CL-024 单题提升不计为通过。

既往所有 validated 记录都符合维度口径（regression final-v3、post-draft 四题、ext4、ext2、ext6），新口径不改变任何历史结论。

## 提交

- novel-craft `43b5ab1`
