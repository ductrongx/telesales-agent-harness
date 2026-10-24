"""Run real CRM MCP checks, optionally the configured live model. No raw PII output."""
import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")

from dotenv import load_dotenv
from langchain_core.messages import AIMessage

from ecommerce_callcenter_agent.agent.contracts import AgentRequest, PerceptionResult
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.identity.evidence import IdentityEvidence
from ecommerce_callcenter_agent.identity.resolver import resolve_identity
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.perception.perceive import perceive
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient


async def smoke(args) -> None:
    customers = json.loads((ROOT / "dataset/btc/catalog/crm_seed.json").read_text(encoding="utf-8"))["customers"]
    counts = Counter(c["phone"] for c in customers)
    unique = next(c for c in customers if counts[c["phone"]] == 1)
    shared = next(c for c in customers if counts[c["phone"]] > 1)
    perception = PerceptionResult(intent="product_inquiry", entities=[], uncertainties=[])
    async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json") as crm:
        for name, hints, expected in (
            ("not_found", {"fb_id": "smoke-fixture-unknown"}, "unverified"),
            ("shared", {"phone": shared["phone"]}, "ambiguous"),
            ("candidate_without_evidence", {"phone": unique["phone"]}, "unverified"),
        ):
            result = await resolve_identity(hints, perception, None, (), crm)
            assert result.identity_status == expected, name
            print(json.dumps({"check": name, "status": result.identity_status}))
        if not args.live_model:
            return
        load_dotenv(ROOT / ".env")
        client = LLMClient(args.config) if args.config else LLMClient()
        cases = [
            "Tìm máy lọc không khí dưới 5 triệu cho phòng 25m2",
            "SKU-AP-X giá bao nhiêu?", "SKU-AP-X còn hàng không?", "Xin chào",
        ]
        for index, text in enumerate(cases):
            result = await perceive(text, [], f"live-{index}", "2026-10-15", client=client, model=args.model)
            if index == 0:
                assert any(e.name == "budget_vnd" and e.value == 5000000 for e in result.entities)
            if index in (1, 2):
                assert any(e.value == "SKU-AP-X" for e in result.entities)
            print(json.dumps({"check": f"live_perception_{index}", "intent": result.intent,
                              "entity_count": len(result.entities)}))
        context = [AIMessage(content="Mẫu SKU-AP-X", additional_kwargs={"turn_id": "origin"})]
        result = await perceive("mẫu đó còn hàng?", context, "followup", "2026-10-15",
                                client=client, model=args.model)
        assert any(e.value == "SKU-AP-X" and e.source_turn_id == "origin" for e in result.entities)
        print(json.dumps({"check": "live_reference_origin", "ok": True}))

        class AuditedClient:
            def __init__(self):
                self.calls = 0

            async def acompletion(self, **kwargs):
                serialized = json.dumps(kwargs["messages"], ensure_ascii=False)
                for key in ("phone", "name", "fb_id", "zalo_id"):
                    if unique.get(key):
                        assert unique[key] not in serialized, "raw CRM value in model input"
                assert "PRIVATE_DEMO_CONTEXT" not in serialized, "old private context in model input"
                self.calls += 1
                return await client.acompletion(**kwargs)

        audited = AuditedClient()
        # This smoke run permits a longer timeout; it does not certify p95 latency.
        runtime = AgentRuntime(audited, args.model, crm_client=crm, turn_timeout=45)
        def req(turn, text, identifiers=None):
            return AgentRequest(session_id="live-smoke", turn_id=turn, message=text,
                                channel="web_chat", call_date="2026-10-15", identifiers=identifiers or {})
        evidence = IdentityEvidence("live-smoke", unique["customer_id"], "internal_demo",
                                    datetime.now(timezone.utc) + timedelta(minutes=5))
        first = await runtime.run(req("one", "Tôi muốn xem sản phẩm", {"phone": unique["phone"]}),
                                  trusted_evidence=(evidence,))
        assert first.status == "completed" and first.identity_status == "verified", "graph first turn failed"
        config = {"configurable": {"thread_id": "live-smoke"}}
        await runtime.graph.aupdate_state(config, {
            "messages": [AIMessage(content="PRIVATE_DEMO_CONTEXT", id="demo-private",
                additional_kwargs={"turn_id": "one", "visibility": "private"})],
        }, as_node="plan")
        second = await runtime.run(req("two", "Tôi là người khác, muốn hỏi sản phẩm"))
        assert second.status == "completed" and second.identity_status == "unverified", "switch turn failed"
        state = (await runtime.graph.aget_state(config)).values
        assert "PRIVATE_DEMO_CONTEXT" not in repr(state)
        print(json.dumps({"check": "live_graph_switch_person", "ok": True,
                          "model_calls": audited.calls, "evidence_source": "internal_demo"}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live-model", action="store_true")
    parser.add_argument("--model", default="fast")
    parser.add_argument("--config", type=Path)
    args = parser.parse_args()
    try:
        asyncio.run(smoke(args))
    except Exception as exc:
        # Provider exception bodies can contain credentials/payloads; do not print them.
        print(json.dumps({"ok": False, "error_type": type(exc).__name__}), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
