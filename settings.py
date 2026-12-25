import os

from dotenv import load_dotenv

load_dotenv()


def required_setting(name: str, minimum: int) -> str:
    value = os.getenv(name, "")
    if len(value.strip()) < minimum:
        raise RuntimeError(f"请配置 {name}，至少 {minimum} 个字符")
    return value


SECRET_KEY = required_setting("SECRET_KEY", 32)
ADMIN_PASSWORD = required_setting("ADMIN_PASSWORD", 12)
MAX_CSV_BYTES = 5 * 1024 * 1024
ALGORITHM = "HS256"
TOKEN_EXPIRE_MINUTES = 120
DB_FILE = os.getenv("DB_FILE", "data/people.db")
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
