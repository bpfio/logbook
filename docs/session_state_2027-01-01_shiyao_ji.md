# 会话状态 2027-01-01 《失钥记》成稿、发布与邮件送达

## 当前状态

- 长期目标仍为 `paused`（用户指示“验收罗盘即可，不再开始新一轮测试”）。
- 本段会话未开新一轮测试，只做了咨询核查、一篇受命写作、一次博客发布、一次邮件送达。
- 该文只有生成者自检，未做独立评审，不标 validated。

## 咨询核查结论

- 谷歌 Gemini 4 代码被窃有官方确认。2026-12-24 至 25 日，攻击者利用涉员工凭证的漏洞进入独立云测试环境，复制 Gemini 4 Hydrogen 与 Gemini 4 Carbon 部分版本代码副本；谷歌阻断访问，称未见模型篡改、内应、客户或用户或训练数据未授权访问，也未及未发布模型。Alphabet 向 SEC 提交 8-K，已与执法者合作，多家媒体报道 FBI 介入。权重是否被窃，谷歌未说明。
- “OpenAI 源代码被盗”无公开证据。相关事件是 Apple 与 OpenAI 的商业秘密诉讼（硬件信息），以及 Hacktron AI 在漏洞赏金框架内的授权演示。
- 被开源了吗：没有。Hugging Face 上的 gptforfree Gemini 4 GGUF 经 OpenGemini 社区复算为 NumPy default_rng(42) 生成的随机权重；“4.23 TiB”截图无法核实；GitHub 同名仓库为 Rickroll；“非自愿开源”是网络梗。对开源模型的影响未见证据。
- 攻击趋势：判断针对 AI 公司的尝试会增多，现有信息不足以称“泛滥”。Anthropic 同期称拦下类似尝试并宣布 2027 年安全优先。
- 小说工坊可用性：六类古文可写中等偏上；validated 仅在各自固定题范围成立。
- 落盘核对：两库干净并与远端一致；novel-craft 跟踪 1027 个文件，43 个迁移 run 均在库。遗留两项临时汇总脚本 `/tmp/agg_classical_learning.py` 与 `/tmp/agg_classical_advanced.py` 未入仓；大语料按约定不入 Git。

## 《失钥记》成稿

- 题面：就谷歌 AI 源代码被盗一事写一篇优美的古文。
- 模式：`declared_new_classical`；文体：骈散相间体；文末注明“今人拟古新作，非古代文献”。
- 初稿 473 汉字，用户要求再改后定为 438 汉字。改动五处：删无来源的“闭其门”；“号称”改“称得”；“诸家皆警”改设问“所系岂一家哉”；《庄子·胠箧》引文改为述意；删末段训诫，改由“售伪者愈众”收尾。
- 事实与附记：谷歌 2026-12-29 安全公告、美联社 2026-12-30 报道、OpenGemini 社区复算。权重存否未核，文中写“未之及也”。
- 正文本在 novel-craft `docs/新制古文_失钥记_2027-01-01.md`；novel-craft `docs/会话状态_2027-01-01.md` 末尾加了补记。

## 博客发布

| 项 | 内容 |
|---|---|
| URL | https://www.clid.net/2027/01/shiyao-ji.html |
| 标题 | 失钥记 |
| post_id | 4187429565088456220 |
| slug | shiyao-ji |
| 标签 | 古文、AI安全、Gemini |
| 本地文件 | `/home/yupeng/blog/articles/shiyao-ji.md`（front matter 已回填 url） |
| 发布工具 | pblog `publish-post.py`，`--slug shiyao-ji` 两段式 |
| 线上验证 | 通过；标题显示“失钥记 - 开源观察” |
| eman | 未改动（骈散古文不套现代白话去 AI 痕迹规则） |
| 发布日志 | `~/.agents/skills/pblog/scripts/publish.log`，2027-01-01T16:56:01+08:00 |

## 邮件送达

| 项 | 内容 |
|---|---|
| 收件人 | 1290@163.com |
| 发件人 | hixloop@gmail.com |
| 主题 | 失钥记 |
| 时间 | 2027-01-01 17:06 |
| 工具 | himalaya `-a gmail message compose --send` |
| 正文 | 终稿 438 汉字、注记、附记与 clid.net 原文链接 |
| 验证 | Gmail `sent` 邮箱可见（编号 3） |

## 未决

- 《失钥记》未做独立评审或真人读者评价。
- 权重是否被窃、攻击者身份等仍未知。
- `/tmp/agg_classical_learning.py`、`/tmp/agg_classical_advanced.py` 两个汇总脚本仍未入仓。
- 大语料目录 `gushiwen_data`、`novels_txt`、`wikisource_data` 按约定不入 Git。
- 长期目标仍为 `paused`，等用户明确指示再恢复。

## 仓库指针

- novel-craft：先前 `f81fd5d`，本段新增《失钥记》文档与补记后提交（见 `git log`）。
- logbook：本文件所在提交（见 `git log`）。
