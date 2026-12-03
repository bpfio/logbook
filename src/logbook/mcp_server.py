"""Logbook FastMCP Server (全维 MCP 2.x 规范支持)

特性:
- 强制要求显式 project 参数 (无隐式推导)
- 集成智能交互协商与模糊纠错 (Did-You-Mean)
- Tools (动作执行面) + Resources (只读上下文面) + Prompts (规程模板面)
- 0 开放公网端口，原生走系统 Stdio 管道
"""

import sys
import os
import re
import json
import socket
import asyncio
from contextvars import ContextVar
import functools
import asyncpg

CURRENT_CALLER_IP: ContextVar[str | None] = ContextVar("current_caller_ip", default=None)
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Literal
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from .models import (
    Project, slug_to_schema_name,
    AgentMessage, FileLease,
    Dataset, DataRecord, DatasetCategory, RecordStatus,
)
from .sanitizer import sanitize_text
from .time_sync import get_beijing_now, format_beijing
from .vector import get_embedding, is_semantic_embedding
from .rerank import rerank_texts
from .converter import export_devlog_markdown
from .negotiation import validate_and_negotiate_project, ProjectNegotiationError
from .errors import tool_error, ToolError, pg_tool_error
from .normalizer import (
    clean_text,
    normalize_dataset_category, normalize_record_status,
    extract_record_embed_text
)
from .db import db
from .engine import fact_engine
# P1-1: brief digest 端点 (A1 并行开发中, 接口契约已锁 db.brief_project(project_id, devlog_limit=5) -> dict,
# 键 tasks_open/findings_open/waitings_open/batch_running/recent_devlogs; A1 未落地期间取不到属预期)
brief_project = getattr(db, "brief_project", None)
from typing import Annotated
from pydantic import BeforeValidator, StrictInt


# 创建 MCP Server 实例 (version 注入用于生产部署构建辨识)
try:
    from logbook import __version__ as _SERVER_VERSION
except Exception:
    try:
        from importlib.metadata import version as _pkg_version
        _SERVER_VERSION = _pkg_version("logbook")
    except Exception:
        _SERVER_VERSION = "0.5.0"

mcp = MCPServer("logbook-mcp-server", version=_SERVER_VERSION)

# 统一拦截 FastMCP / MCPServer 入参校验异常，消除裸文本报错，强行收口为 {isError, error_type, detail} JSON 信封 (F-API-02 SSOT)
if hasattr(mcp, "_handle_call_tool"):
    _orig_mcp_handle_call_tool = mcp._handle_call_tool

    async def _safe_mcp_handle_call_tool(ctx: Any, params: Any):
        res = await _orig_mcp_handle_call_tool(ctx, params)
        if hasattr(res, "is_error") and res.is_error:
            if res.content and hasattr(res.content[0], "text"):
                text = res.content[0].text
                try:
                    json.loads(text)
                except Exception:
                    envelope = {
                        "isError": True,
                        "error_type": "INVALID_ARGUMENT",
                        "detail": text,
                        "tool": getattr(params, "name", "unknown"),
                    }
                    res.content[0].text = json.dumps(envelope, ensure_ascii=False)
        return res

    mcp._handle_call_tool = _safe_mcp_handle_call_tool
    if hasattr(mcp, "_lowlevel_server") and hasattr(mcp._lowlevel_server, "_request_handlers"):
        if "tools/call" in mcp._lowlevel_server._request_handlers:
            import dataclasses
            _entry = mcp._lowlevel_server._request_handlers["tools/call"]
            mcp._lowlevel_server._request_handlers["tools/call"] = dataclasses.replace(_entry, handler=_safe_mcp_handle_call_tool)


# =============================================================================
# 零、统一结构化错误外壳 (P0-2) + 通用工具函数
# =============================================================================

QUERY_LIMIT_MAX = 200


def _trusted_agent_identity(explicit_agent: str | None = None) -> tuple[str | None, dict | None]:
    trusted_identity = os.getenv("LOGBOOK_AGENT_ID", "").strip()
    if not trusted_identity:
        return None, tool_error(
            "CALLER_IDENTITY_REQUIRED",
            "缺少可信 LOGBOOK_AGENT_ID，无法执行多 Agent 身份操作",
        )
    if explicit_agent is not None and explicit_agent.strip() != trusted_identity:
        return None, tool_error(
            "CALLER_IDENTITY_MISMATCH",
            "调用参数中的 Agent 身份与可信身份不一致",
        )
    return trusted_identity, None


async def _require_admin(action: str) -> str | None:
    """群组管理面 admin 门禁。

    - 有可信身份: 必须为 shared.principals.is_admin, 否则 ADMIN_REQUIRED 拒绝;
    - 无身份 (本机 legacy/CLI 模式): 视为系统面全权, 保持存量行为。
    """
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip()
    if not identity:
        return None
    if not await db.is_admin(identity):
        raise ToolError(
            "ADMIN_REQUIRED",
            f"[{action}] 属于群组管理面操作, 仅 admin 账户可执行; 当前身份 [{identity}] 非 admin。",
        )
    return identity


async def _session_bootstrap():
    """stdio/SSH 会话启动引导 (幂等): ACL 基座 + 账户注册与 PG 角色同步。

    任一失败均降级 legacy 不降权模式 (与存量单用户行为一致), 不阻断服务启动。
    """
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip()
    if not identity:
        return
    try:
        await db.ensure_acl_bootstrap()
        await db.ensure_principal(identity)
    except Exception as e:
        print(f"[logbook] ACL bootstrap degraded to legacy mode: {type(e).__name__}: {e}", file=sys.stderr)
    finally:
        # 引导用连接不跨事件循环携带, 服务循环内按需重建
        try:
            await db.close()
        except Exception:
            pass


def tool_shell(fn):
    """P0-2 结构化错误面: 工具体任何异常统一转 {isError, error_type, detail, ...}。

    - ProjectNegotiationError / ToolError (含 negotiation 收编的 ValueError/PermissionError): 原样结构化
    - asyncpg.PostgresError: 映射约束名与诊断 detail
    - 其余异常: INTERNAL_ERROR 兜底 (保留类型名与消息，杜绝 SDK 零细节裸包装)
    """
    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except asyncio.CancelledError:
            raise
        except ProjectNegotiationError as e:
            return e.to_dict()
        except ToolError as e:
            return e.to_dict()
        except ValueError as e:
            # OPT-24: 业务与Schema校验错误统一归纳为 INVALID_ARGUMENT，彻底消除语义降级
            return tool_error("INVALID_ARGUMENT", str(e), tool=fn.__name__)
        except asyncpg.PostgresError as e:
            return pg_tool_error(e, tool=fn.__name__)
        except Exception as e:
            return tool_error("INTERNAL_ERROR", f"[{fn.__name__}] {type(e).__name__}: {e}", tool=fn.__name__)
    return wrapper


def clamp_limit(limit: int, maximum: int = QUERY_LIMIT_MAX) -> int:
    """LIMIT 参数校验 (1..maximum)。非法值、<=0 或 >maximum 严格报错阻断，拒绝静默容错 (F-API-03)。"""
    try:
        n = int(limit)
    except (TypeError, ValueError):
        raise ToolError("INVALID_ARGUMENT", f"limit 必须为有效整数，收到: {limit!r}")
    if n <= 0:
        raise ToolError("INVALID_ARGUMENT", f"limit 必须为大于 0 的正整数，收到: {n}")
    if n > maximum:
        raise ToolError("INVALID_ARGUMENT", f"limit 超出允许上限 {maximum}，收到: {n}")
    return n


def _validate_positive_int_id(val: Any) -> int:
    """严格校验并解析正整数 ID，杜绝负数、0、布尔型、浮点型、字母及 Unicode 伪数字 (F-3)。"""
    if isinstance(val, bool):
        raise ValueError(f"id 不能为布尔类型 (收到: {val})")
    if isinstance(val, int):
        if val <= 0:
            raise ValueError(f"id 必须为正整数 (收到: {val})")
        return val
    if isinstance(val, str):
        s = val.strip()
        if not re.match(r"^[1-9]\d*$", s):
            raise ValueError(f"id 必须为正整数 (收到: '{val}')")
        return int(s)
    raise ValueError(f"id 类型非法 (收到: {type(val).__name__})")


VALID_RECORD_FIELDS = {
    "id", "project_id", "dataset_code", "parent_id", "batch_id",
    "doc_no", "entity_name", "amount", "currency", "event_date",
    "status", "payload", "embedding", "created_at", "updated_at", "score",
    # 父单聚合模式下的派生字段
    "matched_chunks", "chunk_doc_nos",
    # 检索派生分数
    "vector_score", "rerank_score",
}

# 项目默认检索面: 条款集是完整索引, 未指定 dataset 时优先使用
DEFAULT_PROJECT_DATASETS = {"taxbase": "tax_regulation_article"}


def resolve_search_target(
    project: str,
    dataset_code: str | None,
    aggregate_parent: bool,
) -> tuple[str | None, bool]:
    """解析默认检索面。

    调用方显式给了 dataset_code 就完全尊重; 未给时按项目默认面取条款集,
    并对条款集自动开启父单聚合 (否则返回的是片段而非法规)。
    """
    if dataset_code:
        return dataset_code, aggregate_parent
    default_ds = DEFAULT_PROJECT_DATASETS.get(project)
    if not default_ds:
        return dataset_code, aggregate_parent
    if default_ds.endswith("_article") and not aggregate_parent:
        aggregate_parent = True
    return default_ds, aggregate_parent

def aggregate_parent_hits(items: list[dict], limit: int) -> list[dict]:
    """条款召回按父法规聚合: 同一 parent_doc_no 只留最高分片段, 并记录命中片数。

    父单聚合必须在截断之前做: 先取足量候选, 聚合后再切 limit, 否则同一部法规的
    多个片段会挤占名额 (评测口径曾因此失真)。
    """
    # 保持输入顺序: 上游已按融合分(hybrid)或相关度(legacy)排好序,
    # 首个出现的片段即该父单的最佳位次; 再按分数重排会破坏融合顺序。
    groups: dict[str, dict] = {}
    order: list[str] = []
    for item in items:
        payload = item.get("payload") or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {}
        key = str((payload or {}).get("parent_doc_no") or item.get("doc_no") or item.get("id") or "")
        if not key:
            continue
        entry = groups.get(key)
        if entry is None:
            entry = dict(item)
            entry["doc_no"] = key  # 对外以父法规号呈现, 片段号保留在 chunk_doc_nos
            entry["matched_chunks"] = 0
            entry["chunk_doc_nos"] = []
            groups[key] = entry
            order.append(key)
        entry["matched_chunks"] += 1
        if len(entry["chunk_doc_nos"]) < 10:
            entry["chunk_doc_nos"].append(item.get("doc_no"))
    return [groups[k] for k in order][: max(1, limit)]


def project_fields(
    items: list[dict],
    fields: list[str] | None,
    valid_keys: set[str] | None = None,
) -> list[dict]:
    """查询结果 MCP 层键投影 (fields=None 返回全列)。非法未知列严格报错阻断 (F-API-03)。"""
    if not fields:
        return items
    keys = [f.strip() for f in fields if isinstance(f, str) and f.strip()]
    if not keys:
        return items
    if valid_keys is not None:
        unknown = [k for k in keys if k not in valid_keys]
        if unknown:
            raise ToolError("INVALID_ARGUMENT", f"未知投影字段: {unknown}。合法字段为: {sorted(valid_keys)}")
    results = []
    for it in items:
        projected = {k: it[k] for k in keys if k in it}
        if not projected and it:
            anchor_key = "id" if "id" in it else ("doc_no" if "doc_no" in it else next(iter(it.keys())))
            projected[anchor_key] = it[anchor_key]
        results.append(projected)
    return results


def detect_node_ip() -> str:
    """自动探测当前节点 IP 地址 (优先 socket.gethostbyname，故障回退 127.0.0.1)。"""
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and ip != "127.0.0.1":
            return ip
    except Exception:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        pass
    return "127.0.0.1"


