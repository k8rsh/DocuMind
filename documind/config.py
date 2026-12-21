from pathlib import Path
from typing import Literal
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "DocuMind"
    database_url: str = "sqlite:///./data/documind.db"
    max_upload_mb: int = Field(default=20, ge=1, le=100)
    chunk_size: int = Field(default=1000, ge=100, le=10000)
    chunk_overlap: int = Field(default=150, ge=0, le=9999)
    default_top_k: int = Field(default=5, ge=1, le=20)
    openai_api_key: str | None = None
    openai_embedding_model: str = "text-embedding-3-small"
    openai_chat_model: str = "gpt-4o-mini"
    embedding_provider: Literal["auto", "openai", "local", "none"] = "auto"
    local_embedding_model: str = "BAAI/bge-small-en-v1.5"
    answer_provider: Literal["auto", "openai", "extractive"] = "auto"
    reranker_provider: Literal["auto", "fastembed", "none"] = "auto"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    rerank_candidate_pool: int = Field(default=20, ge=1, le=100)
    openai_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    openai_max_retries: int = Field(default=2, ge=0, le=8)
    log_level: str = "INFO"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("log_level", mode="before")
    @classmethod
    def validate_log_level(cls, value):
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        if not isinstance(value, str) or value.upper() not in allowed:
            raise ValueError("LOG_LEVEL must be CRITICAL, ERROR, WARNING, INFO, or DEBUG")
        return value.upper()

    @model_validator(mode="after")
    def validate_chunking(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        return self

settings = Settings()
if settings.database_url.startswith("sqlite:///./"):
    Path(settings.database_url.removeprefix("sqlite:///./")).parent.mkdir(parents=True, exist_ok=True)
