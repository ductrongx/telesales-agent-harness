"""Rich chat interface for the message -> LLM -> response graph."""
import asyncio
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


async def _run() -> int:
    console = Console()
    load_dotenv(DEFAULT_CONFIG_PATH.parents[1] / ".env")
    try:
        runtime = AgentRuntime(LLMClient())
    except KeyError as error:
        console.print(Text(f"Thiếu cấu hình hoặc biến môi trường: {error.args[0]}", style="red"))
        return 1
    except Exception:
        console.print("[red]Không khởi tạo được LLM. Kiểm tra configs/model.yaml và .env.[/red]")
        return 1

    session_id = "default"
    sessions = {session_id}
    console.print("[yellow]Chỉ nhập nội dung công khai; chưa có bộ lọc PII hay công cụ nghiệp vụ.[/yellow]")
    while True:
        console.print(Panel(Text(
            f"Phiên: {session_id}\n\n1. Chat\n2. Tạo / chọn phiên\n3. Thoát"
        ), title="Call Center Agent"))
        choice = Prompt.ask("Chọn", choices=["1", "2", "3"], console=console)
        if choice == "3":
            return 0
        if choice == "2":
            console.print(Text("Các phiên: " + ", ".join(sorted(sessions))))
            session_id = Prompt.ask("Tên phiên", default="default", console=console).strip() or "default"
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
                else:
                    console.print(Panel(Text(response.error.message), title="Lỗi", border_style="red"))
            except Exception:
                console.print("[red]Lỗi gọi LLM; chưa có phản hồi. Bạn có thể thử lại.[/red]")


def main() -> int:
    try:
        return asyncio.run(_run())
    except (EOFError, KeyboardInterrupt):
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