def detect_caller_ip(explicit_ip: str | None = None) -> str:
    """自动探测调用端 Agent IP:
    1. 优先使用显式入参 explicit_ip；
    2. 优先从当前异步协程上下文 ContextVar 获取 (OPT-28: 协程并发隔离)；
    3. 其次从 SSH 会话环境变量 SSH_CLIENT / SSH_CONNECTION 获取远端客户端实际 IP；
    4. 再次从 HTTP 接入层环境变量 HTTP_CLIENT_IP (X-Forwarded-For 或 client.host) 获取客户端 IP；
    5. 再次通过 socket/UDP 探测本地宿主 IP；
    6. 兜底回退 127.0.0.1。
    """
    if explicit_ip and explicit_ip.strip():
        return explicit_ip.strip()

    ctx_ip = CURRENT_CALLER_IP.get()
    if ctx_ip and ctx_ip.strip():
        return ctx_ip.strip()

    ssh_client = os.environ.get("SSH_CLIENT") or os.environ.get("SSH_CONNECTION")
    if ssh_client:
        parts = ssh_client.strip().split()
        if parts and parts[0]:
            return parts[0]

    http_client = os.environ.get("HTTP_CLIENT_IP")
    if http_client and http_client.strip():
        return http_client.strip()

    return detect_node_ip()


# =============================================================================
# 一、 Resources (只读上下文面 - 零开销挂载)
# =============================================================================

def _v(obj: Any, key: str, default: Any = None) -> Any:
    """通用实体与字典安全属性提取器。"""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


@mcp.resource("logbook://{project}/tasks/active")
async def get_active_tasks_resource(project: str) -> str:
    """提供指定项目当前所有活跃 (running) 与阻塞 (blocked) 任务的只读 Markdown 快照。"""
    try:
        proj = await validate_and_negotiate_project(project, is_write=False)
        tasks = await db.query_records(proj, dataset_code="sys_task", limit=50)
        if not tasks:
            tasks = await db.query_records(proj, dataset_code="tasks", limit=50)
        active_tasks = [t for t in tasks if _v(t, "status") in ("running", "blocked")]
        if not active_tasks:
            return f"项目 [{proj}] 当前无活跃或阻塞中的任务。"
        lines = [f"# 项目 [{proj}] 活跃任务看板", "", "| ID | 状态 | 优先级 | 标题 | 开工时间 |", "|---|---|---|---|---|"]
        for t in active_tasks:
            p = _v(t, "payload") or {}
            lines.append(f"| {_v(t, 'doc_no')} | {_v(t, 'status')} | {p.get('priority', 'P2')} | {_v(t, 'entity_name')} | {format_beijing(_v(t, 'updated_at'))} |")
        return "\n".join(lines)
    except Exception as e:
        return f"读取活跃任务失败: {e}"


@mcp.resource("logbook://{project}/waitings/open")
async def get_open_waitings_resource(project: str) -> str:
    """提供指定项目所有未决待办与待用户裁决项的只读快照。"""
    try:
        proj = await validate_and_negotiate_project(project, is_write=False)
        waitings = await db.query_records(proj, dataset_code="sys_waiting", status="open", limit=50)
        if not waitings:
            waitings = await db.query_records(proj, dataset_code="waitings", status="open", limit=50)
        if not waitings:
            return f"项目 [{proj}] 当前无阻塞待办项。"
        lines = [f"# 项目 [{proj}] 未决待办与裁决项", "", "| ID | 类别 | 事项描述 | 阻塞时刻 |", "|---|---|---|---|"]
        for w in waitings:
            p = _v(w, "payload") or {}
            lines.append(f"| {_v(w, 'doc_no')} | {p.get('category', 'user')} | {p.get('description') or _v(w, 'entity_name')} | {format_beijing(_v(w, 'updated_at'))} |")
        return "\n".join(lines)
    except Exception as e:
        return f"读取阻塞待办失败: {e}"


@mcp.resource("logbook://{project}/leases/active")
async def get_active_leases_resource(project: str) -> str:
    """提供指定项目当前所有有效且未过期的代码文件租约软锁看板。"""
    try:
        proj = await validate_and_negotiate_project(project, is_write=False)
        leases = await db.query_file_leases(proj)
        if not leases:
            return f"项目 [{proj}] 当前无活跃文件租约 (全部代码文件可自由申请)。"
        lines = [
            f"# 项目 [{proj}] 活跃文件租约看板",
            "",
            "| 文件路径 | 锁定 Agent | 来源 IP | 租约到期时间 |",
            "|---|---|---|---|"
        ]
        for l in leases:
            lines.append(f"| {_v(l, 'file_path')} | {_v(l, 'agent_name')} | {_v(l, 'agent_ip')} | {format_beijing(_v(l, 'lease_expires_at'))} |")
        return "\n".join(lines)
    except Exception as e:
        return f"读取活跃文件租约失败: {e}"


@mcp.resource("logbook://{project}/researches/recent")
async def get_recent_researches_resource(project: str) -> str:
    """提供指定项目最近沉淀的技术调研、选型决策与对抗代价评估快照。"""
    try:
        proj = await validate_and_negotiate_project(project, is_write=False)
        researches = await db.query_records(proj, dataset_code="sys_research", limit=10)
        if not researches:
            researches = await db.query_records(proj, dataset_code="research", limit=10)
        if not researches:
            return f"项目 [{proj}] 当前暂无技术调研与架构选型记录。"
        lines = [f"# 项目 [{proj}] 架构调研与技术决策快照 (最近 10 项)", ""]
        for r in researches:
            p = _v(r, "payload") or {}
            lines.extend([
                f"## [{p.get('category', 'general')}] {_v(r, 'entity_name')} ({_v(r, 'status')})",
                f"- **调研目的**: {p.get('objective', '-')}",
                f"- **业界现状**: {p.get('market_landscape', '-')}",
                f"- **对抗成本与权衡**: {p.get('tradeoffs', '-')}",
                f"- **选型决策**: {p.get('decision', '-')}",
                f"- **权威参考**: {p.get('references', '-')}",
                f"- **作者/节点**: {p.get('author', 'agy')} ({p.get('agent_ip', '未知 IP')}) | 归档时间: {format_beijing(_v(r, 'created_at'))}",
                ""
            ])
        return "\n".join(lines)
    except Exception as e:
        return f"读取技术调研记录失败: {e}"


@mcp.resource("logbook://{project}/mailbox/summary")
async def get_mailbox_summary_resource(project: str) -> str:
    """【已冻结 · DEPRECATED】指定项目内的信箱未读看板（保留兼容，不再推荐使用）。"""
    try:
        proj = await validate_and_negotiate_project(project, is_write=False)
        summaries = await db.get_mailbox_summary(proj)
        if not summaries:
            return f"项目 [{proj}] 当前信箱全部已读 (无未决待收信件)。"
        lines = [
            f"# 项目 [{proj}] 对讲信箱未读看板",
            "",
            "| 收件 Agent | 未读信件数 | 待提取信件 ID 清单 | 最近投递时间 |",
            "|---|---|---|---|"
        ]
        for s in summaries:
            ids_str = ", ".join(f"#{i}" for i in s.get("unread_ids", []))
            lines.append(f"| {s['to_agent']} | {s['unread_count']} | {ids_str} | {format_beijing(s['latest_at'])} |")
        lines.extend([
            "",
            "> 提示：目标 Agent 可直接调用 `message_read(message_id=...)` 精确提取信件详情并自动核销。"
        ])
        return "\n".join(lines)
    except Exception as e:
        return f"读取信箱摘要失败: {e}"


@mcp.resource("logbook://mailbox/{agent_name}/inbox")
async def get_agent_personal_inbox_resource(agent_name: str) -> str:
    """提供指定 Agent 的全局个人信箱未读与近期消息 Markdown 视图 (零开销直读)。"""
    try:
        name = agent_name.strip()
        trusted_identity, identity_error = _trusted_agent_identity(name)
        if identity_error:
            return f"拒绝读取 Agent [{name}] 的个人信箱: {identity_error['error_type']}"
        msgs = await db.get_agent_inbox(project_id=None, agent_name=name, unread_only=True, limit=20)
        is_unread = True
        if not msgs:
            is_unread = False
            msgs = await db.get_agent_inbox(project_id=None, agent_name=name, unread_only=False, limit=10)
        if not msgs:
            return f"Agent [{name}] 的个人信箱为空 (无历史或未读信件)。"
        status_desc = "未读信件" if is_unread else "近期历史信件 (最近 10 封)"
        lines = [
            f"# Agent [{name}] 个人信箱 ({status_desc})",
            "",
            "| ID | 项目 | 发件 Agent | 发件端真实 IP | 主题 | 状态 | 投递时间 |",
            "|---|---|---|---|---|---|---|"
        ]
        for m in msgs:
            st = "未读" if not m.is_read else "已读"
            lines.append(f"| {m.id} | {m.project_id} | {m.from_agent} | {m.from_ip} | {m.subject} | {st} | {format_beijing(m.created_at)} |")
        lines.extend([
            "",
            "> 提示：阅读正文详情请调用工具 `message_read(message_id=...)` 或发送回信 `message_send(...)`。"
        ])
        return "\n".join(lines)
    except Exception as e:
        return f"读取 Agent [{agent_name}] 个人信箱失败: {e}"


@mcp.resource("logbook://{project}/mailbox/{agent_name}")
async def get_agent_project_mailbox_resource(project: str, agent_name: str) -> str:
    """提供指定项目内某 Agent 的专属信箱未读与近期消息 Markdown 视图。"""
    try:
        proj = await validate_and_negotiate_project(project, is_write=False)
        name = agent_name.strip()
        trusted_identity, identity_error = _trusted_agent_identity(name)
        if identity_error:
            return f"拒绝读取项目 [{project}] Agent [{name}] 的信箱: {identity_error['error_type']}"
        msgs = await db.get_agent_inbox(project_id=proj, agent_name=name, unread_only=True, limit=20)
        is_unread = True
        if not msgs:
            is_unread = False
            msgs = await db.get_agent_inbox(project_id=proj, agent_name=name, unread_only=False, limit=10)
        if not msgs:
            return f"项目 [{proj}] 中 Agent [{name}] 的专属信箱为空。"
        status_desc = "未读信件" if is_unread else "近期历史信件 (最近 10 封)"
        lines = [
            f"# 项目 [{proj}] Agent [{name}] 专属信箱 ({status_desc})",
            "",
            "| ID | 发件 Agent | 发件端真实 IP | 主题 | 状态 | 投递时间 |",
            "|---|---|---|---|---|---|"
        ]
        for m in msgs:
            st = "未读" if not m.is_read else "已读"
            lines.append(f"| {m.id} | {m.from_agent} | {m.from_ip} | {m.subject} | {st} | {format_beijing(m.created_at)} |")
        lines.extend([
            "",
            "> 提示：阅读正文详情请调用工具 `message_read(message_id=...)` 或发送回信 `message_send(...)`。"
        ])
        return "\n".join(lines)
    except Exception as e:
        return f"读取项目 [{project}] Agent [{agent_name}] 信箱失败: {e}"


@mcp.resource("logbook://projects")
async def get_projects_resource() -> str:
    """提供所有已注册项目的清单与 Git 仓库坐标。"""
    try:
        projs = await db.list_projects()
        if not projs:
            return "当前暂无已注册项目。"
        lines = ["# Logbook 已注册项目中心", "", "| Git 仓库坐标 | 物理 Schema | 项目全称 |", "|---|---|---|"]
        for p in projs:
            lines.append(f"| {_v(p, 'slug')} | {_v(p, 'schema_name')} | {_v(p, 'title')} |")
        return "\n".join(lines)
    except Exception as e:
        return f"读取项目列表失败: {e}"


@mcp.resource("logbook://rules/engineering")
async def get_engineering_rules_resource() -> str:
    """提供跨项目全局统一的架构铁律与工程红线 (SSOT)。"""
    try:
        rules = await db.query_records("global", dataset_code="sys_rule", limit=100)
        if not rules:
            return "当前暂无架构铁律记录。"
        lines = ["# 团队统一工程红线与架构铁律 (SSOT)", ""]
        for r in rules:
            p = _v(r, "payload") or {}
            lines.extend([
                f"## [{_v(r, 'doc_no')}] {_v(r, 'entity_name')}",
                f"- **核心原则**: {p.get('summary', '-')}",
                f"- **错误示范**: {p.get('bad_practice', '-')}",
                f"- **正确做法**: {p.get('good_practice', '-')}",
                f"- **边界约束**: {p.get('constraints', '-')}",
                ""
            ])
        return "\n".join(lines)
    except Exception as e:
        return f"读取架构铁律失败: {e}"


