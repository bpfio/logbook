"""通过 SSH MCP 通道跑金标评测 (只读, 无需部署新版本)。

用途: 生产侧尚未部署 `logbook eval` 时, 复用既有 record_search 工具取候选,
本地完成父单聚合与指标计算。语义与 `logbook eval` 一致。

用法:
    python -m scripts.eval_remote --dataset tax_regulation
    python -m scripts.eval_remote --dataset tax_regulation_article --aggregate-parent
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import subprocess
import sys
import threading
import time

from logbook.evaluation import aggregate_candidates, compute_metrics, load_golden, resolve_golden

DEFAULT_TARGET = os.getenv("LOGBOOK_SSH_TARGET", "")
SSH_CONFIG = os.getenv("LOGBOOK_SSH_CONFIG", os.path.expanduser("~/.ssh/config"))
MCP_LIMIT_MAX = 100


class McpSession:
    """极简 stdio JSON-RPC 客户端, 只做 initialize + tools/call。"""

    def __init__(self, target: str, timeout: float = 180.0):
        self.timeout = timeout
        self.proc = subprocess.Popen(
            ["ssh", "-F", SSH_CONFIG, "-o", "BatchMode=yes", target, "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        self.responses: queue.Queue = queue.Queue()
        self.stderr_lines: list[str] = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        self._next_id = 1

    def _read_stdout(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self.responses.put(json.loads(line))
            except json.JSONDecodeError:
                continue

    def _read_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self.stderr_lines.append(line.rstrip())

    def _send(self, payload: dict) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _await(self, req_id: int) -> dict:
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"等待 JSON-RPC #{req_id} 超时 ({self.timeout}s)")
            try:
                msg = self.responses.get(timeout=min(remaining, 1.0))
            except queue.Empty:
                if self.proc.poll() is not None:
                    tail = "\n".join(self.stderr_lines[-10:])
                    raise RuntimeError(f"MCP 进程已退出 (code={self.proc.returncode})\n{tail}")
                continue
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"JSON-RPC 错误: {msg['error']}")
                return msg

    def initialize(self) -> None:
        req_id = self._next_id
        self._next_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "logbook-eval-remote", "version": "1"},
                },
            }
        )
        self._await(req_id)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call_tool(self, name: str, arguments: dict) -> dict:
        req_id = self._next_id
        self._next_id += 1
        self._send(
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        )
        msg = self._await(req_id)
        result = msg.get("result") or {}
        if result.get("isError"):
            raise RuntimeError(f"工具 {name} 执行失败: {result}")
        texts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
        body = "\n".join(texts).strip()
        return json.loads(body) if body else {}

    def close(self) -> None:
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description="经 SSH MCP 的金标检索评测 (只读)")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation")
    parser.add_argument("--golden", default=None)
    parser.add_argument("--candidates", type=int, default=50, help="候选池大小 (MCP 上限 100)")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--aggregate-parent", action="store_true")
    parser.add_argument("--min-score", type=float, default=0.0, help="检索期门限, 评测默认 0 以保留原始排序")
    parser.add_argument("--threshold", type=float, default=0.4)
    parser.add_argument("--target", default=DEFAULT_TARGET)
    parser.add_argument(
        "--fields",
        nargs="+",
        default=None,
        help="MCP 字段投影; 缺省聚合模式取 doc_no/payload/score, 否则 doc_no/score (避免整篇正文传输)",
    )
    parser.add_argument("--report", default=None)
    args = parser.parse_args()

    golden = load_golden(resolve_golden(args.golden))
    limit = max(1, min(args.candidates, MCP_LIMIT_MAX))
    if limit != args.candidates:
        print(f"[warn] MCP 通道 limit 上限 {MCP_LIMIT_MAX}, 候选池按 {limit} 执行", file=sys.stderr)

    if args.fields:
        fields = args.fields
    else:
        fields = ["doc_no", "payload", "score"] if args.aggregate_parent else ["doc_no", "score"]

    if not args.target:
        print(
            "缺少 SSH 目标: 请设置环境变量 LOGBOOK_SSH_TARGET (如 user@host, 或 ~/.ssh/config 中的 Host 别名)",
            file=sys.stderr,
        )
        return 2

    session = McpSession(args.target)
    session.initialize()
    details: list[dict] = []
    sources: dict[str, int] = {}
    try:
        for item in golden:
            started = time.perf_counter()
            resp = session.call_tool(
                "record_search",
                {
                    "project": args.project,
                    "query": item["query"],
                    "dataset_code": args.dataset,
                    "limit": limit,
                    "min_score": args.min_score,
                    "fields": fields,
                },
            )
            source = resp.get("embedding_source")
            sources[source] = sources.get(source, 0) + 1
            pool = aggregate_candidates(resp.get("items") or [], aggregate_parent=args.aggregate_parent)
            rank = next((i for i, c in enumerate(pool, start=1) if c["key"] == item["expect_doc_no"]), None)
            detail = {
                "id": item.get("id"),
                "query": item["query"],
                "expect": item["expect_doc_no"],
                "rank": rank,
                "pool_size": len(pool),
                "top": [{"doc_no": c["key"], "score": c["score"], "hits": c["hits"]} for c in pool[: args.top]],
                "mode": resp.get("search_mode"),
                "embedding_source": source,
                "latency_ms": int((time.perf_counter() - started) * 1000),
            }
            detail["score"] = pool[rank - 1]["score"] if rank and rank <= len(pool) else None
            above = [c for c in pool if (c["score"] or 0.0) >= args.threshold]
            detail["rank_above_threshold"] = next(
                (i for i, c in enumerate(above, start=1) if c["key"] == item["expect_doc_no"]), None
            )
            if not (rank and rank <= args.top):
                if source not in (None, "spark_maas"):
                    detail["failure"] = "embedding_degraded"
                elif not pool:
                    detail["failure"] = "no_candidates"
                elif rank is None:
                    detail["failure"] = "miss_out_of_pool"
                else:
                    detail["failure"] = "ranked_low"
            else:
                detail["failure"] = None
            details.append(detail)
            print(
                f"[{detail['id']:>2}] rank={rank} score={detail['score']} mode={detail['mode']} "
                f"{detail['latency_ms']}ms",
                file=sys.stderr,
            )
    finally:
        session.close()

    metrics = compute_metrics(details, args.top)
    summary = {
        "project": args.project,
        "dataset": args.dataset,
        "aggregate_parent": args.aggregate_parent,
        "candidates": limit,
        "top": args.top,
        "min_score": args.min_score,
        "threshold": args.threshold,
        "embedding_sources": sources,
        **metrics,
        "failures": {
            key: sum(1 for d in details if d.get("failure") == key)
            for key in ("embedding_degraded", "no_candidates", "miss_out_of_pool", "ranked_low")
        },
        "details": details,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
