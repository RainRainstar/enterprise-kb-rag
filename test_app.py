import os
import secrets
import tempfile
from pathlib import Path

import pytest

_test_dir = tempfile.TemporaryDirectory()
os.environ["DB_FILE"] = str(Path(_test_dir.name) / "test.db")
os.environ["SECRET_KEY"] = secrets.token_urlsafe(36)
os.environ["ADMIN_PASSWORD"] = secrets.token_urlsafe(24)

import pandas as pd
from fastapi.testclient import TestClient
from app import app, clean_data

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_people():
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(os.environ["DB_FILE"])) as conn, conn:
        conn.execute("DELETE FROM people")
        conn.execute("DELETE FROM users WHERE username <> 'admin'")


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
    # 准备人员数据
    r = client.post("/login", data={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})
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
    r = client.post("/login", data={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})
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

def test_registration_role_is_server_managed():
    result = client.post("/register", json={"username": "new", "password": "test123", "role": "admin"})
    assert result.status_code == 422


def test_import_is_atomic():
    result = client.post("/login", data={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})
    headers = {"Authorization": "Bearer " + result.json()["access_token"]}

    def upload(csv):
        return client.post("/upload", headers=headers, files={"file": ("demo.csv", csv, "text/csv")})

    prefix = "id,name,age,city\n"
    assert upload(prefix + "1,A,25,B").status_code == 200
    assert upload(prefix + "2,C,35,D").status_code == 200
    before = client.get("/people", headers=headers).json()
    assert before["count"] == 2
    assert upload(prefix + "3,E,22,F\n1,X,31,Y").status_code == 409
    assert upload("id,name\n1,A").status_code == 422
    assert upload(prefix + "3,A,,B").status_code == 422
    assert upload(prefix + "3,A,xyz,B").status_code == 422
    assert upload(prefix + "3,A,20,B\n3,A,21,B").status_code == 422
    assert client.get("/people", headers=headers).json() == before
    assert client.get("/stats", headers=headers).status_code == 200


def test_upgrade_keeps_users_and_rotates_admin(monkeypatch):
    import app as service
    from contextlib import closing
    import sqlite3

    with closing(sqlite3.connect(service.DB_FILE)) as conn, conn:
        conn.execute("INSERT INTO users(username,hashed_password,role) VALUES('old',?,'admin')",
                     (service.hash_password("oldpass"),))
    password = secrets.token_urlsafe(24)
    monkeypatch.setattr(service, "ADMIN_PASSWORD", password)
    try:
        service.init_db()
        assert client.post("/login", data={"username": "admin", "password": password}).status_code == 200
        old = client.post("/login", data={"username": "old", "password": "oldpass"})
        assert service.get_current_user(old.json()["access_token"])["role"] == "user"
    finally:
        monkeypatch.undo()
        service.init_db()