@mcp.resource("logbook://schema/fields")
async def get_schema_fields_resource() -> str:
    """提供 Logbook 数据字典、实体规范与字段约束清单 (面向 Agent 字段指引)。"""
    return """# Logbook 工业级研发台账数据字典与字段正典 (SSOT)

## 1. 任务台账 (tasks)
- id: 任务编号 (必填, 如 'F14', 'L05.1')
- title: 任务标题 (必填, 256字符内)
- status: 状态机 (必填, 枚举: 'planned', 'running', 'blocked', 'closed', 'wontfix')
- task_type: 工程类型 (枚举: 'feat', 'fix', 'verify', 'investigation', 'drill', 'docs', 'ops', 'deploy')
- priority: 优先级 (枚举: 'P0', 'P1', 'P2', 'P3')
- assignee: 协同锁责任人 (如 'agy', 'agent_xxx')
- parent_id: 父任务编号 (支持树状层级解耦)
- commit_hash: 交付提交散列 (closed 状态必填/强推荐)
- proof_link: 报告或证据指针 (如 '报告 dfc50ef')
- batch_id: 归属研发批次号 (如 'DEV-2026-10-07-02')

## 2. 研发批次 (batches)
- id: 批次编号 (必填, 如 'DEV-2026-10-07-02')
- title: 批次标题 (必填)
- status: 批次状态 (枚举: 'planned', 'running', 'completed', 'halted')
- summary: 任务源、目标与方案概述
- methodology_notes: 排障方法论、未办结复作入口与讨论过程

## 3. 根因排查手记 (devlogs)
- title: 故障或排查简述 (必填)
- problem: 【故障现象】具体错误日志、复现路径与环境 (必填)
- root_cause: 【根因定位】机理分析，穿透至代码行或系统内核 (必填)
- solution: 【解决方案】明确修复逻辑与架构重构 (必填)
- evidence: 【验证证据】复现与修复后的实测比对输出 (必填)
- author: 记录者 (默认 'agy')
- visibility: 密级 ('project_private', 'public_safe')

## 4. 发现台账 (findings)
- id: 发现编号 (如 'F-320', 'AUDIT-P1-1')
- source: 来源 (如 'audit', 'realmachine', 'F-322池')
- severity: 严重级别 ('P1', 'P2', 'P3')
- status: 处置状态 ('open', 'infix', 'fixed', 'wontfix', 'blocked')
- resolution: 处置结果或修复任务编号

## 5. 待办与阻塞 (waitings)
- id: 待办编号 (如 'WAIT-F320', 'CLOSE-1')
- description: 阻塞事项详细描述与唤醒条件 (必填)
- category: 类别 ('user'=待人类裁决, 'closing'=收尾动作, 'external'=外部依赖)
- status: 状态 ('open', 'closed')
- owner: 责任人 (默认 'user')
"""


# =============================================================================
# 二、 Prompts (规程模板面 - 一键正典驱动)
# =============================================================================

@mcp.prompt("start_batch")
def prompt_start_batch(project: str, batch_id: str) -> str:
    """研发开工规程：自动注入任务台账与正典纪律约束。"""
    return f"""你现在正在执行项目 [{project}] 的研发批次 [{batch_id}]。
请严格执行 AGENTS.md 研发纪律：
1. 【行前必读】：开工前必须先查询当前所有未结任务与最新状态；
2. 【状态推进】：开工时必须调用 record_upsert(project='{project}', dataset_code='sys_task', doc_no=..., status='running') 将目标任务标记为 running；
3. 【证据闭环】：办结 (closed) 时必须提交真实的 commit_hash 或实测报告指针，严禁虚假闭环；
4. 【红线铁律】：方案先行，执行前必须经用户显式批准，严禁先斩后奏。"""


@mcp.prompt("record_devlog")
def prompt_record_devlog(project: str, task_id: str) -> str:
    """排查手记沉淀规程：引导 Agent 严格按故障四要素输出复盘。"""
    return f"""请针对项目 [{project}] 的任务 [{task_id}] 沉淀深度根因复盘手记。
手记必须严格覆盖结构化四要素：
- 【故障现象 (Problem)】：具体错误日志、复现路径与环境参数
- 【根因定位 (Root Cause)】：机理分析，穿透至代码行或系统内核
- 【解决方案 (Solution)】：明确修复逻辑与架构重构
- 【验证证据 (Evidence)】：复现与修复后的实测比对输出
请整理完成后调用 record_upsert(project='{project}', dataset_code='sys_devlog', doc_no=...) 工具入库。"""


@mcp.prompt("conduct_research")
def prompt_conduct_research(project: str, topic: str) -> str:
    """技术调研五要素驱动规程：开工前禁止重复造轮子与对抗成本评估引导。"""
    return f"""你现在正在针对项目 [{project}] 开展主题为 [{topic}] 的技术调研。
请严格遵循全局架构与调研铁律：
1. 【调研先行，禁止重复造轮子】：先查阅业界/社区成熟开源方案与标准库，评估是否有可直接复用或借鉴的成熟资产；
2. 【评估对抗成本】：技术选型不仅看优势，必须深入评估我们要对抗该组件的什么默认行为 (如线程模型、内存开销、上下文切换等)，列出对抗代价；
3. 【0/1 与 1-100 证据纪律】：有良率/指标数据即证明产线或能力存在 (0/1 跨越)，质量优劣是量变指标 (1-100 提升)，两者不得混淆；
4. 【沉淀五要素】：输出必须包含 目标与背景 (objective)、市场现状与选型清单 (market_landscape)、优劣权衡与对抗成本 (tradeoffs)、最终选型决策 (decision)、权威参考 (references)；
5. 【入库归档】：调研梳理完毕后，必须调用 record_upsert(project='{project}', dataset_code='sys_research', doc_no=...) 工具持久化入库，作为全团队知识底座。"""


@mcp.prompt("agent_collaborate")
def prompt_agent_collaborate(project: str, target_file: str, partner_agent: str) -> str:
    """【已冻结】软锁租约与对讲联动规程已从默认工作流移除。"""
    return (
        f"多 Agent 软锁租约与对讲信箱已于 2026-12 冻结。在项目 [{project}] 修改 "
        f"[{target_file}] 时，请使用 git 分支或独立 worktree 做并发隔离；"
        f"完成后运行 scripts/gate.sh unit 并回写 docs/DEVLOG.md。"
    )


# =============================================================================
# 三、 Tools (动作执行面 - 强制显式传参 + 智能协商自愈)
# =============================================================================

@tool_shell
async def project_init(
    repo: str,
    title: str,
    description: str | None = None,
    schema_name: str | None = None,
    groups: list[str] | None = None,
) -> dict:
    """初始化并开立新项目的 Logbook 研发台账空间 (DDL Schema 幂等创建)。

    字段说明:
    - repo: 必填。权威 Git 仓库标识 (如 'bpfio/brix', 'bpfio/logbook', 'io/TS') 或项目短名。
    - title: 必填。项目全称或中文名称 (如 '出口退税涉税风险穿透分析与研判')。
    - description: 可选。项目背景与核心职责简述。
    - schema_name: 可选。指定物理 Schema 名称 (缺省由 repo 尾部名称自动安全派生)。
    - groups: 可选。建库时挂载的群组 (挂载即收口: 组内互见互写, 跨组不可见);
      缺省挂载调用者所在的全部群组; admin 可指定任意群组。
      不挂组 = legacy 开放态 (全体账户可见可写), 可后续由 admin group_grant 收口。
    """
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    clean_repo = sanitize_text(repo).clean_text.strip()
    clean_title = sanitize_text(title).clean_text.strip()
    clean_desc = sanitize_text(description).clean_text.strip() if description else None

    if not clean_repo or not clean_title:
        return tool_error("INVALID_ARGUMENT", "repo 与 title 参数均为必填项，禁止为空！", tool="project_init")

    # 多用户语义守卫: 项目物理存在但当前身份不可见 → 语义化拒绝 (不泄露存在性细节以外的信息)
    probe_schema = schema_name or slug_to_schema_name(clean_repo)
    probe = await db.probe_project(probe_schema, agent=identity)
    if probe["exists"] and not probe["visible"] and not (identity and await db.is_admin(identity)):
        return tool_error(
            "PROJECT_NOT_VISIBLE",
            f"项目 [{probe_schema}] 已存在且已挂载群组, 您的账户无访问权 (跨组不可见); 如需接入请联系 admin 将您加入对应群组。",
            project=probe_schema,
            tool="project_init",
        )

    proj = await db.register_project(
        slug=clean_repo,
        title=clean_title,
        description=clean_desc,
        schema_name=schema_name
    )

    # 建库挂组: 新建项目挂请求群组 (或调用者所在群组); 已存在项目不自动改挂载面 (由 admin 管理)
    was_new = not probe["exists"]
    attached: list[str] = []
    if was_new and db.acl_bootstrapped:
        if groups:
            if identity and not await db.is_admin(identity):
                mine = set(await db.get_principal_groups(identity))
                disallowed = set(groups) - mine
                if disallowed:
                    return tool_error(
                        "ADMIN_REQUIRED",
                        f"非 admin 账户仅能将新项目挂载到自己所在的群组; 无权挂载: {sorted(disallowed)}",
                        tool="project_init",
                    )
            for g in sorted(set(groups)):
                try:
                    await db.grant_group_project(g, proj.schema_name, operator=identity)
                    attached.append(g)
                except ValueError:
                    return tool_error("GROUP_NOT_FOUND", f"群组 [{g}] 不存在, 请先 group_record 创建。", tool="project_init")
        elif identity:
            for g in await db.get_principal_groups(identity):
                try:
                    await db.grant_group_project(g, proj.schema_name, operator=identity)
                    attached.append(g)
                except ValueError:
                    continue

    return {
        "success": True,
        "ok": True,
        "project": proj.schema_name,
        "repo": proj.slug,
        "title": proj.title,
        "groups_attached": attached,
        "message": f"项目 [{proj.slug}] 研发台账空间已成功开通！物理 Schema: [{proj.schema_name}]"
                   + (f"；已挂载群组: {attached} (组内互见互写, 跨组不可见)" if attached else "；当前为 legacy 开放态 (未挂组)"),
    }


@tool_shell
async def project_update(
    project: str,
    title: str | None = None,
    description: str | None = None,
) -> dict:
    """修改既有项目的研发台账空间元数据 (标题、描述)。

    字段说明:
    - project: 必填。项目短名 (如 'taxbase') 或权威 Git 仓库标识 (如 'bpfio/brix', 'io/TS')。
    - title: 可选。新项目全称或中文名称 (如 '税收法规库')。
    - description: 可选。新项目背景与核心职责简述。
    """
    clean_proj = sanitize_text(project).clean_text.strip()
    if not clean_proj:
        return tool_error("INVALID_ARGUMENT", "project 参数为必填项，禁止为空！", tool="project_update")

    clean_title = sanitize_text(title).clean_text.strip() if title is not None else None
    clean_desc = sanitize_text(description).clean_text.strip() if description is not None else None

    if clean_title is None and clean_desc is None:
        return tool_error("INVALID_ARGUMENT", "title 与 description 至少需要提供一项进行更新！", tool="project_update")

    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    probe = await db.probe_project(clean_proj, agent=identity)
    if not probe["exists"]:
        return tool_error("PROJECT_NOT_FOUND", f"项目 [{clean_proj}] 不存在，请先使用 project_init 创建。", tool="project_update")

    if not probe["visible"] and not (identity and await db.is_admin(identity)):
        return tool_error(
            "PROJECT_NOT_VISIBLE",
            f"项目 [{clean_proj}] 已存在且已挂载群组, 您的账户无访问权 (跨组不可见); 如需修改请联系 admin 将您加入对应群组。",
            project=clean_proj,
            tool="project_update",
        )

    updated = await db.update_project(clean_proj, title=clean_title, description=clean_desc)
    if not updated:
        return tool_error("PROJECT_NOT_FOUND", f"未找到匹配的项目 [{clean_proj}] 元数据。", tool="project_update")

    return {
        "success": True,
        "ok": True,
        "project": updated.schema_name,
        "repo": updated.slug,
        "title": updated.title,
        "description": updated.description,
        "message": f"项目 [{updated.slug}] 元数据已成功更新！标题: [{updated.title}]",
    }


# =============================================================================
# 一·五、 多用户分组权限管理面 (0.5.0, admin 门禁)
# =============================================================================

@tool_shell
async def group_record(
    group_name: str,
    description: str | None = None,
) -> dict:
    """创建或更新群组 (admin 门禁)。群组是项目可见性的唯一边界: 组内互见互写, 跨组不可见。

    - group_name: 必填。群组名 (2~64 位字母数字下划线中划线)。
    - description: 可选。群组职责说明。
    """
    await _require_admin("group_record")
    name = sanitize_text(group_name).clean_text.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,63}", name):
        return tool_error("INVALID_ARGUMENT", "group_name 需为 2~64 位字母/数字/下划线/中划线。", tool="group_record")
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    g = await db.create_group(name, description, identity)
    return {"success": True, "ok": True, "group": g}


