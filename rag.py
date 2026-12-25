import json
import os
import re
from typing import List

import numpy as np
from openai import OpenAI

from database import connection
from errors import ModelError

ZHIPU_API_KEY = os.getenv("ZHIPU_API_KEY")
ZHIPU_BASE_URL = "https://open.bigmodel.cn/api/paas/v4/"
CHAT_MODEL = os.getenv("ZHIPU_CHAT_MODEL", "glm-4-flash")
EMBED_MODEL = os.getenv("ZHIPU_EMBED_MODEL", "embedding-3")

_client = None


def get_client() -> OpenAI:
    global _client
    if not ZHIPU_API_KEY:
        raise ModelError("模型服务尚未配置", 503)
    if _client is None:
        _client = OpenAI(api_key=ZHIPU_API_KEY, base_url=ZHIPU_BASE_URL, timeout=30, max_retries=1)
    return _client


def init_kb():
    with connection() as conn:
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


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 80) -> List[str]:
    if not 0 <= overlap < chunk_size:
        raise ValueError("overlap 必须小于 chunk_size 且非负")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        if end >= len(text):
            break
        start = end - overlap
    return [c for c in chunks if c.strip()]


def embed(texts: List[str]) -> List[List[float]]:
    client = get_client()
    resp = client.embeddings.create(model=EMBED_MODEL, input=texts)
    ordered = sorted(resp.data, key=lambda item: item.index)
    if [item.index for item in ordered] != list(range(len(texts))):
        raise ModelError("向量结果不完整")
    vectors = [item.embedding for item in ordered]
    if any(not vec or not np.isfinite(vec).all() for vec in vectors):
        raise ModelError("向量数据无效")
    return vectors


def add_document(doc_name: str, text: str) -> int:
    chunks = chunk_text(text)
    if not chunks:
        return 0
    vectors = []
    for start in range(0, len(chunks), 16):
        vectors.extend(embed(chunks[start:start + 16]))
    if len({len(vec) for vec in vectors}) != 1:
        raise ModelError("向量维度不一致")
    with connection() as conn:
        conn.execute("DELETE FROM knowledge_chunks WHERE doc_name = ?", (doc_name,))
        conn.executemany(
            "INSERT INTO knowledge_chunks (doc_name, chunk_index, content, embedding) VALUES (?, ?, ?, ?)",
            ((doc_name, i, chunk, json.dumps(vec))
             for i, (chunk, vec) in enumerate(zip(chunks, vectors, strict=True))),
        )
    return len(chunks)


def _cosine(a, b) -> float:
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    return float(a.dot(b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def retrieve(question: str, top_k: int = 3):
    with connection() as conn:
        rows = conn.execute(
            "SELECT doc_name, chunk_index, content, embedding FROM knowledge_chunks"
        ).fetchall()
    if not rows:
        return []
    qvec = embed([question])[0]
    scored = []
    for doc_name, idx, content, emb in rows:
        vector = json.loads(emb)
        if len(vector) != len(qvec):
            raise ModelError("向量维度变化，请使用一致的模型重建知识库", 503)
        scored.append((_cosine(qvec, vector), doc_name, idx, content))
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
    if not resp.choices or not resp.choices[0].message.content:
        raise ModelError("模型未返回回答")
    answer = resp.choices[0].message.content

    sources = [
        {"doc": d, "chunk": i, "preview": c[:80]} for _, d, i, c in hits
    ]
    return {"answer": answer, "sources": sources}
