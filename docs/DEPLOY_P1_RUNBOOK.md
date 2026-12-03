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