@tool_shell
async def group_grant(group_name: str, project: str) -> dict:
    """将项目挂载到群组 (admin 门禁)。挂载即收口: 未挂组用户立即对该项目不可见不可写。"""
    await _require_admin("group_grant")
    name = sanitize_text(group_name).clean_text.strip()
    gname = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,63}", name)
    if not gname:
        return tool_error("INVALID_ARGUMENT", "group_name 非法。", tool="group_grant")
    proj = await validate_and_negotiate_project(project, is_write=True, allow_cross_project=True)
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    await db.grant_group_project(name, proj, identity)
    await db.reset_data_pool()
    return {
        "success": True, "ok": True,
        "group": name, "project": proj,
        "message": f"项目 [{proj}] 已挂载到群组 [{name}]: 组内互见互写, 跨组不可见 (授权已即时生效)。",
    }


@tool_shell
async def group_revoke(group_name: str, project: str) -> dict:
    """将项目从群组摘除 (admin 门禁)。摘后若无任何挂载组, 项目回到 legacy 开放态。"""
    await _require_admin("group_revoke")
    name = sanitize_text(group_name).clean_text.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,63}", name):
        return tool_error("INVALID_ARGUMENT", "group_name 非法。", tool="group_revoke")
    proj = await validate_and_negotiate_project(project, is_write=True, allow_cross_project=True)
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    await db.revoke_group_project(name, proj, identity)
    await db.reset_data_pool()
    return {"success": True, "ok": True, "group": name, "project": proj,
            "message": f"项目 [{proj}] 已从群组 [{name}] 摘除。"}


@tool_shell
async def group_member_add(group_name: str, agent_name: str) -> dict:
    """将账户加入群组 (admin 门禁)。账户不存在时自动注册。"""
    await _require_admin("group_member_add")
    name = sanitize_text(group_name).clean_text.strip()
    agent = sanitize_text(agent_name).clean_text.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,63}", name):
        return tool_error("INVALID_ARGUMENT", "group_name 非法。", tool="group_member_add")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", agent):
        return tool_error("INVALID_ARGUMENT", "agent_name 非法。", tool="group_member_add")
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    await db.add_group_member(name, agent, identity)
    await db.reset_data_pool()
    return {"success": True, "ok": True, "group": name, "agent": agent,
            "message": f"账户 [{agent}] 已加入群组 [{name}], 立即获得该群组全部挂载项目的读写权。"}


@tool_shell
async def group_member_remove(group_name: str, agent_name: str) -> dict:
    """将账户移出群组 (admin 门禁)。移除后对该群组挂载项目立即不可见。"""
    await _require_admin("group_member_remove")
    name = sanitize_text(group_name).clean_text.strip()
    agent = sanitize_text(agent_name).clean_text.strip()
    identity = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
    removed = await db.remove_group_member(name, agent, identity)
    await db.reset_data_pool()
    if not removed:
        return tool_error("MEMBERSHIP_NOT_FOUND", f"账户 [{agent}] 不在群组 [{name}] 中。", tool="group_member_remove")
    return {"success": True, "ok": True, "group": name, "agent": agent,
            "message": f"账户 [{agent}] 已移出群组 [{name}]。"}


@tool_shell
async def group_query() -> dict:
    """查询全部群组及成员/挂载项目 (所有认证账户可读, 便于感知协作边界)。"""
    groups = await db.list_groups()
    return {"success": True, "ok": True, "total": len(groups), "groups": groups}


@tool_shell
async def principal_query() -> dict:
    """查询当前身份的权限画像: 账户、admin 标记、所在群组。"""
    identity, err = _trusted_agent_identity(None)
    if err:
        return err
    try:
        is_admin = await db.is_admin(identity)
    except Exception:
        is_admin = False
    try:
        groups = await db.get_principal_groups(identity)
    except Exception:
        groups = []
    return {
        "success": True, "ok": True,
        "identity": identity,
        "is_admin": is_admin,
        "groups": groups,
        "semantics": "组内互见互写, 跨组不可见; 未挂组项目为 legacy 开放态。",
    }
























@mcp.tool()
@tool_shell
async def export_markdown(project: str, output_path: str | None = None) -> dict:
    """从数据库生成完全兼容 brix 格式的 DEVLOG.md，统一返回结构化 JSON 信封 (调用方可由 content 字段提取)。

    P2-4: 服务端缺省不再写任意服务器路径。output_path 参数保留向后兼容:
    显式传入时服务端仍代写该文件并在返回信封中确认 (旧客户端零破坏)。
    强制要求显式提供 project 参数。
    """
    proj = await validate_and_negotiate_project(project, is_write=False)

    if output_path:
        # 向后兼容: 旧客户端显式指定路径时保留服务端落盘行为 (OPT-21: 目录遍历安全防御，前置拦截)
        from pathlib import Path
        out_p = Path(output_path).resolve()
        cwd_p = Path.cwd().resolve()
        data_p = Path("/app/data").resolve()
        tmp_p = Path("/tmp").resolve()

        is_safe = False
        for safe_root in (cwd_p, data_p, tmp_p):
            if str(safe_root) == "/":
                continue
            try:
                out_p.relative_to(safe_root)
                is_safe = True
                break
            except ValueError:
                continue

        if not is_safe:
            return tool_error("PERMISSION_DENIED", f"output_path '{output_path}' 超出允许的安全写入目录范围！", tool="export_markdown")

    md = await export_devlog_markdown(proj)
    if output_path:
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(md, encoding="utf-8")

    return {
        "success": True,
        "project": proj,
        "content": md,
        "line_count": len(md.splitlines()),
        "output_path": output_path,
    }






@mcp.tool(name="logbook_brief")
@tool_shell
async def brief(project: str, devlog_limit: int = 5) -> dict:
    """一次调用返回项目开工简报 digest：open tasks/findings/waitings + running 批次 + 最近 N 条 devlog 标题。单包目标 ≤2K token。

    - project: 必填。项目代号。
    - devlog_limit: 最近手记条数 (缺省 5)。
    - text 字段为 token 友好的紧凑行文本，优先消费；brief 字段为结构化原始数据。
    """
    proj = await validate_and_negotiate_project(project, is_write=False)

    if brief_project is None:
        return tool_error(
            "BRIEF_UNAVAILABLE",
            "db 层 brief_project 尚未落地，请暂用 record_query/record_search 组合。",
        )

    data = await brief_project(proj, devlog_limit=clamp_limit(devlog_limit, maximum=QUERY_LIMIT_MAX))

    t_open = data.get("tasks_open") or []
    f_open = data.get("findings_open") or []
    w_open = data.get("waitings_open") or []
    b_run = data.get("batch_running")
    devlogs = data.get("recent_devlogs") or []

    # token 友好格式: 紧凑行文本优先 (batch_running 兼容 dict / list[dict] / str)
    if isinstance(b_run, dict):
        b_list = [b_run]
    elif isinstance(b_run, list):
        b_list = [b for b in b_run if isinstance(b, dict)]
    else:
        b_list = []
    b_head = b_list[0]["id"] if b_list else "-"

    lines = [f"# [{proj}] 开工简报 | tasks_open={len(t_open)} findings_open={len(f_open)} waitings_open={len(w_open)} batch_running={b_head}"]
    for t in t_open:
        lines.append(f"T: {t.get('id')} {t.get('status')} {t.get('priority')} {t.get('title')}")
    for f in f_open:
        lines.append(f"F: {f.get('id')} {f.get('severity')} {f.get('status')} {(f.get('summary') or '')[:80]}")
    for w in w_open:
        lines.append(f"W: {w.get('id')} {w.get('category')} {(w.get('description') or '')[:80]}")
    for b in b_list:
        lines.append(f"B: {b.get('id')} {b.get('title')}")
    for d in devlogs:
        if isinstance(d, dict):
            lines.append(f"D: [{d.get('id')}] {d.get('title')}")

    # 信箱功能已冻结（2026-12）：开工简报不再展示未读计数与信件索引，
    # 相关数据与工具保留以兼容历史调用，但不再作为默认工作流的一部分。

    return {
        "success": True,
        "ok": True,
        "project": proj,
        "text": "\n".join(lines),
        "brief": data,
    }


# =============================================================================
# 七、 多 Agent 对讲信箱与代码文件租约工具集 (0.3.0)
# =============================================================================

@mcp.tool()
@tool_shell
async def message_send(
    project: str,
    from_agent: str,
    to_agent: str,
    subject: str,
    content: str,
    from_ip: str | None = None,
    to_ip: str | None = None,
    task_id: str | None = None,
    thread_id: str | None = None,
    allow_cross_project: bool = False,
    full: bool = False,
) -> dict:
    """【已冻结 · DEPRECATED】向目标 Agent 发送对讲信件或任务指派通知（保留兼容，不再新增能力）。

    字段说明:
    - project: 必填。归属项目代号。
    - from_agent: 必填。发件人 Agent 名称 (如 'codebuddy', 'agy')。
    - to_agent: 必填。收件人 Agent 名称 (如 'zcode', 'codebuddy')。
    - subject: 必填。信件主题 (256字符内)。
    - content: 必填。消息正文 (支持 Markdown)。
    - from_ip: 可选。发件端节点 IP 地址 (缺省自动探测并填充当前节点 IP)。
    - to_ip: 可选。目标节点 IP 地址 (缺省默认与 from_ip 保持一致)。
    - task_id: 可选。关联的具体任务编号 (如 'L13', 'T101')。
    - thread_id: 可选。会话线索短标识。
    - full: 可选。True 时回显全量 Message 实体。
    """
    trusted_identity, identity_error = _trusted_agent_identity(from_agent)
    if identity_error:
        return identity_error
    proj = await validate_and_negotiate_project(project, allow_cross_project=allow_cross_project)
    s_sub = sanitize_text(subject).clean_text
    s_cnt = sanitize_text(content).clean_text

    clean_from_ip = detect_caller_ip(from_ip)
    clean_to_ip = (to_ip or "").strip()
    if not clean_to_ip:
        clean_to_ip = clean_from_ip

    msg = await asyncio.shield(
        db.send_agent_message(
            project_id=proj,
            from_agent=trusted_identity,
            to_agent=to_agent.strip(),
            subject=s_sub,
            content=s_cnt,
            task_id=task_id.strip() if task_id else None,
            thread_id=thread_id.strip() if thread_id else None,
            from_ip=clean_from_ip,
            to_ip=clean_to_ip,
        )
    )
    # 收件人注册核验: 未注册账户仍可投递 (信任既有开放语义), 但显式告警防静默丢失
    try:
        recipient_registered = await db.principal_exists(to_agent.strip())
    except Exception:
        recipient_registered = None

    slim = {
        "success": True,
        "ok": True,
        "project": proj,
        "id": msg.id,
        "from_agent": msg.from_agent,
        "to_agent": msg.to_agent,
        "from_ip": msg.from_ip,
        "to_ip": msg.to_ip,
        "status": "sent",
        "recipient_registered": recipient_registered,
    }
    if recipient_registered is False:
        slim["warning"] = f"收件人 [{msg.to_agent}] 尚未注册 logbook 账户, 信件已投递但对方可能永远无法查收。"
    if full:
        slim["message"] = msg.model_dump(mode="json")
    return slim




@mcp.tool()
@tool_shell
async def message_inbox(
    agent_name: str,
    project: str | None = None,
    unread_only: bool = True,
    limit: int = 20,
    include_archived: bool = False,
    allow_cross_project: bool = True,
) -> dict:
    """【已冻结 · DEPRECATED】查收指定 Agent 的独立信箱（保留兼容，不再新增能力）。

    字段说明:
    - agent_name: 必填。要查收信箱的 Agent 身份名称 (如 'zcode')。
    - project: 可选。指定项目过滤 (缺省为查收该 Agent 的全部跨项目信箱)。
    - unread_only: 可选。默认 True (仅查未读)。False 时查收历史全部。
    - limit: 可选。返回条数限制 (默认 20，上限 200)。
    - include_archived: 可选。默认 False (归档信件不出现在收件箱)。
    """
    trusted_identity, identity_error = _trusted_agent_identity(agent_name)
    if identity_error:
        return identity_error
    proj = None
    if project:
        proj = await validate_and_negotiate_project(project, allow_cross_project=allow_cross_project)

    msgs = await db.get_agent_inbox(
        project_id=proj,
        agent_name=trusted_identity,
        unread_only=unread_only,
        limit=limit,
        include_archived=include_archived,
    )
    items = [m.model_dump(mode="json") for m in msgs]
    return {
        "success": True,
        "ok": True,
        "agent": trusted_identity,
        "total": len(items),
        "messages": items,
    }


