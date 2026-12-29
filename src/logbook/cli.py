"""Logbook 研发人员极简 CLI 终端看板工具 - 0.8.0 极简正典

命令体系:
- logbook status [project]     : 打印低噪音 ANSI 任务与阻塞项看板 (直接读取 shared.records)
- logbook doctor               : 检查数据库、SNTP 时钟漂移、内存占用与 Schema 健康度
- logbook show <id>            : 查阅指定任务详情与时序审计
- logbook import <file>        : 从 Markdown DEVLOG.md 逆向解析灌库
- logbook export [project]     : 从数据库导出兼容的 DEVLOG.md
- logbook eval                 : 金标检索评测 (候选池 -> 父单聚合 -> recall/MRR)
- logbook mcp                  : 启动原生 FastMCP Stdio 服务
"""

import sys
import os
import asyncio
import time
import shutil
import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from .db import db
from .time_sync import check_clock_drift, get_beijing_now, format_beijing
from .converter import import_devlog_markdown, export_devlog_markdown
from .negotiation import validate_and_negotiate_project, ProjectNegotiationError
from .vector import get_embedding, is_semantic_embedding

console = Console()

try:
    import asyncpg
    POSTGRES_ERRORS = (ConnectionRefusedError, OSError, asyncpg.PostgresError)
except ImportError:
    POSTGRES_ERRORS = (ConnectionRefusedError, OSError)


def run_async(coro):
    try:
        return asyncio.run(coro)
    except POSTGRES_ERRORS as e:
        console.print(f"[bold red]✘ 无法连接到 PostgreSQL 数据库或底层服务未就绪[/bold red]: [dim]{e}[/dim]")
        console.print("[dim]请检查 DATABASE_URL 环境变量或容器服务状态。[/dim]")
        sys.exit(1)


@click.group()
def main():
    """Logbook: Agent-Native 工业级研发台账与排查手记中枢"""
    pass


@main.command()
@click.argument("project")
def status(project: str):
    """打印项目任务台账与阻塞项看板。强制显式提供项目名称。"""
    async def _status():
        try:
            proj = await validate_and_negotiate_project(project, is_write=False)
        except ProjectNegotiationError as e:
            console.print(f"[bold red]✘ 未找到项目 '{e.requested_project}'[/bold red]")
            if e.suggestions:
                console.print(f"  [yellow]?[/yellow] 您是否意指相近项目: [bold cyan]{e.suggestions}[/bold cyan]？")
            if e.workspace_project:
                console.print(f"  [dim]• 检测到当前终端物理工作区为: {e.workspace_project}[/dim]")
            return
        except PermissionError as e:
            console.print(f"[bold red]{e}[/bold red]")
            return

        tasks = await db.query_records(proj, dataset_code="sys_task", limit=30)
        if not tasks:
            tasks = await db.query_records(proj, dataset_code="tasks", limit=30)

        waitings = await db.query_records(proj, dataset_code="sys_waiting", limit=30)
        if not waitings:
            waitings = await db.query_records(proj, dataset_code="waitings", limit=30)

        # 1. 任务看板
        table = Table(title=f"【{proj.upper()} 任务台账 (最新 30 项)】", show_header=True, header_style="bold cyan")
        table.add_column("ID", style="bold yellow", width=10)
        table.add_column("状态", width=12)
        table.add_column("优先级", width=8)
        table.add_column("类型", width=10)
        table.add_column("标题", width=40)
        table.add_column("Commit", width=12)
        table.add_column("更新时间", width=18)

        def _v(obj, key, default=None):
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        for t in tasks:
            p = _v(t, "payload") or {}
            st = _v(t, "status")
            st_style = "green" if st == "closed" else "yellow" if st == "running" else "red" if st == "blocked" else "white"
            commit_h = p.get("commit_hash") or "-"
            table.add_row(
                _v(t, "doc_no"),
                f"[{st_style}]{st}[/{st_style}]",
                p.get("priority", "P2"),
                p.get("task_type", "fix"),
                (_v(t, "entity_name") or "-")[:38],
                commit_h[:10] if commit_h != "-" else "-",
                format_beijing(_v(t, "updated_at"))
            )
        console.print(table)

        # 2. 阻塞项
        open_waitings = [w for w in waitings if _v(w, "status") == "open"]
        if open_waitings:
            w_table = Table(title=f"【{proj.upper()} 待办与待用户裁决 ({len(open_waitings)} 项)】", show_header=True, header_style="bold red")
            w_table.add_column("ID", style="bold red", width=12)
            w_table.add_column("类别", width=10)
            w_table.add_column("事项描述", width=60)
            w_table.add_column("阻塞时刻", width=20)
            for w in open_waitings:
                p = _v(w, "payload") or {}
                desc = p.get("description") or _v(w, "entity_name") or "-"
                w_table.add_row(_v(w, "doc_no"), p.get("category", "user"), desc, format_beijing(_v(w, "updated_at")))
            console.print(w_table)

    run_async(_status())


