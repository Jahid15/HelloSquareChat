"""Application settings, read from environment variables or backend/.env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # Database: SQLite for quick local runs, PostgreSQL in Docker / production.
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'shop.db').as_posix()}"

    # Knowledge base and indexes
    data_dir: Path = REPO_DIR / "data"
    index_dir: Path = REPO_DIR / "data" / "index"
    uploads_dir: Path = REPO_DIR / "data" / "uploads"

    # Models
    clip_model: str = "ViT-B-32"
    clip_pretrained: str = "laion2b_s34b_b79k"
    text_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    # "torch" loads the full models (local PC). "onnx" loads small int8 models (1 GB server).
    embed_backend: str = "torch"

    # Claude
    anthropic_api_key: str | None = None
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"  # chat replies: low effort keeps them fast and cheap
    claude_fallbacks: bool = True
    history_messages: int = 12
    # "mock" answers without calling Claude: for load tests and offline demos.
    llm_mode: str = "claude"

    # Retrieval thresholds
    image_match_threshold: float = 0.80  # cosine similarity to call an image a confident match
    text_top_k: int = 4

    # Meta (Messenger + WhatsApp Cloud API)
    meta_verify_token: str = "change-me-verify-token"
    meta_app_secret: str | None = None
    messenger_page_token: str | None = None
    whatsapp_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    graph_api_version: str = "v23.0"

    # Dashboard auth (simple shared password for the demo)
    admin_password: str = "admin123"
    cors_origins: str = "http://localhost:5173,http://localhost:8080"


@lru_cache
def get_settings() -> Settings:
    return Settings()
