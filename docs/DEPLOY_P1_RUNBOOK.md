# P1 部署与回滚手册（2026-12-03）

> 适用：`logbook:0.8.1-p1` → QNAP 生产双容器。
> 前置：已批准部署；数据库基线备份 `backups/logbook_20261203_1045_pre_chunk.dump` 已校验。

## 一、变更内容

- 嵌入：伪向量默认禁用、失败带 reason、查询向量 LRU、超时默认 12 秒
- 检索：`search_mode` 回显 `embedding_source` / `embedding_reason`
- 运维：`logbook doctor` 增加嵌入探针
- 写入：`bulk_upsert_records` 子记录幂等
- 减法：信箱/租约工具标注 DEPRECATED，简报不再输出未读计数

## 二、部署步骤

```bash
# 1. 本地导出镜像并通过 SSH 载入 NAS
docker save logbook:0.8.1-p1 | ssh admin@<nas-host> \
  '/share/CACHEDEV1_DATA/.qpkg/container-station/bin/docker load'

# 2. 备份并切换 image 标签
ssh admin@<nas-host> 'cd /share/CACHEDEV1_DATA/Container/logbook && \
  cp -p compose.yaml compose.yaml.bak_p1 && \
  sed -i "s#image: logbook:0.8.1#image: logbook:0.8.1-p1#" compose.yaml'

# 3. 双容器协同重建（必须 down/up，避免 netns 脱节）
ssh admin@<nas-host> 'export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin; \
  cd /share/CACHEDEV1_DATA/Container/logbook && docker compose down && docker compose up -d'

# 4. 验收
ssh sysadmin@<logbook-ip> 'logbook doctor'
# 期望: 向量嵌入 spark_maas 就绪；PostgreSQL 连接成功
```

## 三、验收判据

1. `docker ps` 两容器 Up，无重启；
2. `logbook doctor` 显示 `spark_maas` 与 768 维；
3. `record_search`（短问句）返回 `embedding_source=spark_maas`；
4. 抽查 3 条法规标题查询，得分 > 0.7。

## 四、回滚

```bash
ssh admin@<nas-host> 'cd /share/CACHEDEV1_DATA/Container/logbook && \
  sed -i "s#image: logbook:0.8.1-p1#image: logbook:0.8.1#" compose.yaml && \
  export PATH=$PATH:/share/CACHEDEV1_DATA/.qpkg/container-station/bin && \
  docker compose down && docker compose up -d'
```

数据回滚（仅在切片已写入且需撤销时）：

```bash
python scripts/rollback_chunks.py --mode cancel --confirm   # 推荐
# 或物理删除: --mode delete --confirm（需再次确认并先备份）
```

数据库级回滚：使用 `backups/logbook_20261203_1045_pre_chunk.dump` 恢复到独立库验证后再切换，禁止直接覆盖生产库。

---

## 增量部署 0.8.2（仪器 + 排序整改，待批准）

变更内容：`logbook eval` 子命令、混合检索 RRF、时效加权、HNSW 计划修复、RLS 单点断言、可选精排。
**无新增迁移**（RLS 只做断言），因此升级路径不含 DDL 变更，回滚只需回退镜像。

### 1. 构建与载入

```bash
docker build -t logbook:0.8.2 .
docker save logbook:0.8.2 | gzip > logbook-0.8.2.tar.gz
# 上传到 NAS 后
docker load -i logbook-0.8.2.tar.gz
```

### 2. 切换（必须双容器 down/up，避免 netns 脱节）

```bash
cd /share/CACHEDEV1_DATA/Container/logbook
cp compose.yaml compose.yaml.bak.$(date +%Y%m%d%H%M)
sed -i "s#image: logbook:0.8.1-p1#image: logbook:0.8.2#" compose.yaml
docker compose down && docker compose up -d
docker ps --format '{{.Names}}\t{{.Status}}'
```

### 3. 验收（逐条留证据）

```bash
ssh <host> 'logbook doctor'                     # 期望: spark_maas 768 维 + RLS 4 条
logbook eval --dataset tax_regulation --candidates 50            # 期望 recall@5 >= 0.75
logbook eval --dataset tax_regulation --candidates 50 --search-mode hybrid   # 对比是否提升
logbook eval --dataset tax_regulation --candidates 50 --min-recall 0.8 --min-mrr 0.6  # 验收门: 未达标退出码 3
```

`hybrid` 若在 20 条金标上优于 `legacy`（recall@5 提升且 MRR 不降），再把 MCP 层默认值切换为 hybrid；
否则保留 legacy 作为默认，hybrid 由调用方显式开启。

### 3.1 环境变量清单（全部只放 NAS `.env`，不入仓、不入日志）

| 变量 | 缺省 | 说明 |
|---|---|---|
| `EMBEDDING_TIMEOUT` | 40 | 星火嵌入读超时（慢模型响应曾实测 24~30s，低于该范围会被误判为失败） |
| `EMBEDDING_CONNECT_TIMEOUT` | 5 | TCP/TLS 建连超时；建连超时、读超时和连接错误按 `EMBEDDING_RETRY_ATTEMPTS` 重试 |
| `SPARK_API_KEY` | — | 星火嵌入密钥（生产必需） |
| `RERANK_API_KEY` | — | 精排密钥；**轮换后再写入**，未配置时 `rerank=true` 自动降级保留原序 |
| `RERANK_MODEL` | `xop3qwen8breranker` | 精排模型 |
| `LOGBOOK_VALIDITY_PENALTY` | 0.85 | 已废止/失效法规降权系数 |
| `LOGBOOK_AUTHORITY_PENALTY` | 0.95 | 政策指引/公报汇编降权系数（`effect_level=other`） |
| `LOGBOOK_HYBRID_FULLTEXT_WEIGHT` | 0.5 | 混合检索中全文通道权重 |

**精排链路已验证（本地假服务，2026-12-03）**：把 `RERANK_ENDPOINT` 指向本地 mock，
`record_search(rerank=true)` 端到端返回 `rerank=true`、按 `0.4*原分 + 0.6*精排分` 重排、
并回显 `rerank_score`；关闭开关时 `rerank=false` 且顺序不变。
因此密钥轮换后只需填入 `.env` 并重启，无需再改代码；精排失败会自动保留原序（不会丢结果）。

### 4. 回滚

```bash
sed -i "s#image: logbook:0.8.2#image: logbook:0.8.1-p1#" compose.yaml
docker compose down && docker compose up -d
```
