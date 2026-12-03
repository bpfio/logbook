"""切片数据回滚工具（默认 dry-run）

- cancel: 将切片数据集整体置为 cancelled（推荐，可恢复）
- delete: 物理删除切片记录（需 --mode delete --confirm）

父法规记录永不触碰。
"""

from __future__ import annotations

import argparse
import asyncio
import json

from logbook.db import db


async def main() -> int:
    parser = argparse.ArgumentParser(description="切片回滚（默认 dry-run）")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation_article")
    parser.add_argument("--mode", choices=["cancel", "delete"], default="cancel")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()

    await db.connect()
    async with db._pool.acquire() as conn:
        total = await conn.fetchval(
            "SELECT count(*) FROM shared.records WHERE project_id=$1 AND dataset_code=$2;",
            args.project, args.dataset,
        )
        cancelled = await conn.fetchval(
            "SELECT count(*) FROM shared.records WHERE project_id=$1 AND dataset_code=$2 AND status='cancelled';",
            args.project, args.dataset,
        )
        print(json.dumps({"dataset": args.dataset, "total": total, "cancelled": cancelled,
                          "mode": args.mode, "confirmed": args.confirm}, ensure_ascii=False))
        if not args.confirm:
            print("dry-run: 未传入 --confirm，未修改任何数据")
            await db.close()
            return 0
        if args.mode == "cancel":
            # 分批: 上万行的一次性 UPDATE 会因 HNSW 索引维护耗时数十秒, 触发 20s 命令超时
            changed = 0
            while True:
                res = await conn.execute(
                    "UPDATE shared.records SET status='cancelled', updated_at=NOW() "
                    "WHERE id IN (SELECT id FROM shared.records "
                    "             WHERE project_id=$1 AND dataset_code=$2 AND status <> 'cancelled' "
                    "             ORDER BY id LIMIT 2000);",
                    args.project, args.dataset,
                )
                n = int(res.split()[-1]) if res else 0
                changed += n
                print(f"[cancel] batch={n} total={changed}", flush=True)
                if n == 0:
                    break
            print("已将所有切片标记为 cancelled（父记录未动）")
        else:
            changed = 0
            while True:
                res = await conn.execute(
                    "DELETE FROM shared.records WHERE id IN ("
                    "SELECT id FROM shared.records WHERE project_id=$1 AND dataset_code=$2 "
                    "ORDER BY id LIMIT 2000);",
                    args.project, args.dataset,
                )
                n = int(res.split()[-1]) if res else 0
                changed += n
                print(f"[delete] batch={n} total={changed}", flush=True)
                if n == 0:
                    break
            print("已物理删除切片记录（父记录未动）")
    await db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
