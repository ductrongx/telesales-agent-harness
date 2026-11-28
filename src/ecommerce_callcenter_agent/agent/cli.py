"""Rich chat interface for the orchestrator and explicit response graph."""
import asyncio
import argparse
import math
import sys
from pathlib import Path
from contextlib import AsyncExitStack
from datetime import date
from uuid import uuid4

from dotenv import load_dotenv
from pydantic_core import to_jsonable_python
from rich.console import Console
from rich.json import JSON
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, Channel, Identifiers
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.catalog.provider import active_catalog, catalog_db_path
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient
from ecommerce_callcenter_agent.agent.working import working_projection


DEFAULT_CLI_TIMEOUT = 120.0


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("Thời gian chờ phải là số dương hữu hạn")
    return seconds


async def _run(turn_timeout: float = DEFAULT_CLI_TIMEOUT, memory_db: Path | None = None) -> int:
    console = Console()
    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    async with AsyncExitStack() as resources:
        try:
            client = LLMClient()
            crm = CommerceMCPClient.from_config(DEFAULT_CONFIG_PATH.parent / "mcp.json")
            await resources.enter_async_context(crm)
            rag = CommerceMCPClient.from_config(DEFAULT_CONFIG_PATH.parent / "mcp.json", server="rag")
            await resources.enter_async_context(rag)
            memory = None
            if memory_db is not None:
                from ecommerce_callcenter_agent.agent.memory import MemoryServices
                from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

                store = resources.enter_context(SqliteMemoryStore(catalog_db_path(memory_db, active_catalog())))
                store.migrate()
                memory = MemoryServices(store)
            runtime = AgentRuntime(client, crm_client=crm, rag_client=rag, memory=memory,
                                   turn_timeout=turn_timeout)
        except KeyError as error:
            console.print(Text(f"Thiếu cấu hình hoặc biến môi trường: {error.args[0]}", style="red"))
            return 1
        except Exception:
            console.print("[red]Không khởi tạo được LLM, CRM MCP hoặc memory DB. Kiểm tra cấu hình và .env.[/red]")
            return 1
        return await _chat(console, runtime)


def _prompt_identity(console: Console) -> tuple[Channel, Identifiers] | None:
    choices = {
        "1": ("phone", "hotline"),
        "2": ("fb_id", "chat_fanpage"),
        "3": ("zalo_id", "zalo_oa"),
    }
    while True:
        kind = Prompt.ask("Định danh khách (1: SĐT · 2: Facebook ID · 3: Zalo ID · /quit: thoát)",
                          choices=[*choices, "/quit"], console=console)
        if kind == "/quit":
            return None
        key, channel = choices[kind]
        while True:
            value = Prompt.ask("Giá trị (/back: chọn lại loại · /quit: thoát)",
                               password=sys.stdin.isatty(), console=console).strip()
            if value == "/quit":
                return None
            if value == "/back":
                break
            if not value:
                console.print("[yellow]Cần nhập định danh để mô phỏng khách hàng.[/yellow]")
                continue
            return channel, {key: value}


def _print_json(console: Console, title: str, value) -> None:
    document = JSON.from_data(to_jsonable_python(value), ensure_ascii=False)
    document.text.no_wrap = False
    document.text.overflow = "fold"
    console.print(Panel(document, title=Text(title), border_style="cyan"))


async def _inspect_command(console: Console, runtime: AgentRuntime,
                           session_id: str, message: str) -> None:
    """Read-only commands: never create a request or expose the host's trust/vault."""
    command, _, argument = message.partition(" ")
    argument = argument.strip()
    if command in ("/help", "/?"):
        console.print(Panel(Text(
            "/state             Toàn bộ checkpoint của phiên (kể cả messages)\n"
            "/state <field>     Một field, ví dụ /state identity hoặc /state orchestration\n"
            "/working           Working projection mà model được thấy\n"
            "/memory            Snapshot đã recall và dữ liệu dài hạn đang lưu\n"
            "/tools             Trace tool của lượt gần nhất\n"
            "/help              Danh sách lệnh\n"
            "/back              Trở về menu\n"
            "/quit              Thoát\n\n"
            "Lệnh chỉ đọc, không gọi model/không tạo turn. Dùng dữ liệu fixture."
        ), title="Lệnh kiểm tra agent"))
        return
    if command not in ("/state", "/working", "/memory", "/tools"):
        console.print(Text(f"Không có lệnh {command}. Gõ /help; chưa gửi gì cho model.",
                           style="yellow"))
        return
    if argument and command != "/state":
        console.print(Text(f"Lệnh {command} không nhận tham số. Gõ /help.", style="yellow"))
        return
    state = await runtime.session_state(session_id)
    if not state:
        console.print(Text(f"Phiên {session_id} chưa có checkpoint; hãy chat một lượt trước.",
                           style="yellow"))
        return
    if command == "/state":
        if argument and argument not in state:
            console.print(Text("Không có field này. Các field: " + ", ".join(sorted(state)),
                               style="yellow"))
            return
        _print_json(console, f"State · {session_id}" + (f" · {argument}" if argument else ""),
                    runtime.redact_value_for_trace(
                        session_id, state[argument] if argument else state))
    elif command == "/working":
        _print_json(console, f"Working projection · {session_id}",
                    runtime.redact_value_for_trace(session_id, working_projection(state)))
    elif command == "/tools":
        _print_json(console, f"Tools · lượt {state['turn_id']}",
                    runtime.redact_value_for_trace(session_id, state.get("tool_calls", [])))
    else:
        services = runtime.context.memory
        identity = state.get("identity") or {}
        customer_ref = identity.get("customer_ref")
        enabled = services is not None and services.enabled
        data = {
            "enabled": enabled,
            "identity_status": identity.get("status"),
            "retrieved_snapshot": state.get("retrieval_context"),
            "stored": None,
        }
        if not enabled:
            data["reason"] = "Memory dài hạn chưa bật; khởi động với --memory-db <path>."
        elif identity.get("status") != "resolved" or not customer_ref:
            data["reason"] = "Chưa chốt khách hàng; không đọc memory riêng của ứng viên."
        else:
            recall = services.recall_engine(state["call_date"])
            data["customer_ref"] = customer_ref
            data["stored"] = {
                "profile": recall.profile_view(customer_ref),
                "episodic": recall.recent_episodes(customer_ref),
                "journeys": recall.open_journeys(customer_ref),
                "quote_history": services.store.load_quotes(customer_ref),
            }
            data["note"] = "Episodic: tối đa 3 phiên; journey: tối đa 2 đang mở. Giá là lịch sử, không phải giá hiện hành."
        _print_json(console, f"Memory · {session_id}", data)


