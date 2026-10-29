"""Rich chat interface for the orchestrator and explicit response graph."""
import asyncio
import argparse
import math
import sys
from contextlib import AsyncExitStack
from datetime import date
from uuid import uuid4

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, Channel, Identifiers
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.llm.router import DEFAULT_CONFIG_PATH
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient


DEFAULT_CLI_TIMEOUT = 45.0


def positive_seconds(value: str) -> float:
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("Thời gian chờ phải là số dương hữu hạn")
    return seconds


async def _run(turn_timeout: float = DEFAULT_CLI_TIMEOUT) -> int:
    console = Console()
    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    async with AsyncExitStack() as resources:
        try:
            client = LLMClient()
            crm = CommerceMCPClient.from_config(DEFAULT_CONFIG_PATH.parent / "mcp.json")
            await resources.enter_async_context(crm)
            runtime = AgentRuntime(client, crm_client=crm, turn_timeout=turn_timeout)
        except KeyError as error:
            console.print(Text(f"Thiếu cấu hình hoặc biến môi trường: {error.args[0]}", style="red"))
            return 1
        except Exception:
            console.print("[red]Không khởi tạo được LLM hoặc CRM MCP. Kiểm tra cấu hình và .env.[/red]")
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


async def _chat(console: Console, runtime: AgentRuntime) -> int:
    session_id = "default"
    sessions: dict[str, tuple[Channel, Identifiers]] = {}
    console.print("[yellow]Chat chạy Perceive → Orchestrator → Respond và vòng commerce tool. "
                  "Retrieval/handoff chưa cấu hình. Chỉ dùng dữ liệu thử nghiệm.[/yellow]")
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

        console.print("[dim]/back: menu · /quit: thoát[/dim]")
        while True:
            message = Prompt.ask("Bạn", console=console).strip()
            if message == "/back":
                break
            if message == "/quit":
                return 0
            if not message:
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
                        help="Giới hạn chờ mỗi lượt, tính bằng giây (mặc định: 45)")
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args.turn_timeout))
    except (EOFError, KeyboardInterrupt):
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
