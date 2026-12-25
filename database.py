import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import settings


@contextmanager
def connection():
    """每次操作单独连接，异常回滚，正常提交，最后释放文件句柄。"""
    Path(settings.DB_FILE).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(settings.DB_FILE)) as conn, conn:
        yield conn
