# HL Bulk Query Processor

Bulk processing pipeline for HL queries with a LangChain agent, MCP tools, and a configurable scheduler — built on FastAPI.

## Architecture

```
External HL API ──► Fetch & Store ──► LangChain Agent ──► Push Response ──► External Response API
                        │                   │                   │
                        └───── SQLite DB (audit trail) ────────┘
                                    │
                        MCP Server (stdio) ◄── Agent discovers tools dynamically
```

### Pipeline Stages

1. **Fetch** — Pulls HL queries in bulk from an external API (`limit`/`offset` pagination)
2. **Process** — Extracts fields (`account_number`, `mobile_number`, `case_number`, `email_body`), then passes them to a LangChain agent
3. **Agent** — Uses `ChatOpenAI` via LiteLLM proxy, auto-discovers MCP tools via `MultiServerMCPClient` (stdio), and decides which tools to call
4. **Push** — Sends agent responses back to an external response API
5. **Audit** — Every state change is recorded in the `audit_logs` table

### MCP Tools (auto-discovered by agent)

| Tool | Purpose |
|---|---|
| `classify_email` | Classify email intent (BILLING_ISSUE, COMPLAINT, etc.) |
| `extract_key_entities` | Extract dates, amounts, references, phones, emails |
| `generate_response_draft` | Generate a professional response draft |
| `validate_account` | Validate account number format |
| `summarize_email` | Summarize email body |

## Project Structure

```
├── main.py                 # Entry point — starts FastAPI server
├── mock_server.py          # Mock external API for local testing
├── pyproject.toml          # uv project config & dependencies
├── .env                    # Environment variables (local)
├── .env.example            # Template for .env
├── app/
│   ├── config.py           # Pydantic Settings (all configurable via .env)
│   ├── database.py         # SQLAlchemy async engine & session factory
│   ├── models.py           # ORM models: HLQuery, AuditLog
│   ├── schemas.py          # Pydantic request/response schemas
│   ├── repository.py       # CRUD operations with transaction support
│   ├── mcp_tools.py        # MCP server tools (stdio entry point)
│   ├── mcp_client.py       # MultiServerMCPClient factory (stdio transport)
│   ├── agent.py            # LangChain agent with ChatOpenAI via LiteLLM
│   ├── external_api.py     # HTTP clients for external APIs
│   ├── bulk_processor.py   # 3-stage pipeline: fetch → agent → push
│   ├── scheduler.py        # APScheduler with configurable interval
│   └── api.py              # FastAPI app with REST endpoints
```

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) package manager
- An OpenAI-compatible LLM endpoint (direct OpenAI or LiteLLM proxy)

## Setup

```bash
# 1. Clone and install dependencies
uv sync

# 2. Configure environment
cp .env.example .env
# Edit .env with your API keys and settings
```

### Key `.env` variables

```env
# External APIs (use mock server URLs for local testing)
HL_QUERY_API_URL=http://localhost:9000/hl/queries
HL_RESPONSE_API_URL=http://localhost:9000/hl/responses

# LLM — point to LiteLLM proxy or directly to OpenAI
OPENAI_API_BASE=http://localhost:4000
OPENAI_API_KEY=your-key
OPENAI_MODEL=gpt-4o

# Scheduler interval (seconds)
SCHEDULER_INTERVAL_SECONDS=300

# MCP server (stdio)
MCP_SERVER_COMMAND=python
MCP_SERVER_ARGS=-m app.mcp_tools
```

## Running

### 1. Start Mock External API (for local testing)

```bash
uv run python mock_server.py
# Runs on http://localhost:9000
# Docs: http://localhost:9000/docs
```

### 2. Start LiteLLM Proxy (optional)

```bash
litellm --model gpt-4o --port 4000
```

Or point `OPENAI_API_BASE` directly to `https://api.openai.com/v1`.

### 3. Start the Application

```bash
uv run python main.py
# FastAPI on http://localhost:8000
# Docs: http://localhost:8000/docs
```

### 4. Run the Schedulers

Each scheduler runs independently as a long-lived process. Open a separate terminal for each.

**Alloter** — fetches records from the external API and assigns them to agents:

```bash
python run_alloter.py
```

**Agent 1** — processes assigned records and pushes responses (agent `a1`):

```bash
python run_agent1.py
```

**Agent 2** — processes assigned records and pushes responses (agent `a2`):

```bash
python run_agent2.py
```

Each process runs its cron job on the schedule configured in `.env` and shuts down cleanly on `Ctrl+C`.

## API Endpoints

### Pipeline

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/pipeline/run` | Trigger full pipeline (fetch → process → push) |
| POST | `/api/v1/pipeline/fetch` | Fetch HL queries from external API |
| POST | `/api/v1/pipeline/process?limit=50` | Process pending queries through agent |
| POST | `/api/v1/pipeline/push?limit=50` | Push completed responses to external API |

### Queries

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/queries?status=FETCHED&limit=50` | List queries (filter by status) |
| GET | `/api/v1/queries/{id}/audit` | Get audit trail for a query |

### Scheduler

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/scheduler/status` | Current status and processing counts |
| PUT | `/api/v1/scheduler/config` | Update interval: `{"interval_seconds": 60}` |
| POST | `/api/v1/scheduler/start` | Start scheduler |
| POST | `/api/v1/scheduler/stop` | Stop scheduler |

### Health

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Health check |

## Processing States

```
PENDING → FETCHED → PROCESSING → AGENT_COMPLETED → RESPONSE_SENT
                         ↓                ↓
                       FAILED           FAILED
```

Each transition is recorded in the `audit_logs` table with timestamps and details.

## Tech Stack

| Component | Library |
|---|---|
| Web Framework | FastAPI + Uvicorn |
| Database | SQLAlchemy 2.0 (async) + aiosqlite |
| Agent | LangChain + LangGraph |
| LLM | ChatOpenAI via LiteLLM proxy |
| Tool Protocol | MCP (stdio transport) |
| Tool Discovery | langchain-mcp-adapters |
| Scheduler | APScheduler (AsyncIOScheduler) |
| HTTP Client | httpx (async) |
| Config | pydantic-settings + .env |