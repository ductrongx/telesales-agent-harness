"""Policy MCP preserves RAG filtering and lets the agent issue a focused query."""
from __future__ import annotations

import os
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastmcp import Client

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.mcp_servers import rag_server
from ecommerce_callcenter_agent.rag import ingest_policy
from ecommerce_callcenter_agent.rag.schemas import SearchResult
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, ToolResult
from tests.test_agent_loop import Model, call

ROOT = Path(__file__).resolve().parents[1]


class PolicyMCPTests(unittest.IsolatedAsyncioTestCase):
    def test_default_and_explicit_model_configuration(self):
        with patch.dict(os.environ):
            os.environ.pop("SUDO_RAG_MCP_MODEL", None)
            os.environ.pop("SUDO_RAG_MCP_MODE", None)
            self.assertEqual(rag_server._settings(None, None), ("jina-v3", "hybrid"))
            self.assertEqual(rag_server._settings("bge-m3", "dense"), ("bge-m3", "dense"))

    @classmethod
    def setUpClass(cls):
        root = ROOT / "outputs"
        root.mkdir(exist_ok=True)
        cls.directory = root / ("rag-mcp-test-" + uuid4().hex)
        cls.directory.mkdir()
        cls.index = cls.directory / "index.json"
        ingest_policy(ROOT / "dataset/btc/policy", cls.index)

    @classmethod
    def tearDownClass(cls):
        if cls.directory.resolve().parent != (ROOT / "outputs").resolve():
            raise RuntimeError("Refusing to remove a directory outside outputs")
        shutil.rmtree(cls.directory)
        rag_server._load_search.cache_clear()

    async def test_mcp_search_respects_version_and_public_boundary(self):
        with patch.dict(os.environ, {"SUDO_RAG_INDEX": str(self.index),
                                      "SUDO_RAG_MCP_MODEL": "linked",
                                      "SUDO_RAG_MCP_MODE": "hybrid"}):
            rag_server._load_search.cache_clear()
            async with Client(rag_server.mcp) as client:
                result = (await client.call_tool("policy_search", {
                    "query": "Thời hạn đổi trả", "source_query": "Thời hạn đổi trả",
                    "call_date": "2026-10-15",
                    "scope": "order", "order_created_at": "2026-09-30",
                    "received_at": "2026-10-02", "requested_at": "2026-10-10",
                })).data
                ids = [item["chunk_id"] for item in result["items"]]
                self.assertEqual(result["status"], "ok")
                self.assertIn("DT-OLD-01", ids)
                self.assertNotIn("DT-01", ids)
                self.assertNotIn("evidence_ids", result)
                self.assertTrue(all(item["content"] for item in result["items"]))
                restricted = (await client.call_tool("policy_search", {
                    "query": "chính sách giá", "source_query": "giá nhập nội bộ",
                    "call_date": "2026-10-15",
                })).data
                self.assertEqual(restricted["status"], "restricted")
                self.assertEqual(restricted["items"], [])
                restricted_ids = {chunk.chunk_id for chunk in rag_server._search().chunks
                                  if chunk.classification == "restricted"}
                self.assertTrue(restricted_ids)
                self.assertTrue(restricted_ids.isdisjoint(
                    item["chunk_id"] for item in restricted["items"]))
                invented_date = await client.call_tool("policy_search", {
                    "query": "đơn đặt ngày 01/08/2026 đổi trả",
                    "source_query": "Đơn này đổi trả được không?",
                    "call_date": "2026-10-15",
                }, raise_on_error=False)
                self.assertTrue(invented_date.is_error)

    async def test_stdio_client_discovers_and_calls_policy_search(self):
        with patch.dict(os.environ, {"SUDO_RAG_INDEX": str(self.index),
                                      "SUDO_RAG_MCP_MODEL": "linked",
                                      "SUDO_RAG_MCP_MODE": "hybrid"}):
            async with CommerceMCPClient.from_config(ROOT / "configs/mcp.json", server="rag") as client:
                tools = await client.list_tools()
                self.assertEqual([tool.mcp_name for tool in tools], ["policy_search"])
                result = await client.call_tool("policy_search", {
                    "query": "Chính sách bảo hành", "source_query": "Chính sách bảo hành",
                    "call_date": "2026-10-15",
                })
                self.assertTrue(result.ok)
                self.assertIn(result.data["status"], {"ok", "no_result"})
                self.assertNotIn("evidence_ids", result.data)

    async def test_agent_exposes_query_only_and_host_supplies_date(self):
        class RagClient:
            def __init__(self):
                self.calls = []

            async def list_tools(self):
                return [SimpleNamespace(mcp_name="policy_search", business_name="policy.search",
                                        description="Search policy", input_schema={})]

            async def call_tool(self, name, args, **kwargs):
                self.calls.append((name, args))
                return ToolResult(business_name="policy.search", mcp_name=name,
                                  arguments=args, status="ok", duration_ms=1,
                                  model_safe=True, data={"status": "no_result", "items": []})

        rag = RagClient()
        model = Model(call("policy_search", {"query": "Điều kiện đổi trả"}),
                      "Dạ hiện em chưa có thông tin về điều kiện đổi trả ạ.")
        runtime = AgentRuntime(model, rag_client=rag,
                               policy_search=lambda *a, **k: SearchResult("no_result"),
                               turn_timeout=30)
        request = AgentRequest(session_id="rag-mcp-agent", turn_id="one",
                               message="Điều kiện đổi trả là gì?", channel="web_chat",
                               call_date="2026-10-15", identifiers={})
        response = await runtime.run(request)
        self.assertEqual(response.status, "completed")
        self.assertEqual(rag.calls[0][1]["call_date"], "2026-10-15")
        self.assertEqual(rag.calls[0][1]["query"], "Điều kiện đổi trả")
        self.assertEqual(rag.calls[0][1]["source_query"], "Điều kiện đổi trả")
        exposed = next(t["function"] for t in model.requests[0]["tools"]
                       if t["function"]["name"] == "policy_search")
        self.assertEqual(set(exposed["parameters"]["properties"]), {"query"})
        self.assertEqual(response.tool_calls[0]["name"], "policy.search")

    async def test_agent_calls_policy_over_real_stdio_with_commerce_connected(self):
        config = ROOT / "configs/mcp.json"
        with patch.dict(os.environ, {"SUDO_RAG_INDEX": str(self.index),
                                      "SUDO_RAG_MCP_MODEL": "linked",
                                      "SUDO_RAG_MCP_MODE": "hybrid"}):
            async with CommerceMCPClient.from_config(config) as commerce, \
                    CommerceMCPClient.from_config(config, server="rag") as rag:
                model = Model(call("policy_search", {"query": "Điều kiện đổi trả"}),
                              "Đã tìm chính sách đổi trả.")
                runtime = AgentRuntime(model, crm_client=commerce, rag_client=rag,
                                       policy_search=lambda *a, **k: SearchResult("no_result"),
                                       turn_timeout=30)
                response = await runtime.run(AgentRequest(
                    session_id="rag-mcp-stdio", turn_id="one",
                    message="Hàng đã mở hộp còn đủ điều kiện đổi trả không?", channel="web_chat",
                    call_date="2026-10-15", identifiers={}))
                self.assertEqual(response.status, "completed")
                self.assertEqual(response.tool_calls[0]["name"], "policy.search")
                self.assertEqual(response.tool_calls[0]["result"]["status"], "ok")
                self.assertEqual(response.tool_calls[0]["args"]["call_date"], "2026-10-15")

