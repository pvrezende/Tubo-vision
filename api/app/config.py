import os
from dotenv import load_dotenv

load_dotenv()

def getenv(name: str, default: str | None = None) -> str:
    v = os.getenv(name)
    return v if v is not None and v != "" else (default or "")

DB_HOST = getenv("DB_HOST", "localhost")
DB_PORT = int(getenv("DB_PORT", "3306"))
DB_USER = getenv("DB_USER", "capilar")
DB_PASSWORD = getenv("DB_PASSWORD", "capilar123")
DB_NAME = getenv("DB_NAME", "capilar_inspecao")
DB_DIALECT = getenv("DB_DIALECT", "mysql").lower()
DB_ECHO = getenv("DB_ECHO", "false").lower() == "true"

TIMEZONE = getenv("TIMEZONE", "America/Manaus")
STATIC_DASHBOARD_PATH = getenv("STATIC_DASHBOARD_PATH", "../dashboard")
EVIDENCE_BASE_PATH = getenv("EVIDENCE_BASE_PATH", "./evidencias")

BACKEND_MIDDLEWARE_URL = getenv("BACKEND_MIDDLEWARE_URL", "")
