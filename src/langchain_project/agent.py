import os
from functools import cache
from pathlib import Path
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from pydantic import BaseModel, Field

from langchain_project.documents import load_text

DEFAULT_MODEL = "gemini-3.5-flash-lite"
CHUNK_CHARS = 20_000

Length = Literal["short", "medium", "long"]

LENGTH_GUIDANCE = {
    "short": "2-3 sentences and at most 3 key points",
    "medium": "one solid paragraph and 3-6 key points",
    "long": "several paragraphs and up to 10 key points",
}


class DocumentSummary(BaseModel):
    path: str = Field(description="Path of the document, exactly as listed by list_documents.")
    title: str = Field(description="The document's title, or a short descriptive title if it has none.")
    summary: str = Field(description="Prose summary of the document.")
    key_points: list[str] = Field(description="The most important facts, findings or decisions.")


class SummaryReport(BaseModel):
    documents: list[DocumentSummary]
    overall_summary: str | None = Field(
        default=None,
        description="Only when there are several documents: what they cover together and how they relate.",
    )


def _system_prompt(length: Length, focus: str | None) -> str:
    prompt = (
        "You summarize documents. Call list_documents first, then read every document in full with "
        "read_document, paging with the offset it gives you until nothing remains. Base summaries only "
        "on what the documents say; never invent facts. "
        f"For each document, write {LENGTH_GUIDANCE[length]}."
    )
    if focus:
        prompt += f" Concentrate on this focus requested by the user: {focus}"
    return prompt


def build_agent(
    documents: list[Path],
    *,
    model: str | None = None,
    length: Length = "medium",
    focus: str | None = None,
):
    allowed = {str(p): p for p in documents}

    @cache
    def text_of(path: str) -> str:
        return load_text(allowed[path])

    @tool
    def list_documents() -> str:
        """List the documents to summarize, with their size in characters."""
        return "\n".join(f"{path} ({len(text_of(path)):,} chars)" for path in allowed)

    @tool
    def read_document(path: str, offset: int = 0) -> str:
        """Read a document's text, starting at a character offset. Long documents come back in chunks."""
        if path not in allowed:
            return f"Unknown document {path!r}. Use a path from list_documents."
        text = text_of(path)
        if not text:
            return "(This document has no extractable text.)"
        chunk = text[offset : offset + CHUNK_CHARS]
        end = offset + len(chunk)
        if end < len(text):
            chunk += f"\n\n[... {len(text) - end:,} more characters. Call read_document again with offset={end}.]"
        return chunk

    chat_model = init_chat_model(
        f"google_genai:{model or os.getenv('GEMINI_MODEL', DEFAULT_MODEL)}",
        timeout=120,
        max_retries=3,
    )

    return create_agent(
        model=chat_model,
        tools=[list_documents, read_document],
        system_prompt=_system_prompt(length, focus),
        response_format=SummaryReport,
        middleware=[ModelCallLimitMiddleware(run_limit=40, exit_behavior="error")],
    )


def summarize(documents: list[Path], **options) -> SummaryReport:
    agent = build_agent(documents, **options)
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Summarize the documents."}]}
    )
    report: SummaryReport = result["structured_response"]
    if len(documents) == 1:
        report.overall_summary = None
    return report
