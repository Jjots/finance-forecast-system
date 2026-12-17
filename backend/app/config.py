import os

MAIN_DSN = os.getenv("MAIN_DSN", "postgresql+asyncpg://ffs:ffs@localhost:5432/ffs_main")
DWH_DSN = os.getenv("DWH_DSN", "postgresql+asyncpg://ffs:ffs@localhost:5432/ffs_dwh")
ML_URL = os.getenv("ML_URL", "http://localhost:8001")
JWT_SECRET = os.getenv("JWT_SECRET", "")
SERVICE_TOKEN = os.getenv("SERVICE_TOKEN", "")
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@ffs.local")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
SCHEDULER_EMAIL = os.getenv("SCHEDULER_EMAIL", "scheduler@ffs.local")
SCHEDULER_PASSWORD = os.getenv("SCHEDULER_PASSWORD", "")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "true") == "true"
MAPE_LIMIT = 15.0
DATA_MODE = os.getenv("DATA_MODE", "demo")
if DATA_MODE not in ("demo", "live"):
    raise RuntimeError("DATA_MODE must be demo or live")
IS_LIVE = DATA_MODE == "live"
FINANCIAL_VIEW = "live_yearly_financial" if IS_LIVE else "demo_monthly_financial"
MODEL_STEP = "year" if IS_LIVE else "month"

if len(JWT_SECRET) < 32:
    raise RuntimeError("JWT_SECRET must be at least 32 characters")
