import hashlib
import logging
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, ConfigDict, Field

import settings
from database import connection
from settings import SECRET_KEY, ALGORITHM, TOKEN_EXPIRE_MINUTES

router = APIRouter()
logger = logging.getLogger("app")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/login")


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



def init_db():
    with connection() as conn:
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
        if not row or not verify_password(settings.ADMIN_PASSWORD, row[0]):
            conn.execute(
                """INSERT INTO users (username, hashed_password, role) VALUES ('admin', ?, 'admin')
                   ON CONFLICT(username) DO UPDATE SET hashed_password = excluded.hashed_password""",
                (hash_password(settings.ADMIN_PASSWORD),),
            )
        conn.execute("UPDATE users SET role = 'admin' WHERE username = 'admin'")


def get_current_user(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(
            token, SECRET_KEY, algorithms=[ALGORITHM],
            options={"require": ["sub", "exp", "role"]},
        )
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


@router.post("/register")
def register(data: RegisterIn):
    try:
        with connection() as conn:
            conn.execute(
                "INSERT INTO users (username, hashed_password) VALUES (?, ?)",
                (data.username, hash_password(data.password)),
            )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="用户名已存在")
    logger.info("register username=%s", data.username)
    return {"message": "注册成功", "username": data.username}


@router.post("/login", response_model=TokenOut)
def login(form: OAuth2PasswordRequestForm = Depends()):
    with connection() as conn:
        row = conn.execute(
            "SELECT username, hashed_password, role FROM users WHERE username = ?",
            (form.username,),
        ).fetchone()
    if not row or not verify_password(form.password, row[1]):
        logger.warning("login failed username=%s", form.username)
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    logger.info("login ok username=%s", row[0])
    return TokenOut(access_token=create_token(row[0], row[2]))
