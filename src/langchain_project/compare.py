"""Summarize one document three ways and measure each: fixed-size chunks, recursive chunking and a LangGraph graph."""

import operator
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated, Literal, TypedDict

from langchain_text_splitters import RecursiveCharacterTextSplitter
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send
from pydantic import BaseModel

from langchain_project.agent import LENGTH_GUIDANCE, DocumentSummary, Length, make_chat_model

CHUNK_CHARS = 20_000
COLLAPSE_CHARS = 3_000
MAX_CONCURRENCY = 4

Method = Literal["fixed", "recursive", "graph"]
METHODS: tuple[Method, ...] = ("fixed", "recursive", "graph")


class MethodStats(BaseModel):
    chunks: int
    levels: int
    model_calls: int
    tokens: int
    seconds: float
    summary_words: int
    calls_per_step: list[int]


class MethodResult(BaseModel):
    method: Method
    summary: DocumentSummary
    stats: MethodStats


class Comparison(BaseModel):
    path: str
    chars: int
    chunk_chars: int
    results: list[MethodResult]


def fixed_chunks(text: str) -> list[str]:
    return [text[i : i + CHUNK_CHARS] for i in range(0, len(text), CHUNK_CHARS)]


def recursive_chunks(text: str) -> list[str]:
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_CHARS, chunk_overlap=0)
    return splitter.split_text(text)


def group_summaries(summaries: list[str], limit: int = COLLAPSE_CHARS) -> list[list[str]]:
    """Pack consecutive summaries into groups of about `limit` characters, at least two per group."""
    groups: list[list[str]] = []
    current: list[str] = []
    size = 0
    for summary in summaries:
        if len(current) >= 2 and size + len(summary) > limit:
            groups.append(current)
            current, size = [], 0
        current.append(summary)
        size += len(summary)
    if len(current) == 1 and groups:
        groups[-1].extend(current)
    elif current:
        groups.append(current)
    return groups


def needs_collapse(summaries: list[str]) -> bool:
    return sum(len(s) for s in summaries) > COLLAPSE_CHARS and len(group_summaries(summaries)) > 1


def _numbered(summaries: list[str]) -> str:
    return "\n\n".join(f"[Part {i}]\n{summary}" for i, summary in enumerate(summaries, 1))


class GeminiBackend:
    def __init__(self, name: str, *, model: str | None, length: Length, focus: str | None):
        self.name, self.length = name, length
        self.focus = f"\nConcentrate on this focus requested by the user: {focus}" if focus else ""
        self.model = make_chat_model(model)
        self.calls = 0
        self.tokens = 0
        self._lock = threading.Lock()

    def _count(self, message) -> None:
        with self._lock:
            self.calls += 1
            self.tokens += (message.usage_metadata or {}).get("total_tokens", 0)

    def _batch(self, prompts: list[str]) -> list[str]:
        messages = self.model.batch(prompts, config={"max_concurrency": MAX_CONCURRENCY})
        for message in messages:
            self._count(message)
        return [message.text.strip() for message in messages]

    def summarize_chunks(self, chunks: list[str], first: int = 1, total: int | None = None) -> list[str]:
        total = total or len(chunks)
        return self._batch([
            f"Summarize this excerpt from {self.name} (part {i} of {total}) in about 100 words. "
            "Keep concrete facts, names, numbers and decisions, and use only what the excerpt says."
            f"{self.focus}\n\n{chunk}"
            for i, chunk in enumerate(chunks, first)
        ])

    def collapse(self, groups: list[list[str]]) -> list[str]:
        return self._batch([
            f"These are summaries of consecutive parts of {self.name}, in order. Merge them into one "
            "summary of about 150 words that keeps the most important facts. Use only what they say."
            f"{self.focus}\n\n{_numbered(group)}"
            for group in groups
        ])

    def final(self, summaries: list[str]) -> DocumentSummary:
        structured = self.model.with_structured_output(DocumentSummary, include_raw=True)
        result = structured.invoke(
            f"These are summaries of consecutive parts of {self.name}, in order. Summarize the whole "
            f"document in {LENGTH_GUIDANCE[self.length]}, using only what they say. "
            f"Set path to exactly {self.name!r}.{self.focus}\n\n{_numbered(summaries)}"
        )
        self._count(result["raw"])
        if result["parsed"] is None:
            raise ValueError("Gemini returned a summary that didn't match the expected format.")
        summary: DocumentSummary = result["parsed"]
        summary.path = self.name
        return summary


