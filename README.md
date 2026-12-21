# Memio

**A Vietnamese sales assistant that remembers returning customers across conversations.**

A customer asks about an air purifier in chat, then calls the next day about the warranty. Memio recalls her room size and budget and passes the open question to a human agent. Copilot drafts a reply and flags a price mismatch before the agent sends it.

Built by a team for **SUDO CODE 2026** with Python, FastAPI, LangGraph, MCP, SQLite and WebRTC. The interface and detailed documentation are in Vietnamese.

[Watch the demo](#product-demo) · [Try it locally](#try-the-demo) · [Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION_REPORT.md) · [Tài liệu tiếng Việt](docs/README.md)

## Product demo

https://github.com/user-attachments/assets/fcb1a73e-1ea0-404d-8a83-ea8019784765

[Watch in Full HD on Google Drive](https://drive.google.com/file/d/1oTudZP33bNvDUAD8rZqrLeaW5Pv6oiii/view?usp=sharing) · 2 min · Vietnamese audio and captions · Synthetic customer data

## Try the demo

From the repository root, run the static UI with Python 3.12. The demo uses in-browser fixtures and requires no API key, model download or package installation.

```sh
python ui/serve.py 5173
```

Open [Workspace](http://127.0.0.1:5173/workspace?demo=1), select the first conversation marked **Chờ tiếp nhận**, then switch between **Bàn giao** and **Hồ sơ**. The [customer view](http://127.0.0.1:5173/chat?demo=1) is also available. Keep `?demo=1` in the URL.

![Memio Workspace showing a simulated Zalo conversation, the customer's budget and a pending warranty question in the handoff brief](docs/assets/workspace.png)

## What changes when the agent remembers?

The team compared two configurations on **50 synthetic scenarios spanning 140 calls**. Both used the same model, tools and catalog. The baseline started each call with empty customer memory. With cross-session memory, the agent completed **19 more scenarios**.

| Metric | Baseline | With memory |
| --- | ---: | ---: |
| Successful scenarios | 24/50 (48%) | **43/50 (86%)** |
| Repeat-question rate | 16.9% | **3.0%** |
| Context carryover rate | 4.2% | **69.1%** |
| Incorrect price or promotion claims | 14.6% | **2.0%** |

These are team benchmark results from 28 November 2026. Traces were generated at `6aa2f06` and scored using speech extractor 2.4.3. The [evaluation report](docs/EVALUATION_REPORT.md) documents denominators, scoring limitations and failed cases. See [how to reproduce the comparison](docs/guides/evaluation.md).

## How it works

| Engineering problem | Implementation | Code |
| --- | --- | --- |
| Reconnecting a returning customer | Resolve identity, retrieve relevant facts from SQLite and prepare a brief for the current call. | [Identity](src/ecommerce_callcenter_agent/identity/) · [Memory](src/ecommerce_callcenter_agent/memory/) · [Call brief](src/ecommerce_callcenter_agent/agent/brief.py) |
| Keeping commercial claims accurate | LangGraph coordinates MCP tools for price, inventory and order actions. The verifier checks proposed replies against tool results. | [Agent](src/ecommerce_callcenter_agent/agent/) · [MCP servers](src/ecommerce_callcenter_agent/mcp_servers/) · [Verifier](src/ecommerce_callcenter_agent/agent/verifier.py) |
| Finding the applicable policy | Combine lexical and semantic retrieval with date and access checks. | [Policy retrieval](src/ecommerce_callcenter_agent/rag/) |
| Transferring a live conversation | Stream voice over WebRTC and share a handoff brief and Copilot suggestions with the operator. | [Voice](src/ecommerce_callcenter_agent/voice/) · [Workspace](ui/) |
| Learning from feedback | Review examples and proposed changes, compare versions and activate an approved release. | [Improvement workflow](src/ecommerce_callcenter_agent/improvement/) |

## Run the agent locally

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). Allow about 15 GB of free disk space for the default setup. Model downloads require internet access and LLM requests can incur charges.

1. Run `uv sync --locked`.
2. If you do not already have a `.env`, copy [`.env.example`](.env.example) to `.env` and set `DEEPSEEK_API_KEY`. Check [model routing](configs/model.yaml) if using a different provider.
3. Run setup. Once it prints `Ready.`, start the server.

```sh
uv run --no-sync python scripts/setup.py
uv run --no-sync python -m ecommerce_callcenter_agent.main
```

Open [Chat](http://127.0.0.1:8000/chat), [Workspace](http://127.0.0.1:8000/workspace) or the [API explorer](http://127.0.0.1:8000/docs). For live calls, install `uv sync --locked --extra tts --extra voice`, rerun setup and restart the server. See the [setup guide](docs/SETUP.md) for model sizes and troubleshooting.

> **Local demo scope**
>
> Workspace has no authentication or role-based access control. Keep it on localhost and use synthetic data. The demo illustrates channel workflows using fixtures. Live Fanpage and Zalo accounts are not required.

## Explore the repository

| Path | Contents |
| --- | --- |
| [src/ecommerce_callcenter_agent/](src/ecommerce_callcenter_agent/) | Python application, agent runtime, tools and evaluation logic |
| [ui/](ui/) | Customer chat, operator Workspace and browser fixtures |
| [configs/](configs/) | Provider routing, MCP, catalog and voice settings |
| [dataset/](dataset/README.md) | Competition inputs, synthetic data and generation code |
| [scripts/](scripts/README.md) | Setup, evaluation, audio, dataset and development commands |
| [tests/](tests/) · [ui/tests/](ui/tests/) | Python and Node.js test suites |
| [docs/](docs/README.md) | Architecture, setup, benchmarks and technical guides |

Run `node ui/tests/run.cjs` for the browser-independent UI suite. For Python, use `uv run --no-sync python -X utf8 -m unittest discover -s tests -t .` after setup. Some integration tests start local MCP servers or require model files.
