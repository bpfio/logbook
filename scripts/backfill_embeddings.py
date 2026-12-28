#!/usr/bin/env python3
"""兼容入口：将旧补向量参数转发给统一批处理任务。

真正的并发、重试、限流、检查点和向量写入均在 scripts.embed_chunks 中。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description="补齐缺失的语义向量（兼容入口）")
    parser.add_argument("--project", required=True)
    parser.add_argument("--dataset", action="append", required=True)
    parser.add_argument("--limit", type=int, default=0, help="每个数据集最多处理条数 (0=不限)")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--max-failures", type=int, default=50)
    parser.add_argument("--max-seconds", type=float, default=0.0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parents[1]
    worst_rc = 0
    for dataset in args.dataset:
        command = [
            sys.executable,
            "-m",
            "scripts.embed_chunks",
            "--project",
            args.project,
            "--dataset",
            dataset,
            "--batch-size",
            str(args.batch_size),
            "--max-failures",
            str(args.max_failures),
            "--max-seconds",
            str(args.max_seconds),
        ]
        if args.limit > 0:
            command.extend(["--limit", str(args.limit)])
        if args.dry_run:
            command.append("--dry-run")
        else:
            command.append("--apply")
        completed = subprocess.run(command, cwd=repo_root, check=False)
        worst_rc = max(worst_rc, completed.returncode)
    return worst_rc


if __name__ == "__main__":
    raise SystemExit(main())
