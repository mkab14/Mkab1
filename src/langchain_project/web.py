import logging
import math
import os
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from langchain_project.access import gemini_quota, require_viewer
from langchain_project.agent import (
    RATE_LIMIT_MESSAGE,
    DocumentSummary,
    Length,
    SummaryReport,
    is_rate_limit_error,
    summarize,
)
from langchain_project.compare import (
    CHUNK_CHARS,
    MAX_CHUNK_CHARS,
    MIN_CHUNK_CHARS,
    compare,
    max_chars_within,
    plan_calls,
)
from langchain_project.documents import SUPPORTED_SUFFIXES, extract_text, is_supported

# Vercel rejects request bodies over 4.5 MB, so uploads are capped just below that.
MAX_FILES = 10
MAX_TOTAL_BYTES = 4 * 1024 * 1024
MAX_TOTAL_CHARS = 400_000
# At the shared limit of 12 Gemini calls a minute, 40 calls take about 200 s, inside the host's 300 s limit.
MAX_COMPARE_CALLS = 40
MAX_FOCUS_CHARS = 300

INDEX_HTML = Path(__file__).parent / "static" / "index.html"

logger = logging.getLogger(__name__)
logging.getLogger("google_genai.types").setLevel(logging.ERROR)

app = FastAPI(title="Document Summarizer", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(INDEX_HTML, media_type="text/html")


def _unique_name(name: str, taken: dict[str, str]) -> str:
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, n = name, 2
    while candidate in taken:
        candidate, n = f"{stem} ({n}){suffix}", n + 1
    return candidate


def _sample_report(texts: dict[str, str]) -> SummaryReport:
    documents = []
    for name, text in texts.items():
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        documents.append(
            DocumentSummary(
                path=name,
                title=lines[0][:120] if lines else name,
                summary=(text[:400] + ("…" if len(text) > 400 else "")) or "(No extractable text.)",
                key_points=[line[:160] for line in lines[1:4]],
            )
        )
    return SummaryReport(documents=documents)


def _has_api_key() -> bool:
    return bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))


def _read_uploads(files: list[UploadFile], max_files: int = MAX_FILES) -> dict[str, str]:
    if not files:
        raise HTTPException(400, "Upload at least one document.")
    if len(files) > max_files:
        noun = "document" if max_files == 1 else "documents"
        raise HTTPException(400, f"Upload at most {max_files} {noun} at a time.")

    texts: dict[str, str] = {}
    total_bytes = 0
    for upload in files:
        name = Path(upload.filename or "document.txt").name
        if not is_supported(name):
            allowed = ", ".join(sorted(SUPPORTED_SUFFIXES))
            raise HTTPException(400, f"{name}: unsupported file type. Use {allowed}.")
        data = upload.file.read(MAX_TOTAL_BYTES - total_bytes + 1)
        total_bytes += len(data)
        if total_bytes > MAX_TOTAL_BYTES:
            raise HTTPException(413, "Documents are too large; keep the total under 4 MB.")
        try:
            text = extract_text(name, data)
        except Exception:
            raise HTTPException(400, f"{name}: couldn't read this file. Is it a valid document?")
        texts[_unique_name(name, texts)] = text

    if sum(len(t) for t in texts.values()) > MAX_TOTAL_CHARS:
        raise HTTPException(413, f"Documents contain too much text; keep it under {MAX_TOTAL_CHARS:,} characters.")
    if not any(texts.values()):
        raise HTTPException(400, "None of the documents contain extractable text.")
    return texts


@app.post("/api/summarize")
def summarize_documents(
    request: Request,
    files: Annotated[list[UploadFile], File()],
    length: Annotated[Length, Form()] = "medium",
    focus: Annotated[str, Form(max_length=MAX_FOCUS_CHARS)] = "",
) -> dict:
    viewer = require_viewer(request)
    texts = _read_uploads(files)
    if not _has_api_key():
        return {"sample": True, "report": _sample_report(texts).model_dump()}

    try:
        with gemini_quota.job(viewer):
            report = summarize(texts, length=length, focus=focus.strip() or None)
    except HTTPException:
        raise
    except Exception as error:
        logger.error("Summarization failed: %s", type(error).__name__)
        if is_rate_limit_error(error):
            raise HTTPException(429, RATE_LIMIT_MESSAGE)
        raise HTTPException(502, "Summarization failed. Gemini may be busy, so try again in a moment.")
    return {"sample": False, "report": report.model_dump()}


@app.post("/api/compare")
def compare_methods(
    request: Request,
    files: Annotated[list[UploadFile], File()],
    length: Annotated[Length, Form()] = "medium",
    focus: Annotated[str, Form(max_length=MAX_FOCUS_CHARS)] = "",
    chunk_chars: Annotated[int, Form()] = CHUNK_CHARS,
) -> dict:
    viewer = require_viewer(request)
    if not MIN_CHUNK_CHARS <= chunk_chars <= MAX_CHUNK_CHARS:
        raise HTTPException(
            400, f"Chunk size must be between {MIN_CHUNK_CHARS} and {MAX_CHUNK_CHARS:,} characters."
        )
    [(name, text)] = _read_uploads(files, max_files=1).items()
    # Each method makes about one call per chunk plus a final call; only plan in detail near the limit.
    calls = 3 * (math.ceil(len(text) / chunk_chars) + 1)
    if calls <= 2 * MAX_COMPARE_CALLS:
        calls = plan_calls(text, chunk_chars)
    if calls > MAX_COMPARE_CALLS:
        fits = max_chars_within(text[: MAX_COMPARE_CALLS * chunk_chars], chunk_chars, MAX_COMPARE_CALLS)
        raise HTTPException(
            413,
            f"At {chunk_chars:,} characters per chunk, comparing this {len(text):,}-character document needs "
            f"about {calls} Gemini calls, more than the {MAX_COMPARE_CALLS} that fit in one request on the free "
            f"tier. Use a larger chunk size, or a document of at most about {fits:,} characters at this size.",
        )
    sample = not _has_api_key()
    try:
        with nullcontext() if sample else gemini_quota.job(viewer):
            comparison = compare(
                name, text, sample=sample, chunk_chars=chunk_chars, length=length, focus=focus.strip() or None
            )
    except HTTPException:
        raise
    except Exception as error:
        logger.error("Comparison failed: %s", type(error).__name__)
        if is_rate_limit_error(error):
            raise HTTPException(429, RATE_LIMIT_MESSAGE)
        raise HTTPException(502, "Comparison failed. Gemini may be busy, so try again in a moment.")
    return {"sample": sample, "comparison": comparison.model_dump()}
