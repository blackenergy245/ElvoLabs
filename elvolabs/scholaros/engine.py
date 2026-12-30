"""Shared lazy-loaded embeddings, LLM, and user-isolated Chroma vector stores (SyllabusDB, ExamDB, ResearchDB)."""
from __future__ import annotations

import hashlib
import logging
import os
import threading
from pathlib import Path
from typing import Any

from langchain_community.document_loaders import PyPDFLoader
from langchain_community.vectorstores import Chroma
from langchain_text_splitters import RecursiveCharacterTextSplitter

from elvolabs.config import (
    EMBEDDING_MODEL,
    GROQ_API_KEY,
    SCHOLAROS_GROQ_MODEL,
    SCHOLAR_VECTOR_DIR,
)

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_embeddings = None
_llm = None

DOC_TYPE_TO_DB = {
    "syllabus": "SyllabusDB",
    "exam": "ExamDB",
    "research": "ResearchDB",
}


def get_embeddings():
    """Singleton lazy loader for sentence-transformers/all-MiniLM-L6-v2."""
    global _embeddings
    if _embeddings is None:
        with _lock:
            if _embeddings is None:
                from langchain_huggingface import HuggingFaceEmbeddings
                logger.info("Loading ScholarOS embedding model: %s", EMBEDDING_MODEL)
                _embeddings = HuggingFaceEmbeddings(model_name=EMBEDDING_MODEL)
    return _embeddings


def get_scholar_llm():
    """Singleton lazy loader for Groq ChatGroq model matching existing ScholarOS agents."""
    global _llm
    key = os.getenv("GROQ_API_KEY", GROQ_API_KEY).strip()
    if not key:
        raise RuntimeError(
            "GROQ_API_KEY is not configured. Set GROQ_API_KEY in your environment variables to run ScholarOS agents."
        )
    if _llm is None:
        with _lock:
            if _llm is None:
                from langchain_groq import ChatGroq
                model_name = os.getenv("SCHOLAROS_GROQ_MODEL", SCHOLAROS_GROQ_MODEL).strip() or "openai/gpt-oss-20b"
                _llm = ChatGroq(api_key=key, model=model_name, temperature=0.1, max_retries=2)
    return _llm


def _collection_dir(user_id: int, db_name: str) -> Path:
    path = SCHOLAR_VECTOR_DIR / f"user_{user_id}" / db_name
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_vector_store(user_id: int, db_name: str) -> Chroma:
    """User-isolated Chroma vector store for SyllabusDB, ExamDB, or ResearchDB."""
    if db_name not in {"SyllabusDB", "ExamDB", "ResearchDB"}:
        raise ValueError(f"Unsupported vector store: {db_name}")
    safe_collection = f"scholar_u{user_id}_{db_name.lower()}"
    return Chroma(
        collection_name=safe_collection,
        embedding_function=get_embeddings(),
        persist_directory=str(_collection_dir(user_id, db_name)),
    )


def retrieve_context(user_id: int, db_name: str, query: str, k: int = 4) -> tuple[str, list[dict[str, Any]]]:
    """Retrieve user-scoped documents from SyllabusDB, ExamDB, or ResearchDB."""
    try:
        store = get_vector_store(user_id, db_name)
        docs = store.as_retriever(search_kwargs={"k": k}).invoke(query)
    except Exception as exc:
        logger.warning("Vector retrieval warning (%s, user=%s): %s", db_name, user_id, type(exc).__name__)
        return "", []
    if not docs:
        return "", []
    parts: list[str] = []
    sources: list[dict[str, Any]] = []
    seen = set()
    for d in docs:
        src = str(d.metadata.get("source") or f"{db_name} document")
        page = d.metadata.get("page")
        page_num = int(page) + 1 if isinstance(page, int) else None
        key = (src, page_num)
        if key not in seen:
            seen.add(key)
            sources.append({"db": db_name, "filename": src, "page": page_num})
        parts.append(f"[{db_name} | {src}{f' p.{page_num}' if page_num else ''}]\n{d.page_content}")
    return "\n\n---\n\n".join(parts), sources


def ingest_scholar_pdf(
    user_id: int,
    doc_type: str,
    file_path: Path,
    original_filename: str,
    subject: str = "",
) -> dict[str, int]:
    """Load, chunk, embed, and store a PDF into the user's isolated SyllabusDB, ExamDB, or ResearchDB."""
    if doc_type not in DOC_TYPE_TO_DB:
        raise ValueError("doc_type must be one of: syllabus, exam, research")
    db_name = DOC_TYPE_TO_DB[doc_type]

    # Prefer PyPDFLoader (always installed); fall back gracefully if PyMuPDF is available
    pages = PyPDFLoader(str(file_path)).load()
    if not pages:
        raise ValueError("No readable text was found in this PDF.")

    for page in pages:
        page.metadata["user_id"] = user_id
        page.metadata["doc_type"] = doc_type
        page.metadata["db"] = db_name
        page.metadata["source"] = original_filename
        if subject:
            page.metadata["subject"] = subject

    # Practical chunk sizes for academic PDFs (fixes original chunk_size=60/75 which shattered context)
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=850 if doc_type != "exam" else 750,
        chunk_overlap=120,
    )
    chunks = splitter.split_documents(pages)
    if not chunks:
        raise ValueError("No text chunks could be extracted from this PDF. It may be scanned/image-only.")

    ids = [
        hashlib.sha256(f"{user_id}:{doc_type}:{original_filename}:{i}:{c.page_content}".encode("utf-8")).hexdigest()
        for i, c in enumerate(chunks)
    ]
    store = get_vector_store(user_id, db_name)
    store.add_documents(chunks, ids=ids)
    return {"pages": len(pages), "chunks": len(chunks)}


def delete_scholar_vectors(user_id: int, doc_type: str, original_filename: str) -> None:
    db_name = DOC_TYPE_TO_DB.get(doc_type)
    if not db_name:
        return
    try:
        store = get_vector_store(user_id, db_name)
        store.delete(where={"source": original_filename})
    except Exception as exc:
        logger.warning("Vector cleanup warning (user=%s, db=%s): %s", user_id, db_name, type(exc).__name__)
