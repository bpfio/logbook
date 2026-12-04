"""文号精确通道与多关键词覆盖度加权测试。

覆盖两个真实缺陷:
1. 文号查询在混合检索中被向量近邻挤到看不见;
2. 中文 simple 分词整句成一个 lexeme, 全文通道对空格分隔的多关键词近乎失效,
   改在已召回候选内按命中词占比加权 (不做全库子串扫描)。
"""

import uuid

import pytest

from logbook.db import (
    db,
    doc_number_variants,
    keyword_tokens,
    law_name_variants,
    looks_like_doc_number,
    trgm_tokens,
)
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


def test_trgm_tokens_drops_short_tokens_and_wildcards():
    """pg_trgm 对 <3 字符的 LIKE 模式抽不出三元组, 2 字词必须留在向量/全文通道。"""
    assert trgm_tokens("小微企业 增值税 免税") == ["小微企业", "增值税"]
    assert trgm_tokens("增值税 免税") == []
    assert trgm_tokens("免税 政策") == []
    tokens = trgm_tokens("月销售额10万 增值税 5% 小微企业 a_b 50%")
    assert "月销售额10万" in tokens
    assert all("%" not in t and "_" not in t and "\\" not in t for t in tokens)


def test_trgm_tokens_prefers_long_tokens_and_caps_count():
    tokens = trgm_tokens("甲乙丙丁 甲乙丙 甲乙 增值税 消费税 印花税 关税 房产税")
    assert len(tokens) == 4
    assert tokens[0] == "甲乙丙丁"
    assert all(len(t) >= 3 for t in tokens)


def test_law_name_variants_normalizes_short_names():
    assert law_name_variants("税收征管法对滞纳金怎么规定") == ["税收征收管理法"]
    assert law_name_variants("征管法滞纳金") == ["税收征收管理法"]
    assert law_name_variants("个税法里子女教育怎么扣") == ["个人所得税法"]
    # 非具名法规查询不应触发标题通道 (零额外 SQL)
    assert law_name_variants("小微企业所得税优惠政策") == []
    assert law_name_variants("") == []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_chinese_multi_keyword_hits_trgm_channel():
    """中文多关键词必须走 pg_trgm 通道召回 (simple 分词对该类查询零命中)。"""
    await db.connect()
    tag = uuid.uuid4().hex[:4]
    await db.bulk_upsert_records(
        [
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=f"TG-{tag}-01",
                entity_name="测试机关",
                payload={"text": "小微企业月销售额10万元以下的增值税小规模纳税人, 免征增值税。"},
            ),
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=f"TG-{tag}-02",
                entity_name="测试机关",
                payload={"text": "企业所得税汇算清缴申报期限为次年五月底。"},
            ),
        ]
    )
    rows, mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_text="小微企业 增值税 免税",
        limit=5,
        return_mode=True,
    )
    assert rows, "中文多关键词查询必须召回记录"
    assert rows[0]["doc_no"] == f"TG-{tag}-01"
    assert "trgm" in rows[0]["channels"]
    assert mode in {"trgm_keyword", "hybrid_rrf"}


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


@pytest.mark.integration
@pytest.mark.asyncio
async def test_law_short_name_query_ranks_law_itself_first():
    """简称查询 ("税收征管法") 必须命中法律本身, 而不是引用该法的公告。

    真实缺陷: 正文引用《税收征管法》的公告与法律本体在字符层面无法区分
    (都含"滞纳金""税收征管法"), 向量通道把法律排到第 9~10 名。
    """
    await db.connect()
    spool = await db._acquire_system()
    tag = uuid.uuid4().hex[:4]
    law = f"中华人民共和国税收征收管理法"
    async with spool.acquire() as conn:
        await conn.execute(
            "DELETE FROM shared.records WHERE project_id=$1 AND dataset_code=$2 AND doc_no LIKE $3",
            PROJECT,
            DATASET,
            f"{law}%",
        )
        await conn.execute(
            "DELETE FROM shared.records WHERE project_id=$1 AND dataset_code=$2 AND doc_no LIKE $3",
            PROJECT,
            DATASET,
            f"引用公告-{tag}-%",
        )
    records = [
        DataRecord(
            project_id=PROJECT,
            dataset_code=DATASET,
            doc_no=f"{law}#A001",
            entity_name="全国人民代表大会常务委员会",
            payload={
                "text": "第三十二条 纳税人未按照规定期限缴纳税款的, 按日加收滞纳金。",
                "parent_doc_no": law,
                "law_title": law,
            },
            embedding=_unit(3),
        )
    ]
    for i in range(6):
        records.append(
            DataRecord(
                project_id=PROJECT,
                dataset_code=DATASET,
                doc_no=f"引用公告-{tag}-{i:02d}#A001",
                entity_name="国家税务总局",
                payload={
                    "text": "依据《税收征管法》的规定, 滞纳金按日加收万分之五。",
                    "parent_doc_no": f"引用公告-{tag}-{i:02d}",
                },
                embedding=_unit(4),
            )
        )
    await db.bulk_upsert_records(records)

    rows, mode = await db.search_records(
        project_id=PROJECT,
        dataset_code=DATASET,
        query_vector=_unit(4),  # 向量完全指向"引用公告", 只有标题通道能纠正
        query_text="税收征管法对滞纳金怎么规定",
        limit=5,
        return_mode=True,
    )
    assert rows[0]["doc_no"] == f"{law}#A001", f"法律本体必须排首位, 实际: {[r['doc_no'] for r in rows]}"
    assert "title" in rows[0]["channels"]
    assert mode == "hybrid_rrf"
