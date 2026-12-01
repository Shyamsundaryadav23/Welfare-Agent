import os
from functools import lru_cache

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore", populate_by_name=True)

    environment: str = "development"
    database_url: str = "postgresql+psycopg://welfare:change-me@localhost:5432/welfare"
    secret_key: str = ""  # REQUIRED; no usable default on purpose
    access_token_expire_minutes: int = 60
    jwt_algorithm: str = "HS256"
    cors_origins: str = "http://localhost:5173"
    demo_mode: bool = False

    # --- LLM. Entirely optional: the app works without it (deterministic paths + structured submission).
    # LLM_PROVIDER: ollama | openai_compatible | disabled.  Legacy OLLAMA_ENABLED=true still selects `ollama`.
    llm_provider: str = "disabled"
    llm_model: str | None = None                       # falls back to OLLAMA_MODEL
    llm_api_key: SecretStr | None = None               # hosted providers only; backend-only, never serialised to clients
    llm_base_url: str | None = None                    # OpenAI-compatible endpoint, e.g. https://host/v1
    llm_timeout_seconds: float | None = None           # falls back to OLLAMA_TIMEOUT_SECONDS
    llm_max_output_tokens: int = 300
    llm_context_tokens: int = 2048
    llm_temperature: float = 0.2
    llm_enable_history: bool = True                    # False => no conversation is persisted
    llm_max_retries: int = 2                           # bounded retries for transient provider failures
    llm_max_concurrency: int = 1                       # simultaneous generations per process (small local hardware)
    llm_history_turns: int = 4                         # recent messages sent to the model as context

    # Local Ollama endpoint. `OLLAMA_URL` is the documented name; `OLLAMA_BASE_URL` is accepted for backwards compatibility.
    ollama_enabled: bool = False
    ollama_base_url: str = Field(default="http://localhost:11434", validation_alias=AliasChoices("ollama_url", "ollama_base_url"))
    ollama_model: str = "qwen3:1.7b"
    ollama_timeout_seconds: float = 30.0

    # --- Citizen chat limits
    chat_max_message_chars: int = 1000
    chat_rate_limit_per_minute: int = 20               # per user; 0 disables
    chat_max_conversation_messages: int = 200

    # --- Retrieval. `hashing` is an offline lexical embedder (no downloads); see documents/STAGE3_AGENTS_RAG.md.
    embedding_backend: str = "hashing"  # hashing | sentence-transformers | ollama
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    ollama_embedding_model: str = "all-minilm"  # 384-dimensional; must match embedding_dim
    embedding_dim: int = 384            # must match the document_chunks.embedding_vec column (vector(384))
    rag_min_score: float = 0.12         # cosine cut-off for NEURAL embedders (the lexical `hashing` backend uses an exact-term gate instead)

    @field_validator("secret_key")
    @classmethod
    def _secret_required(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError(
                "SECRET_KEY must be set to a random string of at least 32 characters "
                "(generate with: python -c \"import secrets; print(secrets.token_urlsafe(48))\")"
            )
        return v

    @property
    def effective_llm_provider(self) -> str:
        p = (self.llm_provider or "disabled").strip().lower()
        return "ollama" if p == "disabled" and self.ollama_enabled else p

    @property
    def effective_llm_model(self) -> str:
        return (self.llm_model or self.ollama_model).strip()

    @property
    def effective_llm_timeout(self) -> float:
        return self.llm_timeout_seconds if self.llm_timeout_seconds is not None else self.ollama_timeout_seconds

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    # Tests set ENVIRONMENT=test in tests/conftest.py. Do not let a developer's
    # local .env silently override test defaults (for example LLM_TEMPERATURE=0),
    # while still honoring explicit process environment variables set by tests.
    if os.getenv("ENVIRONMENT", "").strip().lower() == "test":
        return Settings(_env_file=None)
    return Settings()