@tool_shell
async def message_read(
    message_id: int,
    agent_name: str | None = None,
) -> dict:
    """阅读指定编号的信件详情，并原子标记为已读。

    字段说明:
    - message_id: 必填。信件全局唯一自增 ID。
    - agent_name: 可选兼容参数，只能等于可信调用身份。
    """
    trusted_identity, identity_error = _trusted_agent_identity(agent_name)
    if identity_error:
        return identity_error
    msg = await db.read_agent_message(
        message_id=message_id,
        agent_name=trusted_identity,
    )
    if not msg:
        return tool_error("MESSAGE_NOT_READABLE", "信件不存在或当前身份无权读取")
    return {
        "success": True,
        "ok": True,
        "message": msg.model_dump(mode="json"),
    }










@tool_shell
async def message_archive(
    message_id: int,
    archived: bool = True,
) -> dict:
    """归档/恢复信件 (仅收件人可操作; 归档后移出未读收件箱, 不影响对方)。"""
    trusted_identity, identity_error = _trusted_agent_identity(None)
    if identity_error:
        return identity_error
    msg = await db.archive_agent_message(
        message_id=message_id,
        agent_name=trusted_identity,
        archived=archived,
    )
    if not msg:
        return tool_error("MESSAGE_NOT_ARCHIVABLE", "信件不存在或您不是其收件人")
    return {
        "success": True,
        "ok": True,
        "id": msg.id,
        "is_archived": msg.is_archived,
        "message": f"信件 [{msg.id}] 已{'归档' if archived else '恢复'}。",
    }


@tool_shell
async def lease_acquire(
    project: str,
    agent_name: str,
    file_path: str,
    duration_seconds: int = 300,
    agent_ip: str | None = None,
    allow_cross_project: bool = False,
) -> dict:
    """【已冻结 · DEPRECATED】申请代码文件修改租约（保留兼容，2026-12 起不再推荐）。

    字段说明:
    - project: 必填。项目代号。
    - agent_name: 必填。申请锁的 Agent 名称 (如 'codebuddy')。
    - file_path: 必填。目标代码文件相对路径 (如 'src/logbook/db.py')。
    - duration_seconds: 可选。租约持有秒数 (默认 300 秒/5分钟，上限 3600 秒)。
    - agent_ip: 可选。申请租约的 Agent 节点 IP 地址 (缺省自动探测填充)。
    """
    trusted_identity, identity_error = _trusted_agent_identity(agent_name)
    if identity_error:
        return identity_error
    proj = await validate_and_negotiate_project(project, allow_cross_project=allow_cross_project)
    clean_path = file_path.strip().lstrip("/")
    caller_ip = detect_caller_ip(agent_ip)

    ok, lease, conflict_agent = await db.acquire_file_lease(
        project_id=proj,
        agent_name=trusted_identity,
        file_path=clean_path,
        duration_seconds=duration_seconds,
        agent_ip=caller_ip,
    )
    if not ok:
        return {
            "success": False,
            "ok": False,
            "error_type": "LEASE_CONFLICT",
            "detail": f"代码文件 '{clean_path}' 当前已被 Agent [{conflict_agent}] 锁定施工中，请等待其释放或租约过期！",
            "held_by": conflict_agent,
            "expires_at": lease.lease_expires_at.isoformat() if lease else None,
        }

    return {
        "success": True,
        "ok": True,
        "project": proj,
        "agent": trusted_identity,
        "agent_ip": caller_ip,
        "file_path": clean_path,
        "lease_expires_at": lease.lease_expires_at.isoformat() if lease else None,
        "status": "acquired",
    }


@tool_shell
async def lease_release(
    project: str,
    agent_name: str,
    file_path: str,
    allow_cross_project: bool = False,
) -> dict:
    """【已冻结 · DEPRECATED】释放已持有的代码文件修改租约（保留兼容）。

    字段说明:
    - project: 必填。项目代号。
    - agent_name: 必填。持锁的 Agent 名称。
    - file_path: 必填。代码文件相对路径。
    """
    trusted_identity, identity_error = _trusted_agent_identity(agent_name)
    if identity_error:
        return identity_error
    proj = await validate_and_negotiate_project(project, allow_cross_project=allow_cross_project)
    clean_path = file_path.strip().lstrip("/")

    released = await db.release_file_lease(
        project_id=proj,
        agent_name=trusted_identity,
        file_path=clean_path,
    )
    return {
        "success": True,
        "ok": True,
        "project": proj,
        "file_path": clean_path,
        "released": released,
    }


@tool_shell
async def lease_query(
    project: str,
    allow_cross_project: bool = False,
) -> dict:
    """【已冻结 · DEPRECATED】查询项目内生效租约（保留兼容）。"""
    proj = await validate_and_negotiate_project(project, allow_cross_project=allow_cross_project)
    leases = await db.query_file_leases(project_id=proj)
    return {
        "success": True,
        "ok": True,
        "project": proj,
        "total": len(leases),
        "leases": [l.model_dump(mode="json") for l in leases],
    }


# =============================================================================
# 八、 研发调研知识库工具集 (0.4.0)
# =============================================================================







# =============================================================================
# 通用事实引擎与数据集管理 (0.5.0)
# =============================================================================

@tool_shell
async def dataset_upsert(
    code: str,
    name: str,
    category: str = "general",
    field_schema: list[dict[str, Any]] | None = None,
    alias_map: dict[str, str] | None = None,
    json_schema: dict[str, Any] | None = None,
    description: str | None = None,
) -> dict:
    """注册或更新数据集元数据规范与字段定义 (Schema & Metadata).

    - code: 必填。数据集唯一标识码 (2~64 位小写字母、数字、点或下划线，如 'safe_forex', 'oss_benchmark')。
    - name: 必填。数据集全称或中文名称 (如 '人行涉外收汇申报')。
    - category: 可选。业务领域分类: finance, oss_metrics, trade, tax, research, general。
    - field_schema: 可选。字段元数据定义列表 [{"key": "...", "label": "...", "type": "..."}]。
    - alias_map: 可选。历史版本与同义词映射表 {"结汇金额": "amount", "申报号": "doc_no"}。
    - json_schema: 可选。声明式 JSON Schema 校验契约。
    - description: 可选。数据集口径与填报业务说明。
    """
    cat = normalize_dataset_category(category)
    ds = Dataset(
        code=code,
        name=name,
        category=cat,
        field_schema=field_schema or [],
        alias_map=alias_map or {},
        json_schema=json_schema,
        description=description,
    )
    result = await db.upsert_dataset(ds)
    for k in ("created_at", "updated_at"):
        if isinstance(result.get(k), (datetime, date)):
            result[k] = result[k].isoformat()
    return {
        "success": True,
        "action": "upserted",
        "dataset": result,
    }


@tool_shell
async def dataset_query(
    code: str | None = None,
    category: str | None = None,
    limit: int = 50,
) -> dict:
    """查询数据集定义元数据字典列表或详情。

    - code: 可选。指定唯一编码精准检索单条数据集规范。
    - category: 可选。按业务领域分类过滤: finance, oss_metrics, trade, tax, research, general。
    - limit: 返回条数上限 (1..200, 缺省 50)。
    """
    if code:
        res = await db.get_dataset(code)
        if res:
            for k in ("created_at", "updated_at"):
                if isinstance(res.get(k), (datetime, date)):
                    res[k] = res[k].isoformat()
        return {
            "success": True,
            "total": 1 if res else 0,
            "items": [res] if res else [],
        }
    cat = normalize_dataset_category(category) if category else None
    items = await db.list_datasets(category=cat, limit=clamp_limit(limit))
    for it in items:
        for k in ("created_at", "updated_at"):
            if isinstance(it.get(k), (datetime, date)):
                it[k] = it[k].isoformat()
    return {
        "success": True,
        "total": len(items),
        "items": items,
    }


