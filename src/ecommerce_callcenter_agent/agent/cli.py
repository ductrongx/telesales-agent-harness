"""Rich chat interface for the message -> LLM -> response graph."""
import asyncio
import argparse
import math
from datetime import date
from uuid import uuid4

from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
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
    crm = CommerceMCPClient.from_config(DEFAULT_CONFIG_PATH.parent / "mcp.json")
    try:
        client = LLMClient()
        await crm.__aenter__()
        runtime = AgentRuntime(client, crm_client=crm, turn_timeout=turn_timeout)
    except KeyError as error:
        console.print(Text(f"Thiếu cấu hình hoặc biến môi trường: {error.args[0]}", style="red"))
        return 1
    except Exception:
        console.print("[red]Không khởi tạo được LLM hoặc CRM MCP. Kiểm tra cấu hình và .env.[/red]")
        return 1

    try:
        return await _chat(console, runtime)
    finally:
        await crm.aclose()


async def _chat(console: Console, runtime: AgentRuntime) -> int:
    session_id = "default"
    sessions = {session_id}
    console.print("[yellow]Chat có Perception và Identity qua CRM; chưa có tool loop bán hàng. "
                  "Bộ lọc PII theo quy tắc có giới hạn; không nhập dữ liệu nhạy cảm.[/yellow]")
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
            session_id = selected
            sessions.add(session_id)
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
            request = AgentRequest(
                session_id=session_id, turn_id=str(uuid4()), message=message,
                channel="other", call_date=date.today().isoformat(), identifiers={},
            )
            try:
                with console.status("Đang gọi LLM..."):
                    response = await runtime.run(request)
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
                console.print("[red]Lỗi gọi LLM; chưa có phản hồi. Bạn có thể thử lại.[/red]")


def main() -> int:
    parser = argparse.ArgumentParser(description="Chat thử Perception và Identity")
    parser.add_argument("--turn-timeout", type=positive_seconds, default=DEFAULT_CLI_TIMEOUT,
                        help="Giới hạn chờ mỗi lượt, tính bằng giây (mặc định: 45)")
    args = parser.parse_args()
    try:
        return asyncio.run(_run(args.turn_timeout))
    except (EOFError, KeyboardInterrupt):
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
