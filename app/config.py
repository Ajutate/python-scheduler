from pydantic_settings import BaseSettings
from functools import lru_cache


class Settings(BaseSettings):
    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5433/hl_bulk_processor"

    # External APIs
    hl_query_api_url: str = "https://api.example.com/hl/queries"
    hl_query_api_key: str = ""
    hl_response_api_url: str = "https://api.example.com/hl/responses"
    hl_response_api_key: str = ""
    hl_fetch_limit: int = 100

    # Scheduler
    scheduler_interval_seconds: int = 5  # 5 seconds default

    # LiteLLM / OpenAI
    openai_api_base: str = "http://localhost:4000"  # LiteLLM proxy
    openai_api_key: str = ""
    openai_model: str = "qwen2.5:14b"
    openai_temperature: float = 0.0

    # MCP Server (stdio command path — used by mcp_client.py)
    mcp_server_command: str = "python"
    mcp_server_args: str = "-m app.mcp_tools"

    # App
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    log_level: str = "INFO"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


@lru_cache
def get_settings() -> Settings:
    return Settings()
