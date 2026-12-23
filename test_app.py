import os

# 测试用独立数据库，必须在 import app 之前设置
os.environ["DB_FILE"] = "data/test_people.db"
if os.path.exists("data/test_people.db"):
    os.remove("data/test_people.db")

import pandas as pd
from fastapi.testclient import TestClient
from app import app, clean_data

client = TestClient(app)


def test_clean_data_fillna_and_dedupe():
    df = pd.DataFrame(
        {
            "id": [1, 1, 2],
            "name": ["Alice", "Alice", "Jack"],
            "age": [20.0, 20.0, None],
            "city": ["NanJing", "NanJing", "ShangHai"],
        }
    )
    out = clean_data(df)
    assert len(out) == 2
    assert out["age"].isna().sum() == 0


def test_clean_data_age_group():
    df = pd.DataFrame(
        {"id": [1, 2], "name": ["A", "B"], "age": [20, 40], "city": ["x", "y"]}
    )
    out = clean_data(df)
    assert list(out["age_group"]) == ["30以下", "30以上"]


def test_people_requires_login():
    r = client.get("/people")
    assert r.status_code == 401


def test_register_login_and_role():
    # 先让管理员上传一次，确保 people 表存在
    r = client.post("/login", data={"username": "admin", "password": "admin123"})
    admin_token = r.json()["access_token"]
    with open("samples/people.csv", "rb") as f:
        client.post(
            "/upload",
            headers={"Authorization": f"Bearer {admin_token}"},
            files={"file": ("people.csv", f, "text/csv")},
        )

    r = client.post("/register", json={"username": "tester", "password": "test123"})
    assert r.status_code == 200
    r = client.post("/login", data={"username": "tester", "password": "test123"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    r = client.get("/people", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    with open("samples/people.csv", "rb") as f:
        r = client.post(
            "/upload",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("people.csv", f, "text/csv")},
        )
    assert r.status_code == 403


def test_admin_can_upload():
    r = client.post("/login", data={"username": "admin", "password": "admin123"})
    assert r.status_code == 200
    token = r.json()["access_token"]
    with open("samples/people.csv", "rb") as f:
        r = client.post(
            "/upload",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": ("people.csv", f, "text/csv")},
        )
    assert r.status_code == 200
    assert r.json()["rows"] == 3
