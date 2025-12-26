import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://esg:esgpass@postgres:5432/esgdb")
MINIO_ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
MINIO_ACCESS_KEY = os.getenv("MINIO_ACCESS_KEY", "minio")
MINIO_SECRET_KEY = os.getenv("MINIO_SECRET_KEY", "minio123")
MINIO_BUCKET = os.getenv("MINIO_BUCKET", "uploads")
REDIS_URL = os.getenv("REDIS_URL", "redis://default:@redis:6379/0")

REQUIRED_COLUMNS_ENV = os.getenv("REQUIRED_COLUMNS")
MAX_FILE_SIZE_MB = float(os.getenv("MAX_FILE_SIZE_MB", "10"))
ALLOWED_MIME_TYPES_ENV = os.getenv("ALLOWED_MIME_TYPES")

API_TOKEN = os.getenv("API_TOKEN")

# rate limit dla presign
PRESIGN_RATE_LIMIT = int(os.getenv("PRESIGN_RATE_LIMIT", "30"))
PRESIGN_RATE_WINDOW_SEC = int(os.getenv("PRESIGN_RATE_WINDOW_SEC", "300"))

# ustawienia presign
PRESIGN_DEFAULT_EXPIRES = int(os.getenv("PRESIGN_DEFAULT_EXPIRES", "300"))
PRESIGN_MAX_EXPIRES = int(os.getenv("PRESIGN_MAX_EXPIRES", "1800"))
# lista CIDR lub pojedynczych IP, rozdzielana przecinkami, np. "10.0.0.0/8,192.168.1.10"
PRESIGN_IP_WHITELIST = os.getenv("PRESIGN_IP_WHITELIST", "")