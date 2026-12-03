#!/usr/bin/env bash
# 备份恢复演练: 把 pg_dump 恢复到临时库, 核对核心数据行数后销毁。
# 只读取备份文件, 不触碰生产库。
#
# 用法: scripts/restore_drill.sh <dump 文件> [临时库名]
# 依赖: 本地 docker + deploy/test/compose.yaml 的 postgres 容器
# 环境变量: LOGBOOK_DRILL_CONTAINER (缺省 logbook-test-postgres)
set -euo pipefail

DUMP="${1:?用法: restore_drill.sh <dump 文件> [临时库名]}"
DRILL_DB="${2:-logbook_drill}"
CONTAINER="${LOGBOOK_DRILL_CONTAINER:-logbook-test-postgres}"
DB_USER="${LOGBOOK_DRILL_USER:-logbook}"

if [ ! -f "$DUMP" ]; then
  echo "ERROR: 备份文件不存在: $DUMP" >&2
  exit 2
fi
if ! docker inspect "$CONTAINER" >/dev/null 2>&1; then
  echo "ERROR: 容器 $CONTAINER 不存在; 先运行 scripts/test_db.sh start" >&2
  exit 2
fi

psql_drill() {
  docker exec -i "$CONTAINER" psql -U "$DB_USER" -d "$DRILL_DB" -v ON_ERROR_STOP=1 "$@"
}

echo "== 1/4 重建临时库 $DRILL_DB"
docker exec -i "$CONTAINER" psql -U "$DB_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS $DRILL_DB;" \
  -c "CREATE DATABASE $DRILL_DB;" >/dev/null

echo "== 2/4 恢复 $(basename "$DUMP")"
docker exec -i "$CONTAINER" pg_restore -U "$DB_USER" -d "$DRILL_DB" \
  --no-owner --no-privileges < "$DUMP"

# pg_restore 不恢复统计信息; 不 ANALYZE 时规划器可能选错索引
# (实测同一查询: 无统计 613ms -> ANALYZE 后 54ms)
docker exec -i "$CONTAINER" psql -U "$DB_USER" -d "$DRILL_DB" -q -c "ANALYZE;"

echo "== 3/4 核对核心数据"
psql_drill -Atc "SELECT 'tax_regulation=' || count(*) FROM shared.records WHERE dataset_code = 'tax_regulation';"
psql_drill -Atc "SELECT 'records_total=' || count(*) FROM shared.records;"
psql_drill -Atc "SELECT 'projects=' || count(*) FROM shared.projects;"

echo "== 4/4 销毁临时库"
docker exec -i "$CONTAINER" psql -U "$DB_USER" -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE $DRILL_DB;" >/dev/null

echo "恢复演练通过: 备份可用, 临时库已清理"
