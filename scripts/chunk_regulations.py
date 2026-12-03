"""法规条款切片工具 (tax_regulation -> tax_regulation_article)

设计原则:
- 默认 dry-run，只读不写；必须显式 --apply 才落库。
- 父法规记录零修改，切片作为子记录通过 parent_id 关联。
- doc_no = <父单号>#A<序号>，超长时退化为 R<父记录ID>#A<序号>。
- 幂等: 复用 (project_id, dataset_code, doc_no) 唯一键，重跑更新而非重复插入。

用法:
    python -m scripts.chunk_regulations --dry-run
    python -m scripts.chunk_regulations --apply --limit 50
    python -m scripts.chunk_regulations --apply --report /tmp/chunk_report.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from dataclasses import dataclass

from logbook.db import db
from logbook.models import DataRecord, Dataset

ARTICLE_RE = re.compile(r"(?=第[一二三四五六七八九十百千零〇0-9]+条)")
ENUM_RE = re.compile(r"(?=(?:[一二三四五六七八九十]+、|（[一二三四五六七八九十]+）))")
SENT_RE = re.compile(r"(?<=[。；！？])")
ARTICLE_NO_RE = re.compile(r"第[一二三四五六七八九十百千零〇0-9]+条")

CHUNK_SCHEMA = {
    "type": "object",
    "properties": {
        "law_title": {"type": "string", "minLength": 1},
        "article_no": {"type": "string", "minLength": 1},
        "text": {"type": "string", "minLength": 1},
        "parent_doc_no": {"type": "string", "minLength": 1},
        "authority": {"type": "string"},
        "effective_date": {"type": "string"},
        "char_start": {"type": "integer"},
        "char_end": {"type": "integer"},
        # 继承自父单的时效字段 (父单零修改, 供条款级时效加权使用)
        "validity": {"type": "string"},
        "validity_raw": {"type": "string"},
        "validity_review_status": {"type": "string"},
        "abolish_date": {"type": "string"},
        "effect_level": {"type": "string"},
        "effect_level_raw": {"type": "string"},
    },
    "required": ["law_title", "article_no", "text", "parent_doc_no"],
    "additionalProperties": False,
}


@dataclass
class ChunkStats:
    parents: int = 0
    short_skipped: int = 0
    chunked_parents: int = 0
    chunks: int = 0
    chars: int = 0
    max_chunk: int = 0
    max_doc_no: int = 0
    duplicate_doc_no: int = 0


def _clean(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def split_long(text: str, max_piece: int) -> list[str]:
    """按句末标点切分超长片段，仍超限则硬切。"""
    out: list[str] = []
    buf = ""
    for sent in (s for s in SENT_RE.split(text) if s):
        if len(sent) > max_piece:
            if buf:
                out.append(buf)
                buf = ""
            out.extend(sent[i:i + max_piece] for i in range(0, len(sent), max_piece))
        elif len(buf) + len(sent) <= max_piece:
            buf += sent
        else:
            out.append(buf)
            buf = sent
    if buf:
        out.append(buf)
    return out


def chunk_text(text: str, max_piece: int = 800, min_piece: int = 120) -> list[str]:
    """按条 -> 款 -> 句子优先级切分，并贪心合并到 max_piece 以内。"""
    text = _clean(text)
    if not text:
        return []

    parts = [p.strip() for p in ARTICLE_RE.split(text) if p.strip()]
    if len(parts) < 2:
        parts = [p.strip() for p in ENUM_RE.split(text) if p.strip()]
    if len(parts) < 2:
        parts = [text]

    pieces: list[str] = []
    for part in parts:
        pieces.extend(split_long(part, max_piece) if len(part) > max_piece else [part])

    merged: list[str] = []
    buf = ""
    for piece in pieces:
        if not buf:
            buf = piece
        elif len(buf) + 1 + len(piece) <= max_piece:
            buf = f"{buf}\n{piece}"
        else:
            merged.append(buf)
            buf = piece
    if buf:
        if merged and len(buf) < min_piece and len(merged[-1]) + 1 + len(buf) <= max_piece:
            merged[-1] = f"{merged[-1]}\n{buf}"
        else:
            merged.append(buf)
    return merged


def _doc_no(base: str, parent_id: int, index: int) -> str:
    stem = base if len(base) <= 110 else f"R{parent_id}"
    return f"{stem}#A{index:03d}"


def build_chunks(row, max_piece: int, min_piece: int) -> list[dict]:
    payload = row["payload"] or {}
    if isinstance(payload, str):
        payload = json.loads(payload)
    body = payload.get("body") or payload.get("content") or payload.get("text") or ""
    text = _clean(body)
    if not text:
        return []

    result: list[dict] = []
    for idx, piece in enumerate(chunk_text(text, max_piece, min_piece), start=1):
        m = ARTICLE_NO_RE.search(piece)
        article_no = m.group(0) if m else f"片段{idx}"
        start = text.find(piece[:40]) if len(piece) >= 40 else text.find(piece)
        chunk_payload = {
            "law_title": str(payload.get("title") or row["doc_no"] or ""),
            "authority": str(row["entity_name"] or ""),
            "article_no": article_no,
            "text": piece,
            "parent_doc_no": str(row["doc_no"] or f"R{row['id']}"),
            "effective_date": row["event_date"].isoformat() if row["event_date"] else "",
        }
        if start >= 0:
            chunk_payload["char_start"] = start
            chunk_payload["char_end"] = start + len(piece)
        # 继承父单时效字段, 使条款级检索同样能做废止降权 (父单零修改)
        for field in (
            "validity",
            "validity_raw",
            "validity_review_status",
            "abolish_date",
            "effect_level",
            "effect_level_raw",
        ):
            if payload.get(field) is not None:
                chunk_payload[field] = payload.get(field)
        result.append(
            {
                "parent_id": row["id"],
                "doc_no": _doc_no(str(row["doc_no"] or ""), row["id"], idx),
                "payload": chunk_payload,
            }
        )
    return result


async def fetch_parents(project: str, dataset: str, limit: int | None, ids: list[int] | None):
    async with db._pool.acquire() as conn:
        sql = """
            SELECT id, doc_no, entity_name, event_date, payload
            FROM shared.records
            WHERE project_id = $1 AND dataset_code = $2 AND parent_id IS NULL
        """
        params: list = [project, dataset]
        if ids:
            sql += " AND id = ANY($3)"
            params.append(ids)
        sql += " ORDER BY id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return await conn.fetch(sql, *params)


async def main() -> int:
    parser = argparse.ArgumentParser(description="法规条款切片 (默认 dry-run)")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation")
    parser.add_argument("--chunk-dataset", default="tax_regulation_article")
    parser.add_argument("--min-chars", type=int, default=1200, help="超过该长度的法规才切片")
    parser.add_argument("--max-piece", type=int, default=800)
    parser.add_argument("--min-piece", type=int, default=120)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--ids", default=None, help="逗号分隔的父记录 ID，仅处理这些")
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--report", default=None, help="可选 JSON 报告路径")
    parser.add_argument("--dry-run", action="store_true", help="显式 dry-run（缺省行为）")
    parser.add_argument("--apply", action="store_true", help="真正写库；缺省仅 dry-run")
    args = parser.parse_args()
    if args.dry_run:
        args.apply = False

    ids = [int(x) for x in args.ids.split(",") if x.strip()] if args.ids else None
    await db.connect()
    rows = await fetch_parents(args.project, args.dataset, args.limit, ids)

    stats = ChunkStats(parents=len(rows))
    all_records: list[DataRecord] = []
    seen_doc_no: set[str] = set()
    sample: list[dict] = []

    for row in rows:
        payload = row["payload"] or {}
        if isinstance(payload, str):
            payload = json.loads(payload)
        body = _clean(payload.get("body") or payload.get("content") or payload.get("text") or "")
        # 仅按显式 --min-chars 过滤 (缺省 1200 跳过短文); 传 0 表示全部入库,
        # 短文由 build_chunks 产出单片, 保证条款集是语料的完整索引。
        if len(body) <= args.min_chars:
            stats.short_skipped += 1
            continue

        chunks = build_chunks(row, args.max_piece, args.min_piece)
        if not chunks:
            stats.short_skipped += 1
            continue
        stats.chunked_parents += 1
        for chunk in chunks:
            doc_no = chunk["doc_no"]
            if doc_no in seen_doc_no:
                stats.duplicate_doc_no += 1
                doc_no = f"{doc_no}-{row['id']}"
                chunk["doc_no"] = doc_no
            seen_doc_no.add(doc_no)
            stats.max_doc_no = max(stats.max_doc_no, len(doc_no))
            text_len = len(chunk["payload"]["text"])
            stats.chars += text_len
            stats.max_chunk = max(stats.max_chunk, text_len)
            if len(sample) < 3:
                sample.append(
                    {
                        "parent": row["doc_no"],
                        "doc_no": doc_no,
                        "article_no": chunk["payload"]["article_no"],
                        "chars": text_len,
                        "preview": chunk["payload"]["text"][:120],
                    }
                )
            all_records.append(
                DataRecord(
                    project_id=args.project,
                    dataset_code=args.chunk_dataset,
                    parent_id=chunk["parent_id"],
                    doc_no=doc_no,
                    entity_name=str(row["entity_name"] or ""),
                    event_date=row["event_date"],
                    status="recorded",
                    payload=chunk["payload"],
                )
            )

    stats.chunks = len(all_records)
    summary = {
        "mode": "apply" if args.apply else "dry-run",
        "project": args.project,
        "dataset": args.dataset,
        "chunk_dataset": args.chunk_dataset,
        "parents": stats.parents,
        "short_skipped": stats.short_skipped,
        "chunked_parents": stats.chunked_parents,
        "chunks": stats.chunks,
        "avg_chunk_chars": round(stats.chars / stats.chunks, 1) if stats.chunks else 0,
        "max_chunk_chars": stats.max_chunk,
        "max_doc_no_len": stats.max_doc_no,
        "duplicate_doc_no": stats.duplicate_doc_no,
        "sample": sample,
    }

    if args.apply and all_records:
        await db.upsert_dataset(
            Dataset(
                code=args.chunk_dataset,
                name="法规条款切片",
                category="tax",
                description="由 tax_regulation 派生的条款级切片，parent_id 指向父法规，用于条款级语义检索。",
                json_schema=CHUNK_SCHEMA,
                field_schema=[{"key": k, "label": k, "type": "string"} for k in CHUNK_SCHEMA["required"]],
            )
        )
        inserted = updated = 0
        for i in range(0, len(all_records), args.batch_size):
            res = await db.bulk_upsert_records(all_records[i:i + args.batch_size])
            inserted += res.get("inserted", 0)
            updated += res.get("updated", 0)
        summary["inserted"] = inserted
        summary["updated"] = updated

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)

    await db.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
