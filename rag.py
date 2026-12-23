import json
import os
import re
import sqlite3
from typing import List

import numpy as np
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

DB_FILE = os.getenv("DB_FILE", "data/people.db")
ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY")
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
CHAT_MODEL = os.getenv("ZHIPU_CHAT_MODEL", "glm-4-flash")
EMBED_MODEL = os.getenv("ZHIPU_EMBED_MODEL", "embedding-3")

_client = None


def get_client() -> OpenAI:
    global _client
    if not ZHIPU_API_KEY:
        raise RuntimeError("请先在 .env 里设置 ZHIPU_API_KEY（智谱开放平台的 API Key）")
    if _client is None:
        _client = OpenAI(api_key=ZHIPU_API_KEY, base_url=ZHIPU_BASE_URL)
    return _client


def init_kb():
    os.makedirs(os.path.dirname(DB_FILE) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS knowledge_chunks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_name TEXT NOT NULL,
            chunk_index INTEGER NOT NULL,
            content TEXT NOT NULL,
            embedding TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()
    conn.close()


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 80) -> List[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start = end - overlap
        if start >= len(text):
            break
    return [c for c in chunks if c.strip()]


def embed(texts: List[str]) -> List[List[float]]:
    client = get_client()
    resp = client.embeddings.create(model=EMBED_MODEL, input=texts)
    return [d.embedding for d in resp.data]


def add_document(doc_name: str, text: str) -> int:
    init_kb()
    chunks = chunk_text(text)
    if not chunks:
        return 0
    vectors = embed(chunks)
    conn = sqlite3.connect(DB_FILE)
    # 同一个文档重新上传时，先删掉旧的块，避免重复
    conn.execute("DELETE FROM knowledge_chunks WHERE doc_name = ?", (doc_name,))
    for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
        conn.execute(
            "INSERT INTO knowledge_chunks (doc_name, chunk_index, content, embedding) VALUES (?, ?, ?, ?)",
            (doc_name, i, chunk, json.dumps(vec)),
        )
    conn.commit()
    conn.close()
    return len(chunks)


def _cosine(a, b) -> float:
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    return float(a.dot(b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def retrieve(question: str, top_k: int = 3):
    init_kb()
    qvec = embed([question])[0]
    conn = sqlite3.connect(DB_FILE)
    rows = conn.execute(
        "SELECT doc_name, chunk_index, content, embedding FROM knowledge_chunks"
    ).fetchall()
    conn.close()
    scored = []
    for doc_name, idx, content, emb in rows:
        scored.append((_cosine(qvec, json.loads(emb)), doc_name, idx, content))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:top_k]


def answer_question(question: str, top_k: int = 3):
    hits = retrieve(question, top_k)
    if not hits:
        return {"answer": "知识库里还没有内容，请先上传文档。", "sources": []}

    context = "\n\n".join(f"[{d} 第{i}块] {c}" for _, d, i, c in hits)
    prompt = f"""你是企业知识库助手。请只根据下面提供的资料回答用户的问题；如果资料里没有答案，就诚实地说"资料中没有相关内容"。

资料：
{context}

问题：{question}"""

    client = get_client()
    resp = client.chat.completions.create(
        model=CHAT_MODEL,
        messages=[
            {"role": "system", "content": "你是严谨的企业知识库助手，回答简洁准确，尽量引用资料。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.2,
    )
    answer = resp.choices[0].message.content

    sources = [
        {"doc": d, "chunk": i, "preview": c[:80]} for _, d, i, c in hits
    ]
    return {"answer": answer, "sources": sources}