@main.command()
def doctor():
    """核验系统底座健康度、SNTP 时钟漂移与 Schema 状态。"""
    async def _doctor():
        console.print(Panel("[bold green]Logbook 系统健康巡检 (Doctor)[/bold green]", border_style="cyan"))

        # 1. 时钟核验
        drift_rep = check_clock_drift(max_allowed_drift=1.0)
        if drift_rep.is_synchronized:
            console.print(f" [green]✔[/green] 时钟同步: [bold]{drift_rep.message}[/bold] (授时中心: {drift_rep.server})")
        else:
            console.print(f" [red]✘[/red] 时钟同步异常: [bold]{drift_rep.message}[/bold]")
        console.print(f"     当前北京时间: [cyan]{format_beijing(get_beijing_now(), with_timezone=True)}[/cyan]")

        # 2. 数据库连接核验
        try:
            await db.connect()
            async with db._pool.acquire() as conn:
                version = await conn.fetchval("SELECT version();")
                pg_tz = await conn.fetchval("SHOW timezone;")
                has_vec = await conn.fetchval("SELECT count(*) FROM pg_extension WHERE extname = 'vector';")
                console.print(f" [green]✔[/green] PostgreSQL 底座连接成功: {version.split(',')[0]}")
                console.print(f"     数据库时区: [cyan]{pg_tz}[/cyan] (pgvector 扩展: {'已就绪' if has_vec else '未就绪'})")
                # 2.5 单用户模式断言: RLS 必须关闭, 否则逐行可见性判定会挤掉 GIN 索引
                rls_on = await conn.fetchval(
                    "SELECT relrowsecurity FROM pg_class WHERE oid = 'shared.records'::regclass;"
                )
                if rls_on:
                    console.print(
                        " [yellow]![/yellow] 单用户模式: shared.records 仍启用 RLS"
                        " (全文检索会变慢, 请执行 logbook migrate up)"
                    )
                else:
                    console.print(
                        " [green]✔[/green] 单用户模式: RLS 已关闭 (策略保留, 属主直连)"
                    )

                # 2.55 身份归属: 仅用于审计标注, 不参与权限判定
                agent_id = os.getenv("LOGBOOK_AGENT_ID", "").strip()
                if agent_id:
                    console.print(f" [green]✔[/green] 身份归属: [bold]{agent_id}[/bold] (仅审计标注)")
                else:
                    console.print(" [yellow]![/yellow] 身份归属: 未设置 LOGBOOK_AGENT_ID")

                # 2.6 伪向量闸门断言: 生产环境必须禁用确定性哈希伪向量
                pseudo_on = os.getenv("LOGBOOK_ALLOW_PSEUDO_VECTOR", "0").strip().lower() in {
                    "1", "true", "yes", "on",
                }
                if pseudo_on:
                    console.print(" [red]✘[/red] 伪向量闸门: 已开启 (生产环境禁止, 会污染召回)")
                else:
                    console.print(" [green]✔[/green] 伪向量闸门: 已关闭 (仅真向量参与召回)")

                # 2.7 全文索引基线: 数据量足够时 EXPLAIN 必须命中 GIN
                rec_rows = await conn.fetchval("SELECT count(*) FROM shared.records;")
                sample_doc = await conn.fetchval("SELECT doc_no FROM shared.records LIMIT 1;")
                if sample_doc and rec_rows >= 5000:
                    plan = "\n".join(
                        r[0]
                        for r in await conn.fetch(
                            "EXPLAIN (COSTS OFF) SELECT id FROM shared.records "
                            "WHERE tsv_content @@ plainto_tsquery('simple', $1) LIMIT 20;",
                            sample_doc,
                        )
                    )
                    if "idx_records_tsv" in plan:
                        console.print(
                            f" [green]✔[/green] 全文索引: idx_records_tsv 命中 ({rec_rows} 行)"
                        )
                    else:
                        console.print(
                            " [yellow]![/yellow] 全文索引未命中: 规划器走了其他路径"
                            " (检查 RLS 降权与统计信息)"
                        )
                else:
                    console.print(
                        f" [yellow]![/yellow] 全文索引基线跳过 (records={rec_rows} < 5000)"
                    )

                # 2.8 法规向量完整性: 在库 (非 cancelled) 法规不得缺向量 (F-DATA-NOVEC)
                novec = await conn.fetchval(
                    "SELECT count(*) FROM shared.records "
                    "WHERE dataset_code IN ('tax_regulation','tax_regulation_article') "
                    "AND status <> 'cancelled' AND embedding IS NULL;"
                )
                if novec:
                    console.print(
                        f" [red]✘[/red] 法规向量完整性: {novec} 条在库法规缺向量"
                        " (执行 scripts/backfill_embeddings.py 补齐)"
                    )
                else:
                    console.print(" [green]✔[/green] 法规向量完整性: 无缺失")

                # 2.9 中文关键词索引: pg_trgm 表达式 GIN 必须存在且能被 ILIKE 命中
                #     (simple 分词不切中文, 多关键词查询只剩这条通道可用)
                trgm_exists = await conn.fetchval(
                    "SELECT to_regclass('shared.idx_records_text_trgm') IS NOT NULL;"
                )
                if not trgm_exists:
                    console.print(
                        " [red]✘[/red] 中文关键词索引缺失: idx_records_text_trgm 不存在"
                        " (执行 logbook migrate up)"
                    )
                elif rec_rows >= 5000:
                    trgm_plan = "\n".join(
                        r[0]
                        for r in await conn.fetch(
                            "EXPLAIN (COSTS OFF) SELECT id FROM shared.records "
                            "WHERE (coalesce(payload->>'text', '') || ' ' || "
                            "coalesce(payload->>'body', '')) ILIKE $1 LIMIT 20;",
                            "%计税依据%",
                        )
                    )
                    if "idx_records_text_trgm" in trgm_plan:
                        console.print(
                            " [green]✔[/green] 中文关键词索引: idx_records_text_trgm 命中"
                        )
                    else:
                        console.print(
                            " [yellow]![/yellow] 中文关键词索引未命中: 规划器走了其他路径"
                            " (数据量小或统计信息过期时会如此)"
                        )
                else:
                    console.print(
                        f" [yellow]![/yellow] 中文关键词索引基线跳过 (records={rec_rows} < 5000)"
                    )
        except Exception as e:
            console.print(f" [red]✘[/red] PostgreSQL 连接失败: {e}")

        # 3. 向量嵌入链路核验 (真向量 / 降级一目了然)
        try:
            t0 = time.perf_counter()
            emb = await get_embedding("logbook doctor embedding probe")
            elapsed = int((time.perf_counter() - t0) * 1000)
            if is_semantic_embedding(emb):
                console.print(
                    f" [green]✔[/green] 向量嵌入: [bold]{emb.source}[/bold] 就绪"
                    f" ({len(emb.embedding or [])} 维, {elapsed}ms)"
                )
            else:
                console.print(
                    f" [red]✘[/red] 向量嵌入不可用: source={emb.source} reason={emb.reason}"
                    f" ({elapsed}ms)，语义检索将降级为全文"
                )
        except Exception as e:
            console.print(f" [red]✘[/red] 向量嵌入探针异常: {e}")

        # 4. 内存开销核验: doctor 运行在 logbook-app 容器内, 容器里没有 docker CLI,
        #    这个探针只在宿主直接执行时有效; 容器内明确标注"跳过", 不再报永远亮着的黄灯。
        if shutil.which("docker"):
            res = os.popen("docker stats logbook-postgres --no-stream --format '{{.MemUsage}}' 2>/dev/null").read().strip()
            if res:
                console.print(f" [green]✔[/green] 容器物理内存开销: [bold green]{res}[/bold green]")
            else:
                console.print(" [dim]·[/dim] 容器内存: 未取到 docker stats 输出 (可用 docker ps 复核)")
        else:
            console.print(
                " [dim]·[/dim] 容器内存: 跳过 (容器内无 docker CLI, 请在宿主执行 docker stats)"
            )

    run_async(_doctor())


