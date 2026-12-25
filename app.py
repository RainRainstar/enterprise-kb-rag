from contextlib import closing
import hashlib
import io
import logging
import os
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import jwt
import pandas as pd
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, Field

import rag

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
TABLE = "people"

logger = logging.getLogger("app")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    _file_handler = logging.FileHandler("app.log", encoding="utf-8")
    _file_handler.setFormatter(_fmt)
    _stream_handler = logging.StreamHandler()
    _stream_handler.setFormatter(_fmt)
    logger.addHandler(_file_handler)
    logger.addHandler(_stream_handler)

app = FastAPI(version="1.1.0", title="数据清洗与查询 API（带登录权限）")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/login")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    cost_ms = (time.time() - start) * 1000
    logger.info(
        "%s %s -> %s (%.1fms)",
        request.method,
        request.url.path,
        response.status_code,
        cost_ms,
    )
    return response


# ---------- 密码 & JWT ----------
def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${h.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$")
    except ValueError:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return secrets.compare_digest(actual, h)


def create_token(username: str, role: str) -> str:
    payload = {
        "sub": username,
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(minutes=TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


# ---------- 数据库初始化 ----------
def init_db():
    os.makedirs(os.path.dirname(DB_FILE) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            hashed_password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user'
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS people (
            id INTEGER,
            name TEXT,
            age REAL,
            city TEXT,
            age_group TEXT
        )
        """
    )
    # v1.1 只保留由环境配置管理的内置管理员，撤销旧版自注册的特权。
    conn.execute("UPDATE users SET role = 'user' WHERE username <> 'admin' AND role <> 'user'")
    row = conn.execute("SELECT hashed_password FROM users WHERE username = 'admin'").fetchone()
    if not row or not verify_password(ADMIN_PASSWORD, row[0]):
        conn.execute(
            """INSERT INTO users (username, hashed_password, role) VALUES ('admin', ?, 'admin')
               ON CONFLICT(username) DO UPDATE SET hashed_password = excluded.hashed_password""",
            (hash_password(ADMIN_PASSWORD),),
        )
    conn.execute("UPDATE users SET role = 'admin' WHERE username = 'admin'")
    conn.commit()
    conn.close()


init_db()
rag.init_kb()


# ---------- 鉴权依赖 ----------
def get_current_user(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="token 无效或已过期")
    return payload


def require_admin(user: dict = Depends(get_current_user)):
    if user.get("role") != "admin" or user.get("sub") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


# ---------- 请求模型 ----------
class RegisterIn(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    username: str = Field(min_length=1, max_length=64, pattern=r"^\S+$")
    password: str = Field(min_length=6, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChatIn(BaseModel):
    question: str
    top_k: int = 3


# ---------- 数据清洗 ----------
def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    fields = ["id", "name", "age", "city"]
    if set(df.columns) != set(fields) or df.empty:
        raise ValueError("CSV 必须包含且仅包含 id、name、age、city 四列及至少一行数据")
    df = df[fields].copy()
    for key in ("name", "city"):
        df[key] = df[key].astype("string").str.strip()
        if df[key].isna().any() or df[key].eq("").any():
            raise ValueError(f"{key} 不能为空")
    ids = df["id"].astype("string").str.strip()
    if not ids.str.fullmatch(r"[0-9]{1,19}", na=False).all():
        raise ValueError("id 应为非负整数")
    df["id"] = ids.map(int)
    if df["id"].max() > 2**63 - 1:
        raise ValueError("id 超出范围")
    age = pd.to_numeric(df["age"], errors="coerce")
    if age.isna().all() or (age.isna() & df["age"].notna()).any() or (age.dropna() < 0).any() or (age > 150).any():
        raise ValueError("年龄应为 0 到 150 的数字，且至少有一个有效年龄")
    df["age"] = age.astype(float)
    df = df.drop_duplicates().copy()
    if df["id"].duplicated().any():
        raise ValueError("同一 id 存在不同记录")
    df["age"] = df["age"].fillna(df["age"].mean())
    df["age_group"] = df["age"].apply(lambda x: "30以下" if x < 30 else "30以上")
    return df


# ---------- 接口 ----------
@app.get("/")
def home():
    return {"message": "API 运行中，去 /docs 看看"}


@app.post("/register")
def register(data: RegisterIn):
    try:
        with closing(sqlite3.connect(DB_FILE)) as conn, conn:
            conn.execute(
                "INSERT INTO users (username, hashed_password) VALUES (?, ?)",
                (data.username, hash_password(data.password)),
            )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="用户名已存在")
    logger.info("register username=%s", data.username)
    return {"message": "注册成功", "username": data.username}


@app.post("/login", response_model=TokenOut)
def login(form: OAuth2PasswordRequestForm = Depends()):
    conn = sqlite3.connect(DB_FILE)
    row = conn.execute(
        "SELECT username, hashed_password, role FROM users WHERE username = ?",
        (form.username,),
    ).fetchone()
    conn.close()
    if not row or not verify_password(form.password, row[1]):
        logger.warning("login failed username=%s", form.username)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    logger.info("login ok username=%s", row[0])
    return TokenOut(access_token=create_token(row[0], row[2]))


@app.post("/upload")
def upload_csv(
    file: UploadFile = File(...),
    user: dict = Depends(require_admin),
):
    if not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(415, "请上传 CSV 文件")
    content = file.file.read(MAX_CSV_BYTES + 1)
    if len(content) > MAX_CSV_BYTES:
        raise HTTPException(413, "CSV 超过 5 MiB")
    try:
        raw = pd.read_csv(io.BytesIO(content), dtype=str, encoding="utf-8-sig",
                          keep_default_na=False, na_values=[""])
        if not isinstance(raw.index, pd.RangeIndex):
            raise ValueError("行字段数与表头不符")
        df = clean_data(raw)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeError):
        raise HTTPException(422, "请检查 CSV 格式和 UTF-8 编码")
    except ValueError as exc:
        raise HTTPException(422, str(exc))

    with closing(sqlite3.connect(DB_FILE)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        # 老版本的表没有唯一约束，在同一写事务内检查冲突并追加。
        conn.execute("CREATE TEMP TABLE incoming (id INTEGER PRIMARY KEY, name TEXT, age REAL, city TEXT, age_group TEXT)")
        conn.executemany("INSERT INTO incoming VALUES (?, ?, ?, ?, ?)",
                         df.itertuples(index=False, name=None))
        if conn.execute("SELECT 1 FROM people JOIN incoming USING(id) LIMIT 1").fetchone():
            raise HTTPException(409, "id 与已有记录冲突，整批取消")
        conn.execute("""INSERT INTO people (id, name, age, city, age_group)
                        SELECT id, name, age, city, age_group FROM incoming""")
    logger.info("upload by=%s rows=%d", user["sub"], len(df))
    return {"rows": len(df), "columns": list(df.columns), "operator": user["sub"]}


@app.get("/people")
def get_people(user: dict = Depends(get_current_user)):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.execute(f"SELECT * FROM {TABLE}")
    rows = cur.fetchall()
    conn.close()
    return {"count": len(rows), "rows": rows}


@app.get("/stats")
def get_stats(user: dict = Depends(get_current_user)):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.execute(
        f"SELECT city, COUNT(*) AS n, AVG(age) AS avg_age FROM {TABLE} GROUP BY city"
    )
    rows = cur.fetchall()
    conn.close()
    return {"rows": rows}


@app.post("/knowledge/upload")
async def upload_knowledge(
    file: UploadFile = File(...),
    user: dict = Depends(require_admin),
):
    content = await file.read()
    name = file.filename or "unknown"
    if name.lower().endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    else:
        text = content.decode("utf-8", errors="ignore")

    chunks = rag.add_document(name, text)
    logger.info("knowledge upload by=%s doc=%s chunks=%d", user["sub"], name, chunks)
    return {"doc": name, "chunks": chunks}


@app.post("/chat")
def chat(body: ChatIn, user: dict = Depends(get_current_user)):
    result = rag.answer_question(body.question, body.top_k)
    logger.info("chat by=%s q=%s", user["sub"], body.question[:50])
    return result


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
