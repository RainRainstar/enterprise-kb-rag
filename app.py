import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

import auth
import knowledge
import people
import rag
from errors import install_handlers
from people import clean_data as clean_data  # 保留早期练习的导入方式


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


@asynccontextmanager
async def lifespan(app: FastAPI):
    auth.init_db()
    rag.init_kb()
    yield


app = FastAPI(version="1.2.0", title="数据清洗与查询 API（带登录权限）", lifespan=lifespan)
install_handlers(app)
app.include_router(auth.router)
app.include_router(people.router)
app.include_router(knowledge.router)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    cost_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "%s %s -> %s (%.1fms)",
        request.method,
        request.url.path,
        response.status_code,
        cost_ms,
    )
    return response


@app.get("/")
def home():
    return {"message": "API 运行中，去 /docs 看看"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="127.0.0.1", port=8000, reload=True)
