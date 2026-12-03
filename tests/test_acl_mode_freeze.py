"""冻结可见性参数面回归测试 (0.8.9)。

语义契约:
- 无任何项目挂组 → 数据面不降权 (acl_mode=open), 全文检索必须命中 GIN 索引;
- 出现项目挂组 → 自动切回 restricted, 数据面 SET ROLE 走 RLS 逐行判定;
- 摘除挂组 → 回到 open 快路径。

背景: RLS 只要挂任何限定条件, 规划器就会放弃 idx_records_tsv 改走全扫
(实测 16,330 行 47ms -> 970ms 热 / 13s 冷), 故用执行计划断言锁住该行为。
"""

import pytest

pytestmark = pytest.mark.integration

from logbook.db import db

PROBE_PROJECT = "acl_freeze_probe"
PROBE_GROUP = "acl_freeze_group"
SEED_ROWS = 20000

PLAN_SQL = """
EXPLAIN (ANALYZE, COSTS OFF)
SELECT id FROM shared.records
WHERE project_id = $1
  AND dataset_code = 'tax_regulation_article'
  AND status <> 'cancelled'
  AND tsv_content @@ plainto_tsquery('simple', '契税')
ORDER BY ts_rank_cd(tsv_content, plainto_tsquery('simple', '契税')) DESC,
         event_date DESC, id DESC
LIMIT 50
"""


async def _cleanup():
    await db.close()
    spool = await db._acquire_system()
    async with spool.acquire() as conn:
        # 可见性模式是全局的: 只要存在任何挂组, 整个数据面就切回 restricted。
        # 隔离库内清空挂组, 保证"无挂组 = 开放态"这个前提可复现。
        # (其它集成用例在各自 setup 中会重新建组/挂组, 不受影响。)
        await conn.execute("DELETE FROM shared.project_groups")
        await conn.execute(
            "DELETE FROM shared.records WHERE project_id = $1", PROBE_PROJECT
        )
        await conn.execute(
            "DELETE FROM shared.projects WHERE schema_name = $1", PROBE_PROJECT
        )
        await conn.execute(
            "DELETE FROM shared.groups WHERE group_name = $1", PROBE_GROUP
        )
        await conn.execute(f'DROP SCHEMA IF EXISTS "{PROBE_PROJECT}" CASCADE')
    await db.refresh_acl_mode()


async def _seed():
    spool = await db._acquire_system()
    async with spool.acquire() as conn:
        await conn.execute(
            "INSERT INTO shared.datasets(code, name, category) VALUES "
            "('tax_regulation_article', '条款级', 'legal') ON CONFLICT DO NOTHING"
        )
        await conn.execute(
            "INSERT INTO shared.projects(slug, title, schema_name) VALUES "
            "($1, '冻结探针', $1) ON CONFLICT DO NOTHING",
            PROBE_PROJECT,
        )
        await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{PROBE_PROJECT}"')
        await conn.execute(
            """
            INSERT INTO shared.records
                (project_id, dataset_code, doc_no, entity_name, event_date, payload)
            SELECT $1, 'tax_regulation_article', 'PROBE-' || g, '探针',
                   DATE '2018-01-01' + (g % 900),
                   jsonb_build_object(
                       'text',
                       (CASE WHEN g % 2000 = 0 THEN '契税 计税依据 成交价格'
                             ELSE '增值税 企业所得税 征管口径' END)
                       || ' ' || g || repeat(' 征管口径说明文字', 12)
                   )
            FROM generate_series(1, $2) AS g
            """,
            PROBE_PROJECT,
            SEED_ROWS,
        )
        await conn.execute("ANALYZE shared.records")


async def test_01_open_mode_keeps_gin_index():
    await _cleanup()
    await db.ensure_acl_bootstrap()
    await db.ensure_principal("agy", is_admin=True)
    await _seed()

    assert await db.refresh_acl_mode() == "open"

    await db.connect()
    async with db._pool.acquire() as conn:
        assert await conn.fetchval("SELECT current_user") != "lb_u_agy", (
            "开放态不应 SET ROLE, 否则 RLS 会把检索挤离 GIN 索引"
        )
        assert await conn.fetchval(
            "SELECT current_setting('logbook.acl_mode', true)"
        ) == "open"
        plan = "\n".join(row[0] for row in await conn.fetch(PLAN_SQL, PROBE_PROJECT))

    assert "idx_records_tsv" in plan, plan


async def test_02_grant_switches_to_restricted_and_revoke_restores_open():
    await db.ensure_acl_bootstrap()
    await db.ensure_principal("agy", is_admin=True)

    await db.create_group(PROBE_GROUP, "冻结探针群组", "agy")
    await db.grant_group_project(PROBE_GROUP, PROBE_PROJECT, "agy")
    assert db._acl_mode == "restricted"

    await db.connect()
    async with db._pool.acquire() as conn:
        assert await conn.fetchval("SELECT current_user") == "lb_u_agy"

    await db.revoke_group_project(PROBE_GROUP, PROBE_PROJECT, "agy")
    assert db._acl_mode == "open"
    await _cleanup()
