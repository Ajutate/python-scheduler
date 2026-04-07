import os
from functools import lru_cache

from pydantic_settings import BaseSettings

# Resolve env file based on APP_ENV (default: dev)
# Usage: set APP_ENV=dev | staging | prod before running
_APP_ENV = os.getenv("APP_ENV", "dev").lower()
_ENV_FILE = f".env.{_APP_ENV}"


class Settings(BaseSettings):
    # ── Database ──
    database_url: str = "postgresql+psycopg2://postgres:postgres@localhost:5433/hl_bulk_processor"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30

    # ── External APIs ──
    sf_pull_api_url: str = "https://api.example.com/hl/queries"
    sf_push_api_url: str = "https://api.example.com/hl/responses"
    sf_hl_fetch_limit: int = 100
    http_proxy: str = ""   # e.g. "http://proxy.corp:8080" — leave empty to disable
    https_proxy: str = ""  # e.g. "http://proxy.corp:8443" — leave empty to disable

    # ── SOQL Pull Queries ──
    # Controls which SELECT statement is used in the pull API request.
    # sf_query_flag=1 → sf_query_soql_flag1, any other value → sf_query_soql_flag_other.
    # Both values are the SELECT...WHERE portion; LIMIT is appended at runtime.
    # Configure all three in the environment-specific .env file.
    sf_query_flag: int = 1
    sf_query_soql_flag1: str = ""
    sf_query_soql_flag_other: str = ""

    # ── OAuth2 Auth API ──
    sf_auth_token_url: str = "https://api.example.com/service/oauth2/token"
    sf_auth_grant_type: str = "password"
    sf_auth_client_id: str = ""
    sf_auth_client_secret: str = ""
    sf_auth_username: str = ""
    sf_auth_password: str = ""

    # ── Scheduler crontab expressions ("minute hour day month day_of_week") ──
    alloter_cron: str = "0/1 * * * *"   # every minute
    agent1_cron: str = "0/5 * * * *"    # every 5 minutes (after alloter)
    agent2_cron: str = "0/10 * * * *"   # every 10 minutes (after alloter)

    scheduler_max_instances: int = 1
    scheduler_misfire_grace_time: int = 30

    # ── Agent IDs (round-robin assignment by the alloter) ──
    agent_ids: list[str] = ["a1", "a2"]

    # ── Parallel processing ──
    parallel_workers: int = 5
    agent_query_limit: int = 100      # max records picked by one agent pipeline batch
    push_batch_limit: int = 100       # max records sent in one push API batch
    stuck_requeue_limit: int = 100    # max stuck records requeued in one alloter run
    stuck_processing_timeout_minutes: int = 10
    case_number_dedup_window_minutes: int = 30  # block same case_number re-processing within this window on same day

    # ── LiteLLM / OpenAI ──
    openai_api_base: str = "http://localhost:4000"
    openai_api_key: str = ""
    openai_model: str = "qwen2.5:14b"
    openai_temperature: float = 0.0

    # ── MCP Server ──
    mcp_server_command: str = "python"
    mcp_server_args: str = "-m app.mcp_tools"

    # ── App ──
    log_level: str = "INFO"
    log_file: str = "logs/app.log"       # set to "" to disable file logging
    log_max_bytes: int = 5 * 1024 * 1024   # 5 MB — rotate on size
    log_backup_count: int = 30             # keep 30 rotated files

    model_config = {"env_file": _ENV_FILE, "env_file_encoding": "utf-8"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
