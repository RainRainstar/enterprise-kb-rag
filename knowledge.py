import io
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PyPdfError

import rag
from auth import get_current_user, require_admin
from settings import MAX_DOCUMENT_BYTES

router = APIRouter()


class ChatIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=3, ge=1, le=10)


def extract_text(file: UploadFile) -> str:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in {".txt", ".md", ".pdf"}:
        raise HTTPException(415, "仅支持 TXT、Markdown 和 PDF")
    content = file.file.read(MAX_DOCUMENT_BYTES + 1)
    if len(content) > MAX_DOCUMENT_BYTES:
        raise HTTPException(413, "文档超过 10 MiB")
    try:
        if suffix == ".pdf":
            reader = PdfReader(io.BytesIO(content))
            if reader.is_encrypted:
                raise HTTPException(422, "请先解密 PDF")
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
        else:
            text = content.decode("utf-8-sig")
    except (PyPdfError, ValueError, OSError):
        raise HTTPException(422, "文件解析失败，请检查 PDF 或 UTF-8 编码")
    if not text.strip():
        raise HTTPException(422, "文件内没有可提取的文字")
    return text


@router.post("/knowledge/upload")
def upload_knowledge(file: UploadFile = File(...), user: dict = Depends(require_admin)):
    text = extract_text(file)
    chunks = rag.add_document(file.filename, text)
    return {"doc": file.filename, "chunks": chunks}


@router.post("/chat")
def chat(body: ChatIn, user: dict = Depends(get_current_user)):
    return rag.answer_question(body.question, body.top_k)