@mcp.tool()
@tool_shell
async def record_upsert(
    project: str,
    dataset_code: str,
    doc_no: str | None = None,
    event_date: str | None = None,
    amount: float | str | int | None = None,
    currency: str | None = None,
    entity_name: str | None = None,
    status: str | None = None,
    payload: dict[str, Any] | None = None,
    parent_id: StrictInt | None = None,
    batch_id: str | None = None,
    id: StrictInt | None = None,
    with_embedding: bool = False,
    patch: bool = False,
    allow_cross_project: bool = False,
) -> dict:
    """写入或更新通用业务/事实单据记录 (Strong Spine + Flexible Ribs)。

    参数说明:
    - project: 必填。归属项目代号 (必须显式传参)。
    - dataset_code: 必填。关联数据集编码 (如 'sys_task', 'sys_devlog', 'session_checkpoint', 'sys_finding', 'sys_waiting', 'sys_research')。
    - doc_no: 可选。单据号/唯一标识 (发票号、关单号、DEVLOG-xxx、TASK-xxx)。新增记录必填；指定 id 更新时可省略以保持原单号。
    - event_date: 可选。业务发生日期 (YYYY-MM-DD，缺省自动填充今日)。
    - amount: 可选。核心数值/金额 (高精度 NUMERIC, 缺省 0)。
    - currency: 可选。币种或量纲单位 (USD, CNY, QPS, MS 等，缺省 CNY)。
    - entity_name: 可选。往来单位/境外付款人/组件仓库名。
    - status: 可选。状态 (任务: 'planned'/'running'/'blocked'/'closed'/'wontfix'; 事实单据: 'recorded'/'verified'/'cancelled' 等)。
    - payload: 可选。业务特有动态属性载荷 (JSONB 软肋骨)。高频数据集规范模板参见下方契约。
    - parent_id: 可选。父单据记录 ID (支持主子表分录)。
    - batch_id: 可选。导入批次标识 (sys_batch 必须预先存在)。
    - id: 可选。指定物理记录 ID 更新 (与 parent_id 一并受 StrictInt 保护，杜绝 bool 隐式转换)。
    - with_embedding: 可选。是否同步生成 768 维语义向量 (缺省 False，devlog/research 建议 True)。
    - patch: 可选。局部补丁模式 (缺省 False)。为 True 时仅合并更新传入的 payload 字段并保留其余未传键值，防止静默丢字段。

    高频系统数据集 Payload 规范结构模板 (开箱即用，免二次探测):
    1. sys_task (系统任务台账):
       payload: {
         "task_id": "TASK-20261115-01",  # [必填] 任务唯一代号
         "title": "任务核心标题",            # [必填] 简明标题
         "task_type": "架构重构",          # [可选] 缺陷修复/运维持久化/调研演练等
         "priority": "P1",                # [可选] P0/P1/P2/P3 或 high/medium/low
         "assignee": "agent_name",        # [可选] 认领人
         "reviewer": "yupeng",            # [可选] 验收人
         "notes": "执行细节与备忘",        # [可选]
         "proof_link": "验收证据/相关指针", # [可选] closed 状态时推荐提供
         "commit_hash": "commit_id",      # [可选] 关联提交哈希
         "tags": ["tag1", "tag2"]         # [可选] 标签列表
       }
       推荐脊柱参数: status='planned'|'running'|'closed', doc_no='TASK-...'

    2. sys_devlog (排查手记 / 研发复盘四要素):
       payload: {
         "title": "手记标题",              # [必填]
         "problem": "具体故障现象与报错",    # [必填]
         "root_cause": "底层机理与代码行分析",# [必填]
         "solution": "修复逻辑与架构变更",   # [必填]
         "evidence": "实测比对与复核验证",   # [必填]
         "author": "agent_name",          # [可选]
         "task_id": "TASK-..."            # [可选] 关联任务
       }
       推荐脊柱参数: status='verified'|'recorded', with_embedding=True, doc_no='proj-YYYYMMDD-...'

    3. session_checkpoint (会话交接检查点):
       payload: {
         "subject": "本轮交接主题/定谳摘要",  # [必填]
         "host": "涉及主机及网络拓扑清单",   # [必填]
         "health": {                      # [必填] 各子系统/网络状态
           "ssh": "免密就绪/通道正常",
           "repo": "已提交/本地 clean",
           "inbound": "连通正常 0% 丢包"
         },
         "open_items": ["待办1", "待办2"], # [必填] 遗留未决项与待办清单
         "commit_head": "git_commit_hash",# [必填] 当前代码 HEAD
         "doc_pointer": "关联文档或记录指针" # [必填] DEVLOG.md 或 sys_devlog 单号
       }
       推荐脊柱参数: status='recorded', doc_no='proj-YYYYMMDD-checkpoint-...'

    4. sys_finding (系统发现 / 架构缺陷 / 安全隐患):
       payload: {
         "summary": "核心发现与隐患概述",    # [必填]
         "finding_id": "FINDING-01",      # [可选]
         "title": "标题",                 # [可选]
         "severity": "critical|high|medium|low", # [可选] 严重程度
         "source": "排查动作/体检发现",     # [可选]
         "reporter": "agent_name",        # [可选]
         "resolution": "建议处置措施"       # [可选]
       }

    5. sys_waiting (阻塞事项 / 外部依赖 / 用户裁决):
       payload: {
         "description": "阻塞机理与定案依据", # [必填]
         "waiting_id": "W-20261115-01",   # [可选]
         "category": "用户裁决|外部依赖|网络隔离", # [可选]
         "owner": "agent_name"            # [可选]
       }

    6. sys_research (技术调研与架构选型决策):
       payload: {
         "title": "调研课题标题",          # [必填]
         "objective": "调研背景与核心目标", # [必填]
         "tradeoffs": "对抗代价与权衡分析", # [必填] 遵守选型铁律: 必须列出对抗成本清单
         "decision": "最终决策与落地方案"   # [必填]
       }
       推荐脊柱参数: status='recorded', with_embedding=True
    """
    proj = await validate_and_negotiate_project(project, is_write=True, allow_cross_project=allow_cross_project)

    if id is None and (doc_no is None or not str(doc_no).strip()):
        return tool_error("INVALID_ARGUMENT", "新增事实单据必须提供 doc_no 单据号！", tool="record_upsert")

    clean_doc_no = doc_no.strip() if doc_no and str(doc_no).strip() else None

    b_id = str(batch_id).strip() if batch_id and str(batch_id).strip() else None
    if b_id:
        async with db._pool.acquire() as conn:
            hit = await conn.fetchval(
                "SELECT 1 FROM shared.records WHERE project_id = $1 AND dataset_code = 'sys_batch' AND doc_no = $2;",
                proj, b_id
            )
        if not hit:
            return tool_error("INVALID_ARGUMENT", f"批次 [{b_id}] 在项目 [{proj}] 的批次表中不存在！必须先通过 batch_upsert 建立批次主档后方可关联单据。", tool="record_upsert")

    kwargs: dict[str, Any] = {
        "id": id,
        "project_id": proj,
        "dataset_code": dataset_code.strip().lower(),
        "payload": payload or {},
        "patch": patch,
    }
    if clean_doc_no is not None:
        kwargs["doc_no"] = clean_doc_no
    if entity_name is not None and entity_name.strip():
        kwargs["entity_name"] = entity_name.strip()
    if b_id is not None:
        kwargs["batch_id"] = b_id
    if parent_id is not None:
        kwargs["parent_id"] = parent_id

    if patch:
        # patch 模式下仅显式传入的字段加入 kwargs，保持未传字段不在 model_fields_set 中以保全脊柱 (F-1)
        if status is not None:
            kwargs["status"] = normalize_record_status(status)
        if amount is not None:
            kwargs["amount"] = amount
        if currency is not None and currency.strip():
            kwargs["currency"] = currency.strip().upper()
        if event_date is not None and str(event_date).strip():
            kwargs["event_date"] = str(event_date).strip()
    else:
        kwargs["status"] = normalize_record_status(status or "recorded")
        kwargs["amount"] = amount if amount is not None else Decimal("0.0000")
        kwargs["currency"] = currency.strip().upper() if currency and str(currency).strip() else "CNY"
        kwargs["event_date"] = str(event_date).strip() if event_date and str(event_date).strip() else date.today().isoformat()

    record = DataRecord(**kwargs)
    # 当非 patch 模式时，前置严格执行动态 JSON Schema 契约校验 (强化软肋骨防御)
    # patch 模式下由 db.upsert_record 在与既有 payload 合并后再执行完整校验
    if not patch:
        await fact_engine.validate_payload_schema(record.dataset_code, record.payload)

    if with_embedding or os.getenv("LOGBOOK_AUTO_EMBED_RECORDS", "0") == "1":
        txt = extract_record_embed_text(record)
        if txt:
            emb = await get_embedding(txt)
            # 只有真实语义向量才允许入库，伪向量/失败一律留空由全文检索兜底
            if is_semantic_embedding(emb):
                record.embedding = emb.embedding

    res = await db.upsert_record(record, patch=patch)
    for k in ("event_date", "created_at", "updated_at"):
        if isinstance(res.get(k), (datetime, date)):
            res[k] = res[k].isoformat()
    if "amount" in res:
        res["amount"] = float(res["amount"])
    return {
        "success": True,
        "project": proj,
        "action": "upserted",
        "record": res,
    }


@mcp.tool()
@tool_shell
async def record_query(
    project: str,
    dataset_code: str | None = None,
    doc_no: str | None = None,
    entity_name: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    amount_min: float | None = None,
    amount_max: float | None = None,
    status: str | list[str] | None = None,
    batch_id: str | None = None,
    parent_id: StrictInt | None = None,
    payload_filter: dict[str, Any] | None = None,
    query_text: str | None = None,
    limit: int = 50,
    offset: int = 0,
    fields: list[str] | None = None,
    id: StrictInt | list[StrictInt] | None = None,
    order_by: str | None = None,
) -> dict:
    """多维检索事实数据单据 (支持日期/金额区间、全文检索、JSONB 属性包含、物理主键精准过滤)。

    - project: 必填。项目代号。
    - dataset_code: 可选。数据集编码过滤。
    - doc_no: 可选。单号精准检索。
    - id: 可选。按单据物理主键 ID 过滤 (支持单整型如 9773，或整型数组如 [9773, 9774])。
    - entity_name: 可选。往来单位模糊匹配。
    - date_from / date_to: 可选。业务发生日期范围 (YYYY-MM-DD)。
    - amount_min / amount_max: 可选。核心数值/金额区间。
    - status: 可选。状态过滤 (支持单值或数组，如 'recorded', ['planned', 'running'])。
    - batch_id: 可选。批次号过滤。
    - parent_id: 可选。主子表分录父级 ID 过滤。
    - payload_filter: 可选。JSONB 动态属性匹配 (如 {"customs_code": "0101"})。
    - query_text: 可选。全文检索关键词 (跨 doc_no, entity_name 及 payload 全文检索)。
    - limit: 返回条数 (1..200, 缺省 50)。
    - offset: 分页偏移量 (缺省 0)。
    - fields: 可选列投影，缺省返回全列。
    - order_by: 可选。结果排序方向 (缺省 'id_desc'，即天然最新在前)。
      * 可选值: 'id_desc' | 'desc' (最新在前，默认); 'id_asc' | 'asc' (最旧在前/正向追溯)。
      * 排序机制说明: 默认天然最新在前 (ORDER BY event_date DESC, id DESC)。若仅需获取最新 N 条单据/手记，直接指定 limit=N 即可，无需传 order_by。
    """
    proj = await validate_and_negotiate_project(project, is_write=False)

    if offset < 0:
        return tool_error("INVALID_ARGUMENT", "offset 必须 >= 0", tool="record_query")
    if query_text is not None and str(query_text).strip() == "":
        return tool_error("INVALID_ARGUMENT", "query_text 不能为空！", tool="record_query")

    clean_id: int | list[int] | None = None
    if id is not None:
        if isinstance(id, (list, tuple, set)):
            if not id:
                return tool_error("INVALID_ARGUMENT", "id 列表不能为空！", tool="record_query")
            val_list = []
            for item in id:
                try:
                    val_list.append(_validate_positive_int_id(item))
                except ValueError as exc:
                    return tool_error("INVALID_ARGUMENT", str(exc), tool="record_query")
            clean_id = val_list
        else:
            try:
                clean_id = _validate_positive_int_id(id)
            except ValueError as exc:
                return tool_error("INVALID_ARGUMENT", str(exc), tool="record_query")

    st = None
    if status is not None:
        st_list = fact_engine.normalize_status_list(status)
        if not st_list:
            return tool_error("INVALID_ARGUMENT", "status 不能为空！", tool="record_query")
        validated = []
        for s in st_list:
            try:
                validated.append(normalize_record_status(s))
            except ValueError as exc:
                return tool_error("INVALID_ARGUMENT", str(exc), tool="record_query")
        st = validated if len(validated) > 1 else validated[0]

    clean_order: str | None = None
    if order_by is not None:
        raw_order = str(order_by).strip().lower()
        if raw_order in ("desc", "id_desc", "event_date_desc", "date_desc", "recent_first"):
            clean_order = "id_desc"
        elif raw_order in ("asc", "id_asc", "event_date_asc", "date_asc", "oldest_first"):
            clean_order = "id_asc"
        else:
            return tool_error(
                "INVALID_ARGUMENT",
                f"未知 order_by: {order_by!r}。合法值为: 'id_desc', 'id_asc', 'event_date_desc', 'event_date_asc', 'desc', 'asc' (缺省即为 id_desc 最新在前)",
                tool="record_query",
            )

    rows = await db.query_records(
        project_id=proj,
        dataset_code=dataset_code,
        doc_no=doc_no,
        entity_name=entity_name,
        date_from=date_from,
        date_to=date_to,
        amount_min=amount_min,
        amount_max=amount_max,
        status=st,
        batch_id=batch_id,
        parent_id=parent_id,
        payload_filter=payload_filter,
        query_text=query_text,
        limit=clamp_limit(limit),
        offset=offset,
        id=clean_id,
        order_by=clean_order,
    )
    items_list = []
    for r in rows:
        d = r.model_dump() if hasattr(r, "model_dump") else dict(r)
        for k in ("event_date", "created_at", "updated_at"):
            if isinstance(d.get(k), (datetime, date)):
                d[k] = d[k].isoformat()
        if "amount" in d and d["amount"] is not None:
            d["amount"] = float(d["amount"])
        items_list.append(d)

    applied_filters: dict[str, Any] = {}
    if clean_id is not None:
        applied_filters["id"] = clean_id
    if dataset_code:
        applied_filters["dataset_code"] = dataset_code.strip().lower()
    if doc_no:
        applied_filters["doc_no"] = doc_no.strip()
    if entity_name:
        applied_filters["entity_name"] = entity_name.strip()
    if date_from:
        applied_filters["date_from"] = str(date_from).strip()
    if date_to:
        applied_filters["date_to"] = str(date_to).strip()
    if amount_min is not None:
        applied_filters["amount_min"] = float(amount_min)
    if amount_max is not None:
        applied_filters["amount_max"] = float(amount_max)
    if st:
        applied_filters["status"] = st
    if batch_id:
        applied_filters["batch_id"] = str(batch_id).strip()
    if parent_id is not None:
        applied_filters["parent_id"] = int(parent_id)
    if payload_filter:
        applied_filters["payload_filter"] = payload_filter
    if query_text:
        applied_filters["query_text"] = str(query_text).strip()
    if fields is not None:
        applied_filters["fields"] = fields
    if clean_order is not None:
        applied_filters["order_by"] = clean_order

    items = project_fields(items_list, fields, valid_keys=VALID_RECORD_FIELDS)
    return {
        "success": True,
        "project": proj,
        "applied_filters": applied_filters,
        "total": len(items),
        "items": items,
    }


@mcp.tool()
@tool_shell
async def record_stats(
    project: str,
    dataset_code: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    group_by: str = "month",
    status: str | list[str] | None = None,
) -> dict:
    """统计与汇总事实单据核心指标 (纯数据库引擎级 SUM/COUNT/AVG 极速聚合)。

    - project: 必填。项目代号。
    - dataset_code: 可选。数据集编码过滤。
    - date_from / date_to: 可选。业务发生日期范围 (YYYY-MM-DD)。
    - group_by: 可选。聚合维度: 'month' (缺省), 'day', 'year', 'currency', 'status', 'entity', 'dataset', 'none'。
    - status: 可选。单据状态过滤 (支持单值或数组，如 'recorded', ['planned', 'running'])。
    """
    proj = await validate_and_negotiate_project(project, is_write=False)

    valid_groups = ("day", "month", "year", "currency", "status", "entity", "dataset", "none")
    grp = (group_by or "none").strip().lower()
    if grp not in valid_groups:
        return tool_error("INVALID_ARGUMENT", f"无效 group_by: '{group_by}'。合法选项为: {', '.join(valid_groups)}", tool="record_stats")

    st = None
    if status is not None:
        st_list = fact_engine.normalize_status_list(status)
        if not st_list:
            return tool_error("INVALID_ARGUMENT", "status 不能为空！", tool="record_stats")
        validated = []
        for s in st_list:
            try:
                validated.append(normalize_record_status(s))
            except ValueError as exc:
                return tool_error("INVALID_ARGUMENT", str(exc), tool="record_stats")
        st = validated if len(validated) > 1 else validated[0]

    stats = await db.aggregate_record_stats(
        project_id=proj,
        dataset_code=dataset_code,
        date_from=date_from,
        date_to=date_to,
        group_by=group_by,
        status=st,
    )
    return {
        "success": True,
        "project": proj,
        "stats": stats,
    }


