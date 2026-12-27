import os
from typing import Literal

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.exceptions import ModelRateLimitError
from langchain_core.rate_limiters import InMemoryRateLimiter
from pydantic import BaseModel, Field

DEFAULT_MODEL = "gemini-3.5-flash-lite"
CHUNK_CHARS = 20_000
RATE_LIMIT_MESSAGE = "Gemini rate limit reached (free tier), try again in a minute."

# Gemini's free tier allows 15 requests a minute per model. Every model call in this process shares
# this bucket, so at most 2 + 12 calls land in any 60-second window and bursts queue instead of failing.
GEMINI_RATE_LIMITER = InMemoryRateLimiter(requests_per_second=0.2, check_every_n_seconds=0.1, max_bucket_size=2)

Length = Literal["short", "medium", "long"]

LENGTH_GUIDANCE = {
    "short": "2-3 sentences and at most 3 key points",
    "medium": "one solid paragraph and 3-6 key points",
    "long": "several paragraphs and up to 10 key points",
}


class DocumentSummary(BaseModel):
    path: str = Field(description="Name of the document, exactly as listed by list_documents.")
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


def make_chat_model(model: str | None = None):
    return init_chat_model(
        f"google_genai:{model or os.getenv('GEMINI_MODEL', DEFAULT_MODEL)}",
        timeout=60,
        max_retries=2,
        rate_limiter=GEMINI_RATE_LIMITER,
    )


def is_rate_limit_error(error: BaseException | None) -> bool:
    while error is not None:
        if isinstance(error, ModelRateLimitError):
            return True
        error = error.__cause__ or error.__context__
    return False


def build_agent(
    texts: dict[str, str],
    *,
    model: str | None = None,
    length: Length = "medium",
    focus: str | None = None,
):
    """Build an agent that summarizes `texts`, a mapping of document name to its full text."""

    @tool
    def list_documents() -> str:
        """List the documents to summarize, with their size in characters."""
        return "\n".join(f"{name} ({len(text):,} chars)" for name, text in texts.items())

    @tool
    def read_document(path: str, offset: int = 0) -> str:
        """Read a document's text, starting at a character offset. Long documents come back in chunks."""
        if path not in texts:
            return f"Unknown document {path!r}. Use a name from list_documents."
        text = texts[path]
        if not text:
            return "(This document has no extractable text.)"
        offset = max(offset, 0)
        chunk = text[offset : offset + CHUNK_CHARS]
        end = offset + len(chunk)
        if end < len(text):
            chunk += f"\n\n[... {len(text) - end:,} more characters. Call read_document again with offset={end}.]"
        return chunk

    return create_agent(
        model=make_chat_model(model),
        tools=[list_documents, read_document],
        system_prompt=_system_prompt(length, focus),
        response_format=SummaryReport,
        middleware=[ModelCallLimitMiddleware(run_limit=40, exit_behavior="error")],
    )


def summarize(texts: dict[str, str], **options) -> SummaryReport:
    agent = build_agent(texts, **options)
    result = agent.invoke(
        {"messages": [{"role": "user", "content": "Summarize the documents."}]}
    )
    report: SummaryReport = result["structured_response"]
    if len(texts) == 1:
        report.overall_summary = None
    return report
