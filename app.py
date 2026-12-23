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
from pydantic import BaseModel

import rag

SECRET_KEY = "dev-secret-change-me-in-production"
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

app = FastAPI(title="数据清洗与查询 API（带登录权限）")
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
    return (
        hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
        == h
    )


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
    row = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()
    if not row:
        conn.execute(
            "INSERT INTO users (username, hashed_password, role) VALUES (?, ?, ?)",
            ("admin", hash_password("admin123"), "admin"),
        )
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
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return user


# ---------- 请求模型 ----------
class RegisterIn(BaseModel):
    username: str
    password: str
    role: str = "user"


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class ChatIn(BaseModel):
    question: str
    top_k: int = 3


# ---------- 数据清洗 ----------
def clean_data(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df = df.drop_duplicates()
    if "age" in df.columns:
        df["age"] = pd.to_numeric(df["age"], errors="coerce")
        df["age"] = df["age"].fillna(df["age"].mean())
        df["age_group"] = df["age"].apply(lambda x: "30以下" if x < 30 else "30以上")
    return df


# ---------- 接口 ----------
@app.get("/")
def home():
    return {"message": "API 运行中，去 /docs 看看"}


@app.post("/register")
def register(data: RegisterIn):
    conn = sqlite3.connect(DB_FILE)
    exists = conn.execute(
        "SELECT id FROM users WHERE username = ?", (data.username,)
    ).fetchone()
    if exists:
        conn.close()
        raise HTTPException(status_code=400, detail="用户名已存在")
    conn.execute(
        "INSERT INTO users (username, hashed_password, role) VALUES (?, ?, ?)",
        (data.username, hash_password(data.password), data.role),
    )
    conn.commit()
    conn.close()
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
async def upload_csv(
    file: UploadFile = File(...),
    user: dict = Depends(require_admin),
):
    content = await file.read()
    df = pd.read_csv(io.BytesIO(content))
    df = clean_data(df)
    conn = sqlite3.connect(DB_FILE)
    df.to_sql(TABLE, conn, if_exists="replace", index=False)
    conn.close()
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
