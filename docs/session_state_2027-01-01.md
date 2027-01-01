# 会话状态 2027-01-01

本会话完成 embedding 模型切换、向量文本身份修正、同步重嵌入工具、Batch File 重嵌入工具、QNAP 生产部署和验收。生产服务继续以 768 维 pgvector 存储向量，检索来源标签改为 `aliyun_maas`。

代码与配置模板提交为 `7822335`。本状态文档随后独立提交。

## 模型与配置

模型名为 `qwen3.7-text-embedding-flash`，目标维度为 768。生产使用 OpenAI-compatible embeddings 接口，地址、API Key 和其他秘密配置只保存在生产环境文件，Git 示例文件使用 `example.com` 保留域名。

代码变化如下。

| 位置 | 作用 |
|---|---|
| `src/logbook/vector.py` | 支持可配置真实来源标签，按 `EMBEDDING_SEND_DIMENSIONS` 显式发送 `dimensions=768` |
| `src/logbook/normalizer.py` | 向量文本哈希纳入 `EMBEDDING_MODEL_NAME` 与 `EMBEDDING_DIM`，模型或维度变化时必须重新嵌入 |
| `scripts/reembed_current_model.py` | 按当前模型配置同步重算已有向量，并补齐目标数据集 |
| `scripts/reembed_batch_file.py` | 制备 JSONL、提交 OpenAI-compatible files 与 batches、按记录哈希回写结果 |
| `deploy/qnap/.env.example` | 说明新模型、维度、来源标签和 OpenAI-compatible 配置项 |

相关新增断言覆盖模型变化导致哈希变化、维度变化导致哈希变化，以及嵌入请求包含 `dimensions=768`。

## 正式 Batch File 重嵌入

正式任务按 `custom_id` 对应 logbook 记录 ID，只把成功响应回写到数据库。提交范围为已有向量的有效记录，以及 `novel_craft.gushiwen_corpus` 全部有效记录。

| 项目 | 数值 |
|---|---:|
| 正式请求 | 116,451 |
| 上传批次 | 12 |
| 失败请求 | 0 |
| 实际输入 tokens | 101,857,607 |
| Batch 输入单价 | 0.063 元/百万 tokens |
| 核心 token 费用 | 6.42 元 |

费用由生产接口回传的输入 token 总量按用户给定 Batch 价格计算。临时 smoke 请求不计入上表，也没有混入正式请求数或核心费用。

## 数据库验收

生产库只读查询结果如下。

| 范围 | 结果 |
|---|---:|
| 有效记录 | 119,013 |
| 已有向量 | 117,207 |
| 无向量 | 1,806 |
| 古诗文网有效记录 | 57,802 |
| 古诗文网新模型向量 | 57,802 |

无向量的 1,806 条属于此前没有纳入目标重嵌入范围的有效系统记录，它们不包含在 116,451 条正式 batch 请求内。古诗文网目标范围已全部完成。

## 生产部署与验收

生产镜像为 `logbook:0.9.5-aliyun-20261231`，旧镜像 `logbook:0.9.5-ginfix-00cd3d7` 已保留。生产配置为 PostgreSQL 共享内存增加 `shm_size: 1g`，Compose 模板也已同步。

验收证据如下。

- `logbook-app` 与 `logbook-postgres` 均运行。
- `/health` 返回 HTTP 200。
- 新检索响应返回 `embedding_source=aliyun_maas`。
- 语义查询“四六骈文、对偶句式”命中《滕王阁序》。
- `idx_records_vector_hnsw`、`idx_records_text_trgm`、`idx_records_tsv`、`idx_records_payload` 四个索引均已重建，`indisvalid=true`。
- 部署后没有后台采集或向量回填进程继续运行。

按用户明确指示，没有创建数据库备份。配置变更前保留了本机配置备份。旧镜像可以用于应用代码回滚，但不同模型生成的 768 维向量位于不同语义空间。需要恢复旧模型检索兼容性时，仍须使用旧模型重新嵌入，不能只切镜像。

## 测试

相关嵌入单测结果为 **21 passed**。

生产切换相关完整非集成测试命令如下。

```bash
.venv/bin/pytest -q -m 'not integration' --ignore=tests/test_embed_chunks_script.py
```

结果为 **174 passed, 41 deselected**。`tests/test_embed_chunks_script.py` 在当前 pytest 导入路径下会触发既有的 `ModuleNotFoundError: scripts`，本次改动没有修改该测试或该导入路径，因此用 `--ignore` 明确记录，未把该文件算作通过。

## 已知限制与交接

- 1,806 条原先不在目标范围的系统记录仍无向量。
- Batch File 和同步重嵌入脚本已在本地仓库版本化。当前生产镜像的阶段验收通过容器内脚本文件完成，后续常规镜像构建需要把这些脚本纳入构建产物。
- 生产环境文件是当前秘密配置的唯一存放位置，仓库示例不得填入真实域名、API Key、数据库密码或主机凭据。
- 旧应用镜像可回滚代码。向量空间兼容性受模型身份约束，换回旧模型时须重新生成向量。

## 恢复工作入口

1. 读取 `docs/DEVLOG.md` 与本文档。
2. 运行 `.venv/bin/pytest -q -m 'not integration' --ignore=tests/test_embed_chunks_script.py`。
3. 查看 `scripts/reembed_batch_file.py --help`，在隔离环境中复核文件制备与回写流程。
4. 需要处理剩余无向量记录时，先确认其数据集、文本提取结果和成本预算，再扩大目标范围。
5. 搜索响应的 `embedding_source` 应为 `aliyun_maas`。如果标签或向量空间发生切换，应同步更新模型身份哈希并执行可恢复重嵌入。
