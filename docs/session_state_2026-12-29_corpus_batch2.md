# novel_corpus 第二批语料入库与向量补齐（2026-12-29）

## 来源

`/srv/ftp/novel-upload/incoming` 共 42 个文件：41 本书 + 1 个 exe 安装包
（ima.copilot，忽略）。其中 20 本与已入库语料重复未重写，21 本为新书。

新增书目（book_id 从 NC-B23 起顺延到 NC-B43）：
丘吉尔传、东周列国志、唐诗三百首、屈子传、张居正、成吉思汗、战争与和平、
春秋左氏传、朱元璋传、林肯传、民国演义、汉武帝传、清史演义、罗斯福传、
聊斋志异、说唐全传、资治通鉴、道德经、释迦牟尼传、金刚经、白话史记。

## 转换

- `/home/yupeng/novel/novels_txt/convert_to_md.py` 的 BOOK_SPECS 追加 21 条，
  原 22 本顺序不变（book_id 稳定）。
- 新增切章模式：tangshi、lincoln、zizhi、zuozhuan、zhangjuzheng、
  shuotang、liaozhai、jingang、shiji。
- 产出 normalized_txt 43 个、markdown 43 个、conversion_manifest.tsv 43 行。
- 新书大多为 UTF-8；白话史记为 GB18030。

## 入库

- `logbook_ingest_parallel.py`（8 worker、chunk 5）上传 3612 条新记录，
  进度文件 `/tmp/novel_corpus_progress.json` 7787 → 11399。
- 期间首次启动的上传进程被会话结束带停（进度 8087），用 setsid 重跑续上。
- 入库后总量：11399 条 / 36,970,259 字符 / 43 部作品。

## 向量补齐

- 沿用容器内 `/app/data/nc_embed_driver.py` + 宿主
  `/share/CACHEDEV1_DATA/Container/logbook/nc_embed_watchdog.sh`，
  8 并发、batch 24、断点续跑。
- 16:33:57 启动（missing 3612），18:53:03 完成（driver rc=0）。
- 最终：11399 ready / 0 failed / 0 missing；全部 768 维、范数 1.0。
- 语义检索验收：`record_search`「资治通鉴 赤壁之战 孙权 刘备 曹操」→
  `semantic_vector` 首条命中《资治通鉴》汉纪赤壁段落，score 0.6827。