@main.command()
@click.argument("task_id")
@click.option("--project", default="brix", help="项目名称")
def show(task_id: str, project: str):
    """查阅指定任务详情。"""
    async def _show():
        tasks = await db.query_records(project=project, dataset_code="sys_task", doc_no=task_id, limit=1)
        if not tasks:
            tasks = await db.query_records(project=project, dataset_code="tasks", doc_no=task_id, limit=1)
        if not tasks:
            console.print(f"[red]未找到任务 {task_id} (项目: {project})[/red]")
            return

        task = tasks[0]
        def _v(obj, key, default=None):
            if isinstance(obj, dict):
                return obj.get(key, default)
            return getattr(obj, key, default)

        p = _v(task, "payload") or {}
        panel_content = f"""
[bold yellow]ID:[/bold yellow] {_v(task, 'doc_no')}
[bold]标题:[/bold] {_v(task, 'entity_name')}
[bold]状态:[/bold] {_v(task, 'status')} (优先级: {p.get('priority', 'P2')}, 类型: {p.get('task_type', 'fix')})
[bold]Commit 指针:[/bold] {p.get('commit_hash') or '-'}
[bold]验证报告:[/bold] {p.get('proof_link') or '-'}
[bold]耗时:[/bold] {f"{p.get('duration_seconds')} 秒" if p.get('duration_seconds') is not None else '-'}
[bold]更新时间:[/bold] {format_beijing(_v(task, 'updated_at'))}
[bold]创建时间:[/bold] {format_beijing(_v(task, 'created_at'))}
[bold]备注:[/bold] {p.get('notes') or '-'}
"""
        console.print(Panel(panel_content.strip(), title=f"任务详情: {project}.{_v(task, 'doc_no')}", border_style="green"))

    run_async(_show())