@mcp.tool()
@tool_shell
async def record_search(
    project: str,
    query: str,
    dataset_code: str | None = None,
    status: str | list[str] | None = None,
    limit: int = 10,
    offset: int = 0,
    fields: list[str] | None = None,
    min_score: float = 0.40,
    search_mode: str | None = None,
    rerank: bool = False,
    aggregate_parent: bool = False,
) -> dict:
    """语义向量与全文混合检索事实数据单据 (支持 768 维自然语言意图理解与知识库精准召回)。

    适用于财税法规库 (taxbase)、业务单据、技术评测流水的自然语言意图检索。
    优先调用 768 维 HNSW 余弦相似度召回；若未生成向量或外部 API 超时，自动平滑降级至 GIN 倒排全文检索。

    相关度判读契约:
    - 返回的每个单据对象均包含 'score' 浮点数字段 (余弦相似度，范围 0.0 ~ 1.0)。
    - score >= 0.45: 强语义命中 (法规主题、核心业务匹配，置信度高)。
    - score < 0.40: 弱相关或无直接关联的几何近邻兜底 (建议结合业务场景舍弃)。
    - 缺省启用 min_score=0.40 过滤噪音；若需保留旧版全量 Top-K 兜底行为，请显式传 min_score=0.0。

    参数说明:
    - project: 必填。项目代号 (如 'taxbase', 'brix')。
    - query: 必填。自然语言提问、法规主题或搜索关键词。
    - dataset_code: 可选。限定数据集编码过滤 (如 'tax_regulation')。
      缺省时按项目默认检索面: taxbase -> tax_regulation_article (条款级完整索引), 并自动按父单聚合。
    - status: 可选。状态过滤 (支持单值或数组，如 'recorded', ['planned', 'running'])。
    - limit: 返回条数上限 (1..100, 缺省 10)。
    - offset: 分页偏移量 (缺省 0)。
    - fields: 可选列投影，缺省返回全列。
    - min_score: 可选相似度截断阈值 (0.0..1.0，缺省 0.40)。低于该得分的弱相关记录将被过滤；传 0.0 保留全量。
      语义为"余弦相似度", 只约束纯向量命中; 命中全文通道的记录 (含文号精确匹配) 不受该阈值限制,
      因为 ts_rank 归一化分与余弦不同量纲 (实测文号命中仅 ~0.17, 套用 0.40 会直接筛空)。
    - search_mode: 可选检索模式。缺省 legacy (向量优先, 零命中才降级全文);
      'hybrid' 为向量+全文双通道 RRF 融合 (文号/术语精确查询更稳); 'semantic' / 'fulltext' 强制单通道。
    - rerank: 可选精排开关。开启后对候选池调用 rerank 模型, 以 0.4*原分 + 0.6*精排分 重排;
      未配置密钥或精排失败时自动保留原顺序, 并在 rerank 字段回显 false。
    - aggregate_parent: 可选父单聚合。条款数据集 (tax_regulation_article) 按 payload.parent_doc_no
      合并同一部法规的多个片段, 保留最高分片段并回显 matched_chunks; 内部会先放大候选池再截断。
      注意: 该模式下 offset 作用于聚合前的片段池, 翻页请在聚合结果上自行切片。
    """
    proj = await validate_and_negotiate_project(project, is_write=False)
    dataset_code, aggregate_parent = resolve_search_target(proj, dataset_code, aggregate_parent)

    allowed_modes = {None, "legacy", "hybrid", "hybrid_rrf", "auto", "semantic", "vector", "fulltext", "keyword"}
    s_mode = search_mode.strip().lower() if isinstance(search_mode, str) else search_mode
    if s_mode not in allowed_modes:
        return tool_error(
            "INVALID_ARGUMENT",
            f"search_mode 仅支持 legacy/hybrid/semantic/fulltext, 收到: {search_mode!r}",
            tool="record_search",
        )

    if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
        return tool_error("INVALID_ARGUMENT", f"min_score 必须为 0.0 至 1.0 之间的数值，收到: {min_score!r}", tool="record_search")
    if min_score < 0.0 or min_score > 1.0:
        return tool_error("INVALID_ARGUMENT", f"min_score 必须在 0.0 至 1.0 之间，收到: {min_score}", tool="record_search")

    if query is None or not str(query).strip():
        return tool_error("INVALID_ARGUMENT", "query 不能为空！", tool="record_search")

    limit = clamp_limit(limit, maximum=100)
    s_query = sanitize_text(query).clean_text
    if not s_query or not s_query.strip():
        return tool_error("INVALID_ARGUMENT", "query 不能为空！", tool="record_search")
    embed_res = await get_embedding(s_query)
    query_vector = embed_res.embedding if is_semantic_embedding(embed_res) else None

    st = None
    if status is not None:
        st_list = fact_engine.normalize_status_list(status)
        if not st_list:
            return tool_error("INVALID_ARGUMENT", "status 不能为空！", tool="record_search")
        validated = []
        for s in st_list:
            try:
                validated.append(normalize_record_status(s))
            except ValueError as exc:
                return tool_error("INVALID_ARGUMENT", str(exc), tool="record_search")
        st = validated if len(validated) > 1 else validated[0]
    # 父单聚合需要先放大候选池, 聚合后再截断 (否则同父多片会挤占名额)
    fetch_limit = min(200, max(limit * 3, 30)) if aggregate_parent else limit
    rows, search_mode = await db.search_records(
        project_id=proj,
        query_vector=query_vector,
        query_text=s_query,
        dataset_code=dataset_code,
        status=st,
        limit=fetch_limit,
        offset=offset,
        min_score=min_score,
        return_mode=True,
        search_mode=s_mode,
    )
    items_list = []
    for r in rows:
        d = r.model_dump() if hasattr(r, "model_dump") else dict(r)
        for k in ("event_date", "created_at", "updated_at"):
            if isinstance(d.get(k), (datetime, date)):
                d[k] = d[k].isoformat()
        if "amount" in d and d["amount"] is not None:
            d["amount"] = float(d["amount"])
        items_list.append(d)

    aggregated = False
    if aggregate_parent and items_list:
        items_list = aggregate_parent_hits(items_list, limit)
        aggregated = True

    rerank_applied = False
    if rerank and items_list:
        documents = []
        for d in items_list:
            payload = d.get("payload") or {}
            if isinstance(payload, str):
                try:
                    payload = json.loads(payload)
                except json.JSONDecodeError:
                    payload = {}
            text = (
                payload.get("text")
                or payload.get("body")
                or payload.get("title")
                or d.get("doc_no")
                or ""
            )
            documents.append(str(text))
        ranked = await rerank_texts(s_query, documents, top_n=len(documents))
        if ranked:
            rerank_applied = True
            blended = []
            for idx, relevance in ranked:
                item = items_list[idx]
                base = float(item.get("score") or 0.0)
                item["vector_score"] = round(base, 4)
                item["rerank_score"] = round(relevance, 4)
                item["score"] = round(0.4 * base + 0.6 * relevance, 4)
                blended.append(item)
            blended.sort(key=lambda x: x.get("score") or 0.0, reverse=True)
            items_list = blended

    items = project_fields(items_list, fields, valid_keys=VALID_RECORD_FIELDS)
    return {
        "success": True,
        "project": proj,
        "dataset_code": dataset_code,
        "query": s_query,
        "search_mode": search_mode,
        "embedding_source": embed_res.source,
        "embedding_reason": embed_res.reason,
        "min_score": min_score,
        "rerank": rerank_applied,
        "aggregated": aggregated,
        "total": len(items),
        "items": items,
    }


@mcp.tool()
@tool_shell
async def records_bulk_upsert(
    project: str,
    records: list[dict],
    dataset_code: str | None = None,
    batch_id: str | None = None,
    with_embedding: bool = False,
    allow_cross_project: bool = False,
) -> dict:
    """原子批量写入或更新事实单据记录 (单事务批量落盘，彻底消除单条 5000 次网络 RTT 往返开销)。

    - project: 必填。归属项目代号 (如 'taxbase')。
    - records: 必填。单据列表，每项为字典 (必须含 doc_no, event_date; 可选 amount, entity_name, payload 等)。
    - dataset_code: 可选。全局缺省数据集编码 (若记录项未显式指定 dataset_code 时采用此值)。
    - batch_id: 可选。导入批次号 (缺省自动生成 'batch_YYYYMMDD_...')。
    - with_embedding: 可选。是否同步生成 768 维语义向量 (缺省 False；5000 条大数据量建议先快速入库再离线向量化)。

    最佳实践注记: 若传入自定义 batch_id 并计划与 tasks 表关联，请确保预先通过 batch_upsert 建立批次主键，避免 tasks.batch_id 产生外键约束阻断或形成孤儿批次。
    """
    try:
        proj = await validate_and_negotiate_project(project, is_write=True, allow_cross_project=allow_cross_project)
    except ProjectNegotiationError as e:
        return e.to_dict()

    if not records:
        return tool_error("INVALID_ARGUMENT", "records 列表不能为空！", tool="records_bulk_upsert")

    import time
    t0 = time.time()

    bid = str(batch_id).strip() if batch_id and str(batch_id).strip() else None
    needed_batches = {bid} if bid else set()
    for r in records:
        rb = str(r.get("batch_id") or "").strip()
        if rb:
            needed_batches.add(rb)

    if needed_batches:
        async with db._pool.acquire() as conn:
            found_batches = await conn.fetch(
                """
                SELECT doc_no FROM shared.records
                WHERE project_id = $1 AND dataset_code = 'sys_batch' AND doc_no = ANY($2);
                """,
                proj, list(needed_batches)
            )
            existing_batches = {row["doc_no"] for row in found_batches}
            missing = needed_batches - existing_batches
            if missing:
                missing_str = ", ".join(sorted(missing))
                return tool_error(
                    "INVALID_ARGUMENT",
                    f"批次 [{missing_str}] 在项目 [{proj}] 的批次表中不存在！必须先通过 batch_upsert 建立批次主档后方可关联单据。",
                    tool="records_bulk_upsert",
                )

    data_records: list[DataRecord] = []

    for idx, r in enumerate(records, start=1):
        d_code = (r.get("dataset_code") or dataset_code or "").strip().lower()
        if not d_code:
            return tool_error("INVALID_ARGUMENT", f"第 {idx} 条记录缺失 dataset_code 且未提供全局 dataset_code！", tool="records_bulk_upsert")
        doc = str(r.get("doc_no") or "").strip()
        if not doc:
            return tool_error("INVALID_ARGUMENT", f"第 {idx} 条记录缺失必填字段 doc_no，批量入库已原子终止！", tool="records_bulk_upsert")
        ev_date = str(r.get("event_date") or date.today().isoformat())
        st_raw = r.get("status")
        try:
            st = normalize_record_status(st_raw, default="recorded" if st_raw is None else None)
        except ValueError as exc:
            return tool_error("INVALID_ARGUMENT", f"第 {idx} 条记录状态校验失败: {exc}", tool="records_bulk_upsert")

        r_bid = str(r.get("batch_id")).strip() if r.get("batch_id") and str(r.get("batch_id")).strip() else bid
        r_payload = r.get("payload") or {}

        # OPT-01: 批量写入补齐动态 JSON Schema 契约校验
        try:
            await fact_engine.validate_payload_schema(d_code, r_payload)
        except ValueError as exc:
            return tool_error(
                "INVALID_ARGUMENT",
                f"第 {idx} 条记录契约校验失败: {exc}",
                tool="records_bulk_upsert",
            )

        rec = DataRecord(
            project_id=proj,
            dataset_code=d_code,
            parent_id=r.get("parent_id"),
            batch_id=r_bid,
            doc_no=doc,
            entity_name=str(r["entity_name"]).strip() if r.get("entity_name") else None,
            amount=r.get("amount", 0),
            currency=str(r.get("currency", "CNY")).strip().upper(),
            event_date=ev_date,
            status=st,
            payload=r_payload,
        )
        if with_embedding:
            txt = extract_record_embed_text(rec)
            if txt:
                emb = await get_embedding(txt)
                if is_semantic_embedding(emb):
                    rec.embedding = emb.embedding

        data_records.append(rec)

    res = await db.bulk_upsert_records(data_records)
    elapsed_ms = round((time.time() - t0) * 1000, 2)

    return {
        "success": True,
        "project": proj,
        "batch_id": bid,
        "total_submitted": len(records),
        "total_inserted": res.get("inserted", 0),
        "total_updated": res.get("updated", 0),
        "elapsed_ms": elapsed_ms,
        "message": f"成功批量落库 {len(records)} 条单据 (新增: {res.get('inserted', 0)}, 更新: {res.get('updated', 0)}, 耗时: {elapsed_ms}ms)！",
    }


