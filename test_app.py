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

@pytest.fixture(scope="module", autouse=True)
def client():
    with TestClient(app) as api:
        yield api


@pytest.fixture(autouse=True)
def clear_people():
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(os.environ["DB_FILE"])) as conn, conn:
        conn.execute("DELETE FROM knowledge_chunks")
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


def test_web_home_and_static_files(client):
    assert "message" in client.get("/").json()
    home = client.get("/", headers={"Accept": "text/html"})
    assert home.headers["vary"] == "Accept"
    assert "知序" in home.text
    for path in ("/assets/style.css", "/assets/ui.js"):
        assert path in home.text
        assert client.get(path).status_code == 200
    assert client.get("/assets/.env").status_code == 404


def test_current_profile(client, admin):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=admin).json() == {"username": "admin", "role": "admin"}


def test_people_requires_login(client):
    r = client.get("/people")
    assert r.status_code == 401


def test_register_login_and_role(client):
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


def test_admin_can_upload(client):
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

def test_registration_role_is_server_managed(client):
    result = client.post("/register", json={"username": "new", "password": "test123", "role": "admin"})
    assert result.status_code == 422


def test_import_is_atomic(client):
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


def test_upgrade_keeps_users_and_rotates_admin(monkeypatch, client):
    import auth as service
    import settings
    from contextlib import closing
    import sqlite3

    with closing(sqlite3.connect(settings.DB_FILE)) as conn, conn:
        conn.execute("INSERT INTO users(username,hashed_password,role) VALUES('old',?,'admin')",
                     (service.hash_password("oldpass"),))
    password = secrets.token_urlsafe(24)
    monkeypatch.setattr(settings, "ADMIN_PASSWORD", password)
    try:
        service.init_db()
        assert client.post("/login", data={"username": "admin", "password": password}).status_code == 200
        old = client.post("/login", data={"username": "old", "password": "oldpass"})
        assert service.get_current_user(old.json()["access_token"])["role"] == "user"
    finally:
        monkeypatch.undo()
        service.init_db()

@pytest.fixture
def admin(client):
    response = client.post("/login", data={"username": "admin", "password": os.environ["ADMIN_PASSWORD"]})
    return {"Authorization": "Bearer " + response.json()["access_token"]}


@pytest.mark.parametrize("size, lengths", [(0, []), (400, [400]), (401, [400, 81]), (720, [400, 400])])
def test_chunk_boundary(size, lengths):
    import rag
    assert list(map(len, rag.chunk_text("a" * size))) == lengths
    with pytest.raises(ValueError):
        rag.chunk_text("a", 10, 10)


@pytest.mark.parametrize("question,k", [("  ", 3), ("test", 0), ("test", 11)])
def test_chat_bounds(client, admin, question, k):
    assert client.post("/chat", headers=admin, json={"question": question, "top_k": k}).status_code == 422


@pytest.mark.parametrize("name,data,status", [
    ("demo.exe", b"text", 415), ("demo.pdf", b"broken", 422),
    ("demo.md", b"  ", 422), ("demo.txt", b"\xff", 422),
])
def test_bad_documents(client, admin, name, data, status):
    result = client.post("/knowledge/upload", headers=admin, files={"file": (name, data)})
    assert result.status_code == status


def test_validation_redacts_password(client):
    result = client.post("/register", json={"username": "test", "password": "xyz12"})
    assert result.status_code == 422
    assert "xyz12" not in result.text


def test_offline_chat_and_failed_replacement(client, admin, monkeypatch):
    from types import SimpleNamespace as Obj
    from unittest.mock import Mock
    import httpx
    import openai
    import rag

    fake = Mock()
    monkeypatch.setattr(rag, "get_client", lambda: fake)
    fake.embeddings.create.return_value = Obj(data=[Obj(index=0, embedding=[1, 0])])
    fake.chat.completions.create.return_value = Obj(choices=[Obj(message=Obj(content="ok"))])

    def ask():
        return client.post("/chat", headers=admin, json={"question": "demo"})

    def upload(text):
        return client.post("/knowledge/upload", headers=admin, files={"file": ("demo.txt", text)})

    assert ask().json()["sources"] == []
    fake.embeddings.create.assert_not_called()
    assert upload("first").json()["chunks"] == 1
    assert upload("a" * 401).status_code == 502
    result = ask().json()
    assert result["answer"] == "ok"
    assert result["sources"][0]["preview"] == "first"
    fake.chat.completions.create.side_effect = openai.APITimeoutError(request=httpx.Request("POST", "https://example.org"))
    assert ask().status_code == 504


def test_replace_rolls_back_after_delete(monkeypatch):
    import sqlite3
    import rag
    from database import connection

    monkeypatch.setattr(rag, "embed", lambda texts: [[1, 0] for _ in texts])
    rag.add_document("keep.txt", "original")
    with connection() as conn:
        conn.execute("""CREATE TRIGGER reject_second BEFORE INSERT ON knowledge_chunks
                        WHEN NEW.chunk_index = 1 BEGIN SELECT RAISE(ABORT, 'test failure'); END""")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            rag.add_document("keep.txt", "b" * 401)
        with connection() as conn:
            assert conn.execute("SELECT content FROM knowledge_chunks").fetchall() == [("original",)]
    finally:
        with connection() as conn:
            conn.execute("DROP TRIGGER reject_second")


def test_upload_limit(client, admin, monkeypatch):
    import knowledge

    monkeypatch.setattr(knowledge, "MAX_DOCUMENT_BYTES", 5)
    result = client.post("/knowledge/upload", headers=admin, files={"file": ("demo.txt", b"123456")})
    assert result.status_code == 413


def test_database_failure_is_sanitized(client, admin, monkeypatch):
    import sqlite3
    import rag

    def fail(*args):
        raise sqlite3.OperationalError("private details")

    monkeypatch.setattr(rag, "answer_question", fail)
    result = client.post("/chat", headers=admin, json={"question": "demo"})
    assert result.status_code == 500
    assert "private details" not in result.text