@main.command(name="import")
@click.argument("markdown_file", type=click.Path(exists=True))
@click.option("--project", default="brix", help="目标项目名称")
def import_cmd(markdown_file: str, project: str):
    """从 Markdown DEVLOG 文件导入数据。"""
    async def _import():
        with open(markdown_file, "r", encoding="utf-8") as f:
            content = f.read()
        summary = await import_devlog_markdown(project, content)
        console.print(f"[green]✔ 成功导入项目 [{project}]:[/green]")
        console.print(f"   - 任务 (Tasks): {summary.tasks_imported} 条")
        console.print(f"   - 发现 (Findings): {summary.findings_imported} 条")
        console.print(f"   - 待办 (Waitings): {summary.waitings_imported} 条")

    run_async(_import())


@main.command(name="export")
@click.option("--project", default="brix", help="目标项目名称")
@click.option("--output", default="docs/DEVLOG.md", help="输出路径")
def export_cmd(project: str, output: str):
    """从数据库生成兼容的 DEVLOG.md。"""
    async def _export():
        md = await export_devlog_markdown(project)
        os.makedirs(os.path.dirname(output), exist_ok=True)
        with open(output, "w", encoding="utf-8") as f:
            f.write(md)
        console.print(f"[green]✔ 成功导出 [{project}] 最新状态到 [bold]{output}[/bold] (共 {len(md.splitlines())} 行)[/green]")

    run_async(_export())


