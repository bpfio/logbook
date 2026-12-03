"""单用户模式回归测试 (0.9.0)。

契约:
- 六张事实/元数据表的行级安全全部关闭 (表、数据、策略保留);
- 数据面以登录属主直连, 不 SET ROLE (身份只做审计标注);
- 数据量足够时全文检索必须命中 idx_records_tsv。

背景: RLS 只要挂限定条件, 规划器就放弃 GIN 索引改走全扫
(16,330 行 47ms -> 970ms 热 / 13s 冷), 单用户下没有任何收益。
"""

import pytest

pytestmark = pytest.mark.integration

from logbook.db import db

RLS_TABLES = (
    "records",
    "projects",
    "devlogs",
    "researches",
    "file_leases",
    "agent_messages",
)
PROBE_PROJECT = "single_user_probe"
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
        await conn.execute("DELETE FROM shared.records WHERE project_id = $1", PROBE_PROJECT)
        await conn.execute("DELETE FROM shared.projects WHERE schema_name = $1", PROBE_PROJECT)
        await conn.execute(f'DROP SCHEMA IF EXISTS "{PROBE_PROJECT}" CASCADE')


async def test_01_rls_disabled_on_all_tables():
    await db.connect()
    async with db._pool.acquire() as conn:
        for table in RLS_TABLES:
            enabled = await conn.fetchval(
                "SELECT relrowsecurity FROM pg_class WHERE oid = to_regclass($1);",
                f"shared.{table}",
            )
            assert enabled is False, f"{table} 仍启用 RLS"


async def test_02_data_plane_runs_as_owner_without_set_role():
    db.identity = "single_user_probe_agent"
    db._identity_active = True
    await db.close()
    await db.connect()
    async with db._pool.acquire() as conn:
        current_user = await conn.fetchval("SELECT current_user;")
        agent = await conn.fetchval("SELECT current_setting('logbook.agent', true);")
    assert not str(current_user).startswith("lb_u_"), f"不应降权到角色: {current_user}"
    assert agent == "single_user_probe_agent", "身份应仅写入审计标注"


async def test_03_fulltext_uses_gin_index():
    await _cleanup()
    spool = await db._acquire_system()
    async with spool.acquire() as conn:
        await conn.execute(
            "INSERT INTO shared.datasets(code, name, category) VALUES "
            "('tax_regulation_article', '条款级', 'legal') ON CONFLICT DO NOTHING"
        )
        await conn.execute(
            "INSERT INTO shared.projects(slug, title, schema_name) VALUES "
            "($1, '单用户探针', $1) ON CONFLICT DO NOTHING",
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

    await db.close()
    await db.connect()
    async with db._pool.acquire() as conn:
        plan = "\n".join(row[0] for row in await conn.fetch(PLAN_SQL, PROBE_PROJECT))

    assert "idx_records_tsv" in plan, plan
    await _cleanup()