# =============================================================================
# 四、 0.7.0 统一聚合核心工具 (Unified Action Primitives)
# =============================================================================

@mcp.tool()
@tool_shell
async def project_manage(
    action: Literal["init", "update", "list", "query"],
    project: str | None = None,
    title: str | None = None,
    repo: str | None = None,
    description: str | None = None,
    schema_name: str | None = None,
    groups: list[str] | None = None,
) -> dict:
    """统一项目空间元数据管理 (初始化/开立项目、更新项目信息、查询项目清单或详情)。

    字段说明:
    - action: 必填。'init'=新建/开立项目台账空间; 'update'=修改现有项目标题/描述; 'list'=查询所有已注册项目; 'query'=查询单个项目详情。
    - project: 项目代号或权威 Git 仓库标识 (如 'bpfio/logbook', 'taxbase'；action 为 init/update/query 时必填)。
    - title: 可选。项目全称或中文名称。
    - repo: 可选。action='init' 时的权威 Git 仓库标识 (若未提供则默认等于 project)。
    - description: 可选。项目背景与核心职责简述。
    - schema_name: 可选。指定物理 Schema 名称 (缺省自动派生)。
    - groups: 可选。挂载的权限群组列表。
    """
    if action == "list":
        projs = await db.list_projects()
        return {
            "success": True,
            "total": len(projs),
            "projects": [p.model_dump(mode="json") if hasattr(p, "model_dump") else p.dict() for p in projs],
        }
    elif action == "query":
        if not project or not project.strip():
            return tool_error("INVALID_ARGUMENT", "action='query' 时 project 为必填项！", tool="project_manage")
        try:
            proj_name = await validate_and_negotiate_project(project.strip(), is_write=False)
        except ProjectNegotiationError as e:
            return e.to_dict()
        p = await db.get_project(proj_name)
        if not p:
            return tool_error("NOT_FOUND", f"未找到项目 [{project}]", tool="project_manage")
        return {
            "success": True,
            "project": p.model_dump(mode="json") if hasattr(p, "model_dump") else p.dict(),
        }
    elif action == "init":
        if not project or not project.strip():
            return tool_error("INVALID_ARGUMENT", "action='init' 时 project 为必填项！", tool="project_manage")
        return await project_init(
            repo=repo or project.strip(),
            title=title or project.strip(),
            description=description,
            schema_name=schema_name,
            groups=groups,
        )
    elif action == "update":
        if not project or not project.strip():
            return tool_error("INVALID_ARGUMENT", "action='update' 时 project 为必填项！", tool="project_manage")
        return await project_update(
            project=project.strip(),
            title=title,
            description=description,
        )
    else:
        return tool_error("INVALID_ARGUMENT", f"未知 action: '{action}', 仅支持 'init', 'update', 'list', 'query'", tool="project_manage")


@mcp.tool()
@tool_shell
async def group_manage(
    action: Literal["upsert", "grant", "revoke", "add_member", "remove_member", "query_groups", "query_principals"],
    group_name: str | None = None,
    project: str | None = None,
    agent_name: str | None = None,
    description: str | None = None,
) -> dict:
    """统一多租户权限群组、成员与 RBAC 赋权管理。

    字段说明:
    - action: 必填。
      * 'upsert': 创建/修改群组
      * 'grant': 将项目台账空间授权给群组
      * 'revoke': 撤销群组对项目空间的访问权
      * 'add_member': 向群组添加成员 Agent
      * 'remove_member': 从群组移除成员 Agent
      * 'query_groups': 查询群组清单
      * 'query_principals': 查询账户身份画像
    - group_name: 群组标识名称 (如 'finance-sec', 'tax-audit')。
    - project: 关联项目代号。
    - agent_name: 关联 Agent 账户名称 (如 'agy', 'zcode')。
    - description: 群组职能简述。
    """
    if action == "upsert":
        if not group_name:
            return tool_error("INVALID_ARGUMENT", "action='upsert' 时 group_name 为必填项！", tool="group_manage")
        return await group_record(group_name=group_name, description=description)
    elif action == "grant":
        if not group_name or not project:
            return tool_error("INVALID_ARGUMENT", "action='grant' 时 group_name 与 project 为必填项！", tool="group_manage")
        return await group_grant(group_name=group_name, project=project)
    elif action == "revoke":
        if not group_name or not project:
            return tool_error("INVALID_ARGUMENT", "action='revoke' 时 group_name 与 project 为必填项！", tool="group_manage")
        return await group_revoke(group_name=group_name, project=project)
    elif action == "add_member":
        if not group_name or not agent_name:
            return tool_error("INVALID_ARGUMENT", "action='add_member' 时 group_name 与 agent_name 为必填项！", tool="group_manage")
        return await group_member_add(group_name=group_name, agent_name=agent_name)
    elif action == "remove_member":
        if not group_name or not agent_name:
            return tool_error("INVALID_ARGUMENT", "action='remove_member' 时 group_name 与 agent_name 为必填项！", tool="group_manage")
        return await group_member_remove(group_name=group_name, agent_name=agent_name)
    elif action == "query_groups":
        return await group_query()
    elif action == "query_principals":
        return await principal_query()
    else:
        return tool_error("INVALID_ARGUMENT", f"未知 action: '{action}'", tool="group_manage")


@mcp.tool()
@tool_shell
async def message_action(
    action: Literal["read", "archive", "unarchive"],
    message_id: int,
    agent_name: str | None = None,
    project: str | None = None,
) -> dict:
    """【已冻结 · DEPRECATED】统一对讲信箱信件状态流转（保留兼容，不再新增能力）。

    字段说明:
    - action: 必填。'read'=标记为已读; 'archive'=移入归档箱; 'unarchive'=移出归档箱。
    - message_id: 必填。目标信件编号 (整数)。
    - agent_name: 可选。当前操作 Agent 身份 (缺省自动探测并与当前 SSH 凭据对齐)。
    - project: 可选。宽容参数 (信件按全局 message_id 流转，传此参数会被安全忽略以兼容多项目调用习惯)。
    """
    if action == "read":
        return await message_read(message_id=message_id, agent_name=agent_name)
    elif action == "archive":
        return await message_archive(message_id=message_id, archived=True)
    elif action == "unarchive":
        return await message_archive(message_id=message_id, archived=False)
    else:
        return tool_error("INVALID_ARGUMENT", f"未知 action: '{action}'", tool="message_action")


@mcp.tool()
@tool_shell
async def lease_manage(
    action: Literal["acquire", "release", "query"],
    project: str,
    file_path: str | None = None,
    agent_name: str | None = None,
    duration_seconds: int = 300,
    allow_cross_project: bool = False,
) -> dict:
    """【已冻结 · DEPRECATED】统一代码文件软锁管理（保留兼容，2026-12 起不再推荐）。

    字段说明:
    - action: 必填。'acquire'=抢占/续期租约; 'release'=主动释放租约; 'query'=查询当前活动租约。
    - project: 必填。归属项目代号。
    - file_path: 代码文件相对路径 (action 为 acquire/release 时必填)。
    - agent_name: 可选。持有人标识 (缺省自动绑定当前 Agent)。
    - duration_seconds: 租约有效时长 (缺省 300 秒 / 5 分钟)。
    """
    if action == "acquire":
        if not file_path:
            return tool_error("INVALID_ARGUMENT", "action='acquire' 时 file_path 为必填项！", tool="lease_manage")
        return await lease_acquire(
            project=project,
            file_path=file_path,
            agent_name=agent_name or "",
            duration_seconds=duration_seconds,
            allow_cross_project=allow_cross_project,
        )
    elif action == "release":
        if not file_path:
            return tool_error("INVALID_ARGUMENT", "action='release' 时 file_path 为必填项！", tool="lease_manage")
        return await lease_release(
            project=project,
            file_path=file_path,
            agent_name=agent_name or "",
            allow_cross_project=allow_cross_project,
        )
    elif action == "query":
        return await lease_query(
            project=project,
            allow_cross_project=allow_cross_project,
        )
    else:
        return tool_error("INVALID_ARGUMENT", f"未知 action: '{action}'", tool="lease_manage")


@mcp.tool()
@tool_shell
async def dataset_manage(
    action: Literal["upsert", "query"],
    code: str | None = None,
    name: str | None = None,
    category: str | None = None,
    json_schema: dict[str, Any] | None = None,
    field_schema: list[dict[str, Any]] | None = None,
    alias_map: dict[str, str] | None = None,
    description: str | None = None,
    limit: int = 50,
    project: str | None = None,
) -> dict:
    """统一数据集元数据规范与声明式 JSON Schema 管理。

    字段说明:
    - action: 必填。'upsert'=注册或修改数据集元数据与 Schema; 'query'=查询数据集列表或详情。
    - code: 数据集唯一编码 (如 'tax_regulation', 'sys_task')。
    - name: 数据集全称或中文名称。
    - category: 业务领域分类 (general, finance, legal, custom 等；缺省查询全量)。
    - json_schema: 声明式 JSON Schema 校验契约 (用于强化软肋骨 payload 物理防御)。
    - field_schema: 字段规范说明列表。
    - alias_map: 历史同义词与版本映射表。
    - description: 数据集填报与口径说明。
    - limit: 查询限制条数 (默认 50)。
    - project: 可选。宽容参数 (数据集元数据属于全站全局目录 shared.datasets，传此参数会被安全忽略以兼容多项目调用习惯)。
    """
    if action == "upsert":
        if not code or not name:
            return tool_error("INVALID_ARGUMENT", "action='upsert' 时 code 与 name 为必填项！", tool="dataset_manage")
        return await dataset_upsert(
            code=code,
            name=name,
            category=category or "general",
            field_schema=field_schema,
            alias_map=alias_map,
            json_schema=json_schema,
            description=description,
        )
    elif action == "query":
        if code:
            ds = await db.get_dataset(code)
            if not ds:
                return tool_error("NOT_FOUND", f"未找到数据集 [{code}]", tool="dataset_manage")
            return {"success": True, "dataset": ds}
        else:
            return await dataset_query(category=category, limit=limit)
    else:
        return tool_error("INVALID_ARGUMENT", f"未知 action: '{action}'", tool="dataset_manage")


# -----------------------------------------------------------------------------
# 0.8.0 核心高内聚工具集 SSOT (原生注册即为 14 个核心工具)
# -----------------------------------------------------------------------------
CORE_TOOL_NAMES = {
    "record_upsert",
    "records_bulk_upsert",
    "record_query",
    "record_search",
    "record_stats",
    "dataset_manage",
    "message_send",
    "message_inbox",
    "message_action",
    "lease_manage",
    "group_manage",
    "project_manage",
    "logbook_brief",
    "export_markdown",
}


# -----------------------------------------------------------------------------
# F-API-03: 开启全局 extra='forbid' 强校验，彻底杜绝笔误与未知入参被静默吞没
# -----------------------------------------------------------------------------
if hasattr(mcp, "_tool_manager"):
    for _t in mcp._tool_manager.list_tools():
        if hasattr(_t, "fn_metadata") and hasattr(_t.fn_metadata, "arg_model"):
            _t.fn_metadata.arg_model.model_config["extra"] = "forbid"
            _t.fn_metadata.arg_model.model_rebuild(force=True)


async def warmup_embedding_probe() -> None:
    """后台预热向量嵌入模型连接 (消除客户端首笔请求的 10s TLS/鉴权冷启动尖峰)。"""
    try:
        await get_embedding("logbook coldstart warmup probe")
    except Exception:
        pass


def run_stdio():
    """以 Stdio 模式运行 MCP Server。"""
    import asyncio as _asyncio
    try:
        _asyncio.run(_session_bootstrap())
    except Exception:
        pass
    mcp.run()


if __name__ == "__main__":
    run_stdio()