@main.command(name="eval")
@click.option("--project", default="taxbase", show_default=True, help="项目代号")
@click.option("--dataset", default="tax_regulation", show_default=True, help="数据集编码")
@click.option("--golden", default=None, help="金标 JSON 路径 (缺省自动探测 docs/)")
@click.option("--candidates", default=50, show_default=True, type=int, help="候选池大小 (聚合前)")
@click.option("--top", "--limit", "top", default=5, show_default=True, type=int, help="展示位与指标截断")
@click.option("--aggregate-parent/--no-aggregate-parent", default=False, help="条款模式按 parent_doc_no 聚合")
@click.option("--min-score", default=None, type=float, help="检索期相似度门限 (缺省不截断)")
@click.option("--threshold", default=0.4, show_default=True, type=float, help="统计达标排名的分数门限")
@click.option("--search-mode", default="hybrid", show_default=True, help="检索模式: hybrid(缺省)/legacy/semantic/fulltext")
@click.option("--rerank/--no-rerank", default=False, show_default=True, help="对候选做精排 (需 RERANK_API_KEY; 缺省关闭)")
@click.option("--min-recall", default=None, type=float, help="验收阈值: recall@top 下限 (未达标退出码 3)")
@click.option("--min-mrr", default=None, type=float, help="验收阈值: MRR@top 下限 (未达标退出码 3)")
@click.option("--report", default=None, help="把完整 JSON 报告写入指定路径")
@click.option("--json", "as_json", is_flag=True, help="只输出原始 JSON")
def eval_cmd(project, dataset, golden, candidates, top, aggregate_parent, min_score, threshold, search_mode, rerank, min_recall, min_mrr, report, as_json):
    """金标检索评测: 先取候选池, 再聚合父单, 最后截前 N 条计算 recall / MRR。"""
    import json as _json
    from .evaluation import run_eval

    async def _eval():
        summary = await run_eval(
            project=project,
            dataset=dataset,
            golden_path=golden,
            candidates=candidates,
            top=top,
            aggregate_parent=aggregate_parent,
            min_score=min_score,
            threshold=threshold,
            search_mode=search_mode,
            rerank=rerank,
        )
        if report:
            out = os.path.expanduser(report)
            parent = os.path.dirname(os.path.abspath(out))
            os.makedirs(parent, exist_ok=True)
            with open(out, "w", encoding="utf-8") as fh:
                _json.dump(summary, fh, ensure_ascii=False, indent=2)
        from .evaluation import acceptance_verdict
        passed, problems = acceptance_verdict(summary, min_recall, min_mrr)
        if as_json:
            console.print_json(_json.dumps(summary, ensure_ascii=False))
            if problems:
                raise SystemExit(3)
            return

        table = Table(title=f"【{project}/{dataset} 金标评测 · 前 {top} 条】", header_style="bold cyan")
        table.add_column("#", width=4)
        table.add_column("排名", width=6)
        table.add_column("分数", width=8)
        table.add_column("模式", width=18)
        table.add_column("期望文号", width=34)
        table.add_column("失败归因", width=16)
        for d in summary["details"]:
            rank = d["rank"]
            rank_txt = f"[green]{rank}[/green]" if rank and rank <= top else ("[red]-[/red]" if rank is None else f"[yellow]{rank}[/yellow]")
            score = d.get("score")
            table.add_row(
                str(d.get("id") or ""),
                rank_txt,
                "-" if score is None else f"{score:.4f}",
                d.get("mode") or "-",
                (d["expect"] or "")[:32],
                d.get("failure") or "",
            )
        console.print(table)
        recall = summary[f"recall_at_{top}"]
        mrr = summary[f"mrr_at_{top}"]
        style = "green" if passed else "red"
        console.print(
            f"[{style}]recall@{top} = {recall}   MRR@{top} = {mrr}   "
            f"候选池 {candidates}   嵌入 {summary['embedding_sources']}[/{style}]"
        )
        if problems:
            console.print(f"[red]验收未通过: {'; '.join(problems)}[/red]")
            raise SystemExit(3)
        if report:
            console.print(f"[dim]完整报告: {os.path.abspath(os.path.expanduser(report))}[/dim]")

    run_async(_eval())


@main.command(name="clean-gin")
def clean_gin():
    """清理 shared.records 上 GIN 索引的 pending list（大文本批量入库后运行）。"""
    async def _clean():
        await db.connect()
        try:
            result = await db.clean_gin_pending_lists()
            if not result:
                console.print("[yellow]没有找到可清理的 GIN 索引[/yellow]")
                return
            table = Table(title="GIN pending list 清理结果")
            table.add_column("索引")
            table.add_column("清理页数", justify="right")
            for name, pages in result.items():
                table.add_row(name, str(pages))
            console.print(table)
        finally:
            await db.close()

    run_async(_clean())


@main.command()
def mcp():
    """以 Stdio 模式启动 FastMCP Server。"""
    from .mcp_server import run_stdio
    run_stdio()


if __name__ == "__main__":
    main()
