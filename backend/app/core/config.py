import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.runtime_paths import dev_documents


PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    postgres_db: str
    postgres_user: str
    postgres_password: SecretStr
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    sqlalchemy_echo: bool = False
    jwt_secret_key: SecretStr
    jwt_access_token_expire_minutes: int = 30
    document_storage_dir: Path = Field(default_factory=dev_documents)

    embedding_base_url: str = "http://127.0.0.1:18181/v1"
    embedding_model: str = "Qwen3-Embedding-0.6B"
    embedding_api_key: SecretStr | None = None
    embedding_dimensions: int = Field(default=1024, ge=1, le=16000)
    llm_provider: Literal["local", "deepseek"] = "local"
    deepseek_model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"
    deepseek_api_key: SecretStr | None = None
    llm_base_url: str = "http://127.0.0.1:18182/v1"
    llm_model: str = "Qwen3-0.6B"
    llm_api_key: SecretStr | None = None
    rag_min_similarity: float = Field(default=0.50, ge=0, le=1)



@lru_cache
def get_settings() -> Settings:
    if os.environ.get("DOCPILOT_CONTAINER") == "1":
        directories = ["/run/db-key", "/run/jwt-key"]
        if os.environ.get("LLM_PROVIDER") == "deepseek":
            directories.append("/run/secrets")
        return Settings(_env_file=None, _secrets_dir=tuple(directories))
    return Settings()
