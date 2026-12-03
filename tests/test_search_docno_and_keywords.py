"""文号精确通道与多关键词覆盖度加权测试。

覆盖两个真实缺陷:
1. 文号查询在混合检索中被向量近邻挤到看不见;
2. 中文 simple 分词整句成一个 lexeme, 全文通道对空格分隔的多关键词近乎失效,
   改在已召回候选内按命中词占比加权 (不做全库子串扫描)。
"""

import uuid

import pytest

from logbook.db import db, doc_number_variants, keyword_tokens, looks_like_doc_number
from logbook.models import DataRecord

PROJECT = "test_proj"
DATASET = "tax_regulation_article"


def _unit(i: int) -> list[float]:
    vec = [0.0] * 768
    vec[i] = 1.0
    return vec


@pytest.mark.parametrize(
    "text,expected",
    [
        ("财税〔2019〕13号", True),
        ("财税[2019]13号", True),
        ("国家税务总局公告2021年第28号", True),
        ("小微企业月销售额多少以下免征增值税", False),
        ("研发费用加计扣除比例是多少", False),
        ("", False),
    ],
)
def test_looks_like_doc_number(text, expected):
    assert looks_like_doc_number(text) is expected


def test_doc_number_variants_normalizes_brackets_and_spaces():
    variants = doc_number_variants(" 财税 [2019] 13号 ")
    assert "财税[2019]13号" in variants
    assert "财税〔2019〕13号" in variants
    assert len(variants) == len(set(variants))
    assert doc_number_variants("   ") == []


def test_keyword_tokens_only_for_spaced_queries():
    assert keyword_tokens("小微企业 增值税 免税") == ["小微企业", "增值税", "免税"]
    assert keyword_tokens("小微企业月销售额多少以下免征增值税") == []
    assert keyword_tokens("a 增值税") == []


async def _seed_docno() -> tuple[str, str]:
    """写入一条带片段的文号法规 + 若干向量强相关的干扰记录。"""
    await db.connect()
    spool = await db._acquire_system()
    tag = uuid.uuid4().hex[:4]
    target_parent = f"税总货劳函〔2026〕{tag}号"
    target_chunk = f"{target_parent}#A001"
    async with spool.acquire() as conn:
        await conn.execute(
            "DELETE FROM shared.records WHERE project_id=$1 AND dataset_code=$2 "
            "AND (doc_no LIKE '干扰-%' OR doc_no LIKE '税总货劳函〔2026〕%')",
            PROJECT,
            DATASET,
        )

    records = [
        DataRecord(
            project_id=PROJECT,
            dataset_code=DATASET,
            doc_no=target_chunk,
            entity_name="国家税务总局",
            payload={
                "title": "出口退税率文库更新",
                "body": "出口退税率文库有关事项。",
                "parent_doc_no": target_parent,
            },
            embedding=_unit(7),
        )
    ]
    for i in range(12):
        records.append(
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=f"干扰-{tag}-{i:02d}",
                entity_name="测试机关",
                payload={"title": f"干扰{i}", "body": "与查询向量高度相近的干扰记录。"},
                embedding=_unit(0),
            )
        )
    await db.bulk_upsert_records(records)
    return target_parent, target_chunk


@pytest.mark.integration
@pytest.mark.asyncio
async def test_docno_query_ranks_exact_document_first():
    parent, chunk = await _seed_docno()
    # 半角方括号写法, 且给一个指向干扰记录的向量 (余弦=1.0 的强干扰)
    query = parent.replace("〔", "[").replace("〕", "]")
    rows, mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_vector=_unit(0),
        query_text=query,
        limit=5,
        return_mode=True,
    )
    docs = [r["doc_no"] for r in rows]
    assert docs[0] == chunk, f"文号精确命中必须排首位, 实际: {docs}"
    assert "exact" in rows[0]["channels"]
    assert mode == "hybrid_rrf"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_multi_keyword_query_boosts_keyword_coverage():
    """同余弦分数下, 命中更多关键词的候选必须排前面。"""
    await db.connect()
    spool = await db._acquire_system()
    tag = uuid.uuid4().hex[:4]
    async with spool.acquire() as conn:
        await conn.execute(
            "DELETE FROM shared.records WHERE project_id=$1 AND dataset_code=$2 AND doc_no LIKE $3",
            PROJECT,
            DATASET,
            f"KW-{tag}-%",
        )
    await db.bulk_upsert_records(
        [
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=f"KW-{tag}-01",
                entity_name="测试机关",
                payload={"title": "增值税税率", "body": "增值税税率按法定标准执行。"},
                embedding=_unit(20),
            ),
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=f"KW-{tag}-02",
                entity_name="测试机关",
                payload={"title": "免税政策", "body": "小微企业免征增值税政策。"},
                embedding=_unit(20),
            ),
        ]
    )
    rows, mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_vector=_unit(20),
        query_text="小微企业 免税 增值税",
        limit=5,
        return_mode=True,
    )
    docs = [r["doc_no"] for r in rows if r["doc_no"].startswith(f"KW-{tag}-")]
    assert docs[:2] == [f"KW-{tag}-02", f"KW-{tag}-01"], f"关键词覆盖度高的应排前: {docs}"
    by_doc = {r["doc_no"]: r for r in rows}
    assert by_doc[f"KW-{tag}-02"]["keyword_coverage"] > by_doc[f"KW-{tag}-01"]["keyword_coverage"]
    assert mode in ("semantic_vector", "hybrid_rrf")
