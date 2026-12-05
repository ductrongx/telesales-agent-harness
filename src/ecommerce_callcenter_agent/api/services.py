"""Process-owned services; no provider connections or inference during import."""
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
import logging
import os
from pathlib import Path

import litellm

from ecommerce_callcenter_agent.agent.runtime import AgentRuntime
from ecommerce_callcenter_agent.api.settings import REPO_ROOT, Settings
from ecommerce_callcenter_agent.audio.pipeline import AudioPipeline
from ecommerce_callcenter_agent.audio.recognition import ZipformerRecognizer
from ecommerce_callcenter_agent.audio.service import AudioService
from ecommerce_callcenter_agent.catalog.provider import active_catalog, catalog_db_path
from ecommerce_callcenter_agent.chat.service import ChatService
from ecommerce_callcenter_agent.chat.store import ChatStore
from ecommerce_callcenter_agent.llm.client import LLMClient
from ecommerce_callcenter_agent.mcp_servers.commerce_store import DB_ENV
from ecommerce_callcenter_agent.tools.mcp_client import CommerceMCPClient, ServerConfig
from ecommerce_callcenter_agent.voice.config import load_voice_config
from ecommerce_callcenter_agent.voice.copilot import Copilot, mcp_quote_source
from ecommerce_callcenter_agent.voice.service import VoiceService, catalog_product_name


@dataclass
class Services:
    runtime: AgentRuntime
    chat: ChatService | None = None
    audio: AudioService | None = None
    #: Realtime hotline calls; needs ``chat`` (a call is persisted as a hotline conversation).
    voice: VoiceService | None = None


@asynccontextmanager
async def open_services(settings: Settings):
    catalog = active_catalog()
    # Provider/debug loggers can include request data, credentials or exception bodies.
    # This entrypoint owns the process; CLI/eval logging policies are unchanged.
    litellm.set_verbose = False
    litellm.suppress_debug_info = True
    for name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy", "httpx", "httpcore"):
        logging.getLogger(name).disabled = True
    async with AsyncExitStack() as resources:
        resources.push_async_callback(litellm.close_litellm_async_clients)
        client = LLMClient(settings.model_config_path)
        recognizer = ZipformerRecognizer(
            load_voice_config(),
            max_duration_seconds=settings.audio_max_duration_seconds,
        )
        resources.callback(recognizer.close)
        audio = AudioService(AudioPipeline(
            recognizer, client=client if settings.audio_extractor == "llm" else None,
            model=settings.model,
            corrections_path=settings.asr_corrections_path,
            diarization_config=settings.audio_diarization_config(),
            extraction_batch_size=settings.extraction_batch_size,
            sku_reading_mode=settings.asr_sku_reading_mode,
        ))
        commerce_config = ServerConfig.load(settings.mcp_config_path, "commerce")
        database = Path(commerce_config.env.get(DB_ENV) or os.environ.get(DB_ENV)
                        or REPO_ROOT / ".local" / "commerce.sqlite3")
        commerce_config.env[DB_ENV] = str(catalog_db_path(database.resolve(), catalog))
        crm = CommerceMCPClient(commerce_config)
        # Register before entering: discovery can fail after the subprocess connects.
        resources.push_async_callback(crm.aclose)
        await crm.__aenter__()
        rag_config = ServerConfig.load(settings.mcp_config_path, "rag")
        rag_config.env["SUDO_RAG_INDEX"] = str(settings.rag_index.resolve())
        rag = CommerceMCPClient(rag_config)
        resources.push_async_callback(rag.aclose)
        await rag.__aenter__()
        if os.environ.get("SUDO_RAG_WARMUP", "1") != "0" and hasattr(rag, "call_tool"):
            try:
                # Preload Jina v3 and passage vectors in the RAG MCP subprocess before
                # accepting HTTP requests, so the first policy.search never stalls a live turn.
                await rag.call_tool(
                    "policy_search",
                    {"query": "chính sách đổi trả", "source_query": "chính sách đổi trả",
                     "call_date": "2026-10-15", "scope": "general"},
                    timeout=60.0,
                )
            except Exception:
                logging.getLogger(__name__).warning("RAG startup warmup skipped", exc_info=True)
        memory = None
        if settings.memory_db is not None:
            from ecommerce_callcenter_agent.agent.memory import MemoryServices
            from ecommerce_callcenter_agent.memory.sqlite_store import SqliteMemoryStore

            store = resources.enter_context(SqliteMemoryStore(catalog_db_path(settings.memory_db, catalog)))
            store.migrate()
            memory = MemoryServices(store)
        runtime = AgentRuntime(client, model=settings.model, crm_client=crm,
                               memory=memory, rag_client=rag, turn_timeout=settings.agent_timeout,
                               require_checkout_readback=True,
                               improvement_service=_improvement_service(resources, settings),
                               follow_improvement_releases=True)
        # Memory is written in the background after each reply. Registered after the store,
        # so on shutdown (last in, first out) the last turns finish writing before it closes.
        resources.push_async_callback(runtime.flush_memory)
        resources.push_async_callback(runtime.flush_improvement)
        chat = None
        voice = None
        if settings.chat_db is not None:
            chat_store = resources.enter_context(ChatStore(catalog_db_path(settings.chat_db, catalog)))
            chat_store.migrate()
            chat_store.recover_interrupted()
            from ecommerce_callcenter_agent.callback_rules import business_now, parse

            simulation_now = (parse(settings.callback_simulation_now)
                              if settings.callback_simulation_now else None)

            # Text calls work without any voice model; audio endpoints check audio_ready.
            # The copilot reads current prices through its own tool session, so the agent's is never contended.
            copilot_crm = CommerceMCPClient(commerce_config)
            resources.push_async_callback(copilot_crm.aclose)
            await copilot_crm.__aenter__()
            copilot = Copilot(
                mcp_quote_source(copilot_crm),
                llm_client=client,
                model=settings.model,
                product_name_fn=catalog_product_name,
            )
            chat = ChatService(
                chat_store,
                runtime,
                memory=memory,
                callback_clock=(lambda: simulation_now) if simulation_now is not None else business_now,
                callback_simulation_now=settings.callback_simulation_now,
                copilot=copilot,
            )
            chat_store.recover_copilot()
            resources.push_async_callback(chat.stop_copilot_workers)
            for conversation_id in chat_store.queued_copilot_conversations():
                chat.start_copilot_worker(conversation_id)
            voice = VoiceService(chat, load_voice_config(), copilot=copilot)
            resources.push_async_callback(voice.aclose)
            voice.warm_up()
        yield Services(runtime=runtime, chat=chat, audio=audio, voice=voice)


def _improvement_service(resources, settings):
    if settings.improvement_db is None:
        return None
    from ecommerce_callcenter_agent.improvement.service import ImprovementService
    from ecommerce_callcenter_agent.improvement.store import ImprovementStore

    store = resources.enter_context(ImprovementStore(settings.improvement_db))
    return ImprovementService(store)
