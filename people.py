import io
import logging

import pandas as pd
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from auth import get_current_user, require_admin
from database import connection
from settings import MAX_CSV_BYTES

logger = logging.getLogger("app")
router = APIRouter()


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


@router.post("/upload")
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

    with connection() as conn:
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


@router.get("/people")
def get_people(user: dict = Depends(get_current_user)):
    with connection() as conn:
        rows = conn.execute("SELECT * FROM people").fetchall()
    return {"count": len(rows), "rows": rows}


@router.get("/stats")
def get_stats(user: dict = Depends(get_current_user)):
    with connection() as conn:
        rows = conn.execute(
            "SELECT city, COUNT(*) AS n, AVG(age) AS avg_age FROM people GROUP BY city"
        ).fetchall()
    return {"rows": rows}
