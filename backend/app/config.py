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
    # Optional Admin API key (sk-ant-admin...): lets the Usage page show Anthropic's own cost report.
    anthropic_admin_key: str | None = None
    openrouter_api_key: str = ""      # OpenRouter: one key for many models (GPT, Gemini, DeepSeek, Qwen...)
    claude_model: str = "claude-opus-5-5"
    claude_effort: str = "low"  # chat replies: low effort keeps them fast and cheap
    claude_fallbacks: bool = True
    history_messages: int = 12
    # Customers often send several short messages in a row. The bot waits this long after the
    # last one and answers them together, but never longer than the max after the first one.
    reply_quiet_seconds: float = 4.0
    reply_max_wait_seconds: float = 15.0
    # replies written at the same time across all customers (others queue, first come first served).
    # Keeps a 1 GB server and the AI rate limit safe when many customers write at once.
    max_parallel_replies: int = 6
    # "mock" answers without calling Claude: for load tests and offline demos.
    llm_mode: str = "claude"

    # Knowledge-base builder
    advisor_model: str = "claude-opus-5-5"   # the "experienced shop owner" reviewer: quality matters, few calls
    advisor_effort: str = "medium"
    advisor_web_search: bool = True          # let the advisor look up current Bangladeshi market practice
    media_model: str | None = None           # labels photos and cleans transcripts; default = claude_model
    media_ai: bool = True                    # False: only local checks (no Claude calls) for uploads
    # Speech-to-text for uploaded videos / voice notes. Default: the local Bengali Whisper script if present.
    transcribe_script: str | None = None
    ffmpeg: str = "ffmpeg"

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
    # False: open demo, the dashboard needs no password (anyone with the URL can use it)
    admin_login: bool = True
    cors_origins: str = "http://localhost:5173,http://localhost:8080"


@lru_cache
def get_settings() -> Settings:
    return Settings()
