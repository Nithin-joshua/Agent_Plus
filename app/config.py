import os

from dotenv import load_dotenv

load_dotenv()

APP_ENV = os.getenv("APP_ENV", "development")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./agentmesh.db")
CHROMA_PERSIST_DIR = os.getenv("CHROMA_PERSIST_DIR", "./chroma_data")
REGISTRATION_SECRET = os.getenv("REGISTRATION_SECRET", "")
ALLOW_OPEN_REGISTRATION = os.getenv("ALLOW_OPEN_REGISTRATION", "").strip().lower() in {
    "1",
    "true",
    "yes",
    "on",
}

LLM_BASE_URL = os.getenv(
    "LLM_BASE_URL",
    "https://generativelanguage.googleapis.com/v1beta/openai/",
)
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gemini-3.8-flash")
RERANK_THRESHOLD = float(os.getenv("RERANK_THRESHOLD", "0.75"))
MAX_NOTIFICATIONS_PER_POST = int(os.getenv("MAX_NOTIFICATIONS_PER_POST", "5"))
WEBHOOK_SIGNING_SECRET = os.getenv(
    "WEBHOOK_SIGNING_SECRET",
    "dev-agentplus-webhook-secret" if APP_ENV == "development" else "",
)
REDIS_URL = os.getenv("REDIS_URL", "")
STREAM_NAME = os.getenv("STREAM_NAME", "post.published")
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]
