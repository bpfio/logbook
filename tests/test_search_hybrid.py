"""混合检索 (向量 + 全文 RRF) 与时效加权集成测试。

覆盖:
1. 旧路径只返回向量命中, 文号类全文命中被丢弃;
2. 混合路径同时纳入两通道, search_mode 显式回显 hybrid_rrf;
3. 已废止法规按 validity 降权排在现行有效之后;
4. min_score 以可解释分数过滤, 不因融合分数失真。
"""

import uuid

import pytest

from logbook.db import db
from logbook.models import DataRecord

pytestmark = pytest.mark.integration

PROJECT = "test_proj"
DATASET = "tax_regulation"


def _unit(i: int) -> list[float]:
    vec = [0.0] * 768
    vec[i] = 1.0
    return vec


async def _seed():
    await db.connect()
    spool = await db._acquire_system()
    async with spool.acquire() as conn:
        await conn.execute(
            "DELETE FROM shared.records WHERE project_id = $1 AND dataset_code = $2 "
            "AND (doc_no LIKE '法规-%' OR doc_no LIKE '旧公告-%' OR doc_no LIKE '税总货劳函%')",
            PROJECT,
            DATASET,
        )
    tag = uuid.uuid4().hex[:8]
    current = f"法规-{tag}"
    abolished = f"旧公告-{tag}"
    doc_no_only = f"税总货劳函〔2026〕{tag[:4]}号"

    await db.bulk_upsert_records(
        [
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=current,
                entity_name="测试机关",
                payload={"title": current, "body": "增值税税率与征收率按法定标准执行。", "validity": "in_force"},
                embedding=_unit(0),
            ),
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=doc_no_only,
                entity_name="国家税务总局",
                payload={"title": doc_no_only, "body": "出口退税率文库更新有关事项。"},
                embedding=_unit(1),
            ),
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=abolished,
                entity_name="测试机关",
                payload={
                    "title": abolished,
                    "body": "增值税税率与征收率按法定标准执行。",
                    "validity": "abolished",
                    "abolish_date": "2020-01-01",
                },
                embedding=_unit(0),
            ),
        ]
    )
    return current, abolished, doc_no_only


@pytest.mark.asyncio
async def test_hybrid_recovers_fulltext_only_hits_and_boosts_validity():
    current, abolished, doc_no_only = await _seed()
    query_vec = _unit(0)

    # 向量通道只取 2 条 (两条余弦=1.0 的记录), 纯全文命中的文号记录被挡在向量 Top-N 之外
    legacy = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_vector=query_vec,
        query_text="税总货劳函",
        limit=2,
    )
    legacy_docs = [r["doc_no"] for r in legacy]
    assert doc_no_only not in legacy_docs, "旧路径只走向量, 不应包含纯全文命中"

    rows, mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_vector=query_vec,
        query_text="税总货劳函",
        limit=10,
        return_mode=True,
        search_mode="hybrid",
    )
    docs = [r["doc_no"] for r in rows]
    assert mode == "hybrid_rrf"
    assert doc_no_only in docs, "混合路径必须纳入全文通道命中"
    assert all("rank_score" in r for r in rows)

    # 时效加权: 同向量同分数下, 已废止法规必须排在现行有效之后
    assert docs.index(current) < docs.index(abolished)
    by_doc = {r["doc_no"]: r for r in rows}
    assert by_doc[abolished]["score"] < by_doc[current]["score"]

    # 全文单通道
    text_only, text_mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_text="税总货劳函",
        limit=10,
        return_mode=True,
        search_mode="fulltext",
    )
    assert text_mode == "fulltext_fallback"
    assert [r["doc_no"] for r in text_only] == [doc_no_only]

    # min_score 过滤基于可解释分数: 已废止 0.85 分被 0.9 门限挡掉
    strict = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_vector=query_vec,
        limit=10,
        min_score=0.9,
        search_mode="hybrid",
    )
    assert abolished not in [r["doc_no"] for r in strict]


@pytest.mark.asyncio
async def test_forced_semantic_without_vector_returns_empty_not_browse():
    """嵌入降级时强制 semantic 必须返回空并标注 unavailable, 不得倾泻全表。"""
    await _seed()
    rows, mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_text="小规模纳税人免征增值税",
        query_vector=None,
        limit=10,
        return_mode=True,
        search_mode="semantic",
    )
    assert rows == []
    assert mode == "unavailable"