async def _chat(console: Console, runtime: AgentRuntime) -> int:
    session_id = "default"
    sessions: dict[str, tuple[Channel, Identifiers]] = {}
    console.print("[yellow]Chat chạy Perceive → Orchestrator → retrieval policy → Respond "
                  "và vòng commerce tool. Handoff chỉ chạy khi được yêu cầu. "
                  "Chỉ dùng dữ liệu thử nghiệm.[/yellow]")
    console.print("[dim]Định danh chỉ dùng tra CRM, không tự xác minh khách. "
                  "Dùng dữ liệu fixture, không nhập định danh thật.[/dim]")
    identity = _prompt_identity(console)
    if identity is None:
        return 0
    sessions[session_id] = identity
    while True:
        console.print(Panel(Text(
            f"Phiên: {session_id}\n\n1. Chat\n2. Tạo / chọn phiên\n3. Thoát"
        ), title="Call Center Agent"))
        choice = Prompt.ask("Chọn", choices=["1", "2", "3"], console=console)
        if choice == "3":
            return 0
        if choice == "2":
            console.print(Text("Các phiên: " + ", ".join(sorted(sessions))))
            selected = Prompt.ask("Tên phiên (/quit: thoát, /back: menu)",
                                  default="default", console=console).strip() or "default"
            if selected == "/quit":
                return 0
            if selected == "/back":
                continue
            if selected not in sessions:
                identity = _prompt_identity(console)
                if identity is None:
                    return 0
                sessions[selected] = identity
            session_id = selected
            continue

        console.print("[dim]/help: lệnh kiểm tra · /state · /working · /memory · /tools · /back · /quit[/dim]")
        while True:
            message = Prompt.ask("Bạn", console=console).strip()
            if message == "/back":
                break
            if message == "/quit":
                return 0
            if not message:
                continue
            if message.startswith("/"):
                try:
                    await _inspect_command(console, runtime, session_id, message)
                except Exception as error:
                    console.print(Text(
                        f"Không đọc được dữ liệu kiểm tra ({type(error).__name__}); "
                        "không có turn nào được gửi.", style="red"))
                continue
            channel, identifiers = sessions[session_id]
            request = AgentRequest(
                session_id=session_id, turn_id=str(uuid4()), message=message,
                channel=channel, call_date=date.today().isoformat(), identifiers=identifiers,
            )
            try:
                with console.status("Đang xử lý lượt agent..."):
                    response = await runtime.run(request)
                # Bootstrap once; replaying these hints would undo a later person switch.
                sessions[session_id] = (channel, {})
                console.print(Text(f"Identity: {response.identity_status} · Tools: "
                                   + (", ".join(call["name"] for call in response.tool_calls) or "—"),
                                   style="dim"))
                if response.status == "completed":
                    console.print(Panel(Text(response.reply), title="Agent", border_style="green"))
                elif response.status == "staff_owned":
                    console.print("[yellow]Phiên đang do nhân viên xử lý.[/yellow]")
                else:
                    console.print(Panel(Text(response.error.message),
                                        title=f"Lỗi · {response.error.code}", border_style="red"))
                    if response.error.code == "turn_timeout":
                        console.print("[dim]Có thể tăng thời gian chờ bằng --turn-timeout khi mở CLI.[/dim]")
            except Exception:
                console.print("[red]Không thể xử lý lượt agent; chưa có phản hồi. Bạn có thể thử lại.[/red]")


def main() -> int:
    parser = argparse.ArgumentParser(description="Chat thử agent orchestrator và commerce tool loop")
    parser.add_argument("--turn-timeout", type=positive_seconds, default=DEFAULT_CLI_TIMEOUT,
                        help="Giới hạn chờ mỗi lượt, tính bằng giây (mặc định: 120)")
    parser.add_argument("--memory-db", type=Path, default=None,
                        help="Bật memory SQLite tại đường dẫn này; mặc định không dùng memory dài hạn")
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args.turn_timeout, memory_db=args.memory_db))
    except (EOFError, KeyboardInterrupt):
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
