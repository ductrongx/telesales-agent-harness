# Architecture

This project will contain a call-center AI system with modular packages for:

- `agent` - agent orchestration
- `memory` - conversation state and long-term memory
- `tools` - external tool interfaces
- `rag` - retrieval-augmented generation
- `guardrails` - policy, safety, and validation checks
- `evaluation` - offline and online evaluation utilities

Business logic is intentionally deferred until project requirements are finalized.


```text

                         ┌───────────────────────────────┐
                         │            INPUT              │
                         │ Hotline / Zalo / Facebook     │
                         └──────────────┬────────────────┘
                                        │
                                        ▼
                         ┌───────────────────────────────┐
                         │           PERCEIVE            │
                         │                               │
Hotline ──► ASR ─────────┤ raw_text                      │
Chat ────────────────────┤ normalize / ITN               │
                         │ intent / dialogue act          │
                         │ turn-level entity extraction   │
                         └──────────────┬────────────────┘
                                        │
                         e.g.
                         {
                           intent: "product_inquiry",
                           entities: {
                             sku: "SKU-AP-Y",
                             budget_vnd: 5_500_000
                           }
                         }
                                        │
                                        ▼
                         ┌───────────────────────────────┐
                         │       RESOLVE IDENTITY        │
                         │                               │
                         │ phone / zalo_id / fb_id       │
                         │              ↓                │
                         │         customer_id           │
                         └──────────────┬────────────────┘
                                        │
                                        ▼
                ┌────────────────────────────────────────────┐
                │                 RETRIEVE                   │
                │                                            │
                │ customer_id → Profile Memory               │
                │             → Episodic Memory              │
                │             → CRM / relevant context       │
                └───────────────────┬────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────┐
│                       WORKING / GRAPH STATE                        │
│                                                                    │
│ messages                                                           │
│ current_intent                                                     │
│ current_entities                                                   │
│ customer_id                                                        │
│ profile                                                            │
│ retrieved_episodes                                                 │
│ task / transaction state                                           │
│ tool_results                                                       │
│                                                                    │
│                 Checkpointer persists this state                    │
└──────────────────────────────┬─────────────────────────────────────┘
                               │
                               ▼
              ┌────────────── AGENT LOOP ──────────────┐
              │                                         │
              │                 PLAN                    │
              │                  │                      │
              │                  ▼                      │
              │              GUARDRAIL                  │
              │                  │                      │
              │                  ▼                      │
              │                 ACT                     │
              │                  │                      │
              │                  ▼                      │
              │               OBSERVE                   │
              │                  │                      │
              │                  └────────► PLAN        │
              │                                         │
              │              until DONE                 │
              └──────────────────┬──────────────────────┘
                                 │
                                 ▼
                         FINAL RESPONSE
                           /          \
                          /            \
                         ▼              ▼
                     OUTPUT          PERSIST
                       │                │
                 Text / TTS        Memory Extractor
                       │                │
                       ▼                ▼
                     USER       Memory Candidates
                                        │
                                   Memory Policy
                                    /       \
                                   ▼         ▼
                               Profile    Episodic
```