class SampleBackend:
    """Stands in for Gemini without an API key: extracts sentences instead of summarizing."""

    def __init__(self, name: str, **_):
        self.name = name
        self.calls = 0
        self.tokens = 0
        self._lock = threading.Lock()

    def _extract(self, text: str, limit: int) -> str:
        sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
        picked = ""
        for sentence in sentences:
            if picked and len(picked) + len(sentence) > limit:
                break
            picked = f"{picked} {sentence}".strip()
        picked = picked[:limit]
        with self._lock:
            self.calls += 1
            self.tokens += (len(text) + len(picked)) // 4
        return picked

    def summarize_chunks(self, chunks: list[str], first: int = 1, total: int | None = None) -> list[str]:
        return [self._extract(chunk, 300) for chunk in chunks]

    def collapse(self, groups: list[list[str]]) -> list[str]:
        return [self._extract(" ".join(group), 400) for group in groups]

    def final(self, summaries: list[str]) -> DocumentSummary:
        summary = self._extract(" ".join(summaries), 600)
        return DocumentSummary(
            path=self.name,
            title=self.name,
            summary=summary or "(No extractable text.)",
            key_points=[s[:160] for s in summaries[:3] if s],
        )


class GraphState(TypedDict, total=False):
    chunks: list[str]
    mapped: Annotated[list[tuple[int, str]], operator.add]
    summaries: list[str]
    calls_per_step: list[int]
    summary: DocumentSummary


class ChunkTask(TypedDict):
    index: int
    chunk: str
    total: int


def build_summary_graph(backend):
    """Map-reduce as a LangGraph state graph: one branch per chunk, then a merge loop, then the final summary."""

    def fan_out(state: GraphState) -> list[Send]:
        total = len(state["chunks"])
        return [
            Send("summarize_chunk", {"index": i, "chunk": chunk, "total": total})
            for i, chunk in enumerate(state["chunks"])
        ]

    def summarize_chunk(task: ChunkTask) -> GraphState:
        [summary] = backend.summarize_chunks([task["chunk"]], first=task["index"] + 1, total=task["total"])
        return {"mapped": [(task["index"], summary)]}

    def collect(state: GraphState) -> GraphState:
        summaries = [summary for _, summary in sorted(state["mapped"])]
        return {"summaries": summaries, "calls_per_step": [len(summaries)]}

    def route(state: GraphState) -> str:
        return "collapse" if needs_collapse(state["summaries"]) else "final"

    def collapse(state: GraphState) -> GraphState:
        summaries = backend.collapse(group_summaries(state["summaries"]))
        return {"summaries": summaries, "calls_per_step": [*state["calls_per_step"], len(summaries)]}

    def final(state: GraphState) -> GraphState:
        return {"summary": backend.final(state["summaries"]), "calls_per_step": [*state["calls_per_step"], 1]}

    graph = StateGraph(GraphState)
    graph.add_node("summarize_chunk", summarize_chunk)
    graph.add_node("collect", collect)
    graph.add_node("collapse", collapse)
    graph.add_node("final", final)
    graph.add_conditional_edges(START, fan_out, ["summarize_chunk"])
    graph.add_edge("summarize_chunk", "collect")
    graph.add_conditional_edges("collect", route, ["collapse", "final"])
    graph.add_conditional_edges("collapse", route, ["collapse", "final"])
    graph.add_edge("final", END)
    return graph.compile()


def run_method(method: Method, name: str, text: str, *, sample: bool, **options) -> MethodResult:
    backend = (SampleBackend if sample else GeminiBackend)(name, **options)
    started = time.perf_counter()

    chunks = fixed_chunks(text) if method == "fixed" else recursive_chunks(text)
    if method == "graph":
        state = build_summary_graph(backend).invoke(
            {"chunks": chunks}, config={"max_concurrency": MAX_CONCURRENCY}
        )
        summary, calls_per_step = state["summary"], state["calls_per_step"]
    else:
        summaries = backend.summarize_chunks(chunks)
        calls_per_step = [len(summaries)]
        if method == "recursive":
            while needs_collapse(summaries):
                summaries = backend.collapse(group_summaries(summaries))
                calls_per_step.append(len(summaries))
        summary = backend.final(summaries)
        calls_per_step.append(1)

    return MethodResult(
        method=method,
        summary=summary,
        stats=MethodStats(
            chunks=len(chunks),
            levels=len(calls_per_step) - 1,
            model_calls=backend.calls,
            tokens=backend.tokens,
            seconds=round(time.perf_counter() - started, 2),
            summary_words=len(summary.summary.split()),
            calls_per_step=calls_per_step,
        ),
    )


def compare(
    name: str,
    text: str,
    *,
    sample: bool = False,
    model: str | None = None,
    length: Length = "medium",
    focus: str | None = None,
) -> Comparison:
    options = dict(sample=sample, model=model, length=length, focus=focus)
    with ThreadPoolExecutor(max_workers=len(METHODS)) as pool:
        futures = [pool.submit(run_method, method, name, text, **options) for method in METHODS]
        results = [future.result() for future in futures]
    return Comparison(path=name, chars=len(text), chunk_chars=CHUNK_CHARS, results=results)
