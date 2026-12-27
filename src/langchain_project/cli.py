import argparse
import logging
import os
import sys

from langchain_project.agent import (
    DEFAULT_MODEL,
    RATE_LIMIT_MESSAGE,
    SummaryReport,
    is_rate_limit_error,
    summarize,
)
from langchain_project.compare import (
    CHUNK_CHARS,
    MAX_CHUNK_CHARS,
    MIN_CHUNK_CHARS,
    Comparison,
    compare,
    plan_calls,
)
from langchain_project.documents import find_documents, load_text

METHOD_NAMES = {"fixed": "Fixed-size chunks", "recursive": "Recursive", "graph": "Graph (LangGraph)"}


def to_markdown(report: SummaryReport) -> str:
    parts = []
    for doc in report.documents:
        points = "\n".join(f"- {point}" for point in doc.key_points)
        parts.append(f"## {doc.title}\n\n_{doc.path}_\n\n{doc.summary}\n\n**Key points**\n\n{points}")
    if report.overall_summary:
        parts.append(f"## Overall\n\n{report.overall_summary}")
    return "\n\n".join(parts)


def comparison_to_markdown(comparison: Comparison) -> str:
    rows = [
        "| Method | Chunks | Combine steps | Model calls | Tokens | Seconds | Summary words |",
        "|---|---|---|---|---|---|---|",
    ]
    sections = []
    for result in comparison.results:
        name, stats, doc = METHOD_NAMES[result.method], result.stats, result.summary
        rows.append(
            f"| {name} | {stats.chunks} | {stats.levels} | {stats.model_calls} | {stats.tokens} "
            f"| {stats.seconds} | {stats.summary_words} |"
        )
        points = "\n".join(f"- {point}" for point in doc.key_points)
        sections.append(f"## {name}: {doc.title}\n\n{doc.summary}\n\n**Key points**\n\n{points}")
    return "\n\n".join(["\n".join(rows), *sections])


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="summarize",
        description="Summarize documents (.txt, .md, .rst, .pdf, .docx) with a Gemini agent.",
    )
    parser.add_argument("paths", nargs="+", help="Files or directories to summarize.")
    parser.add_argument("--length", choices=["short", "medium", "long"], default="medium")
    parser.add_argument("--focus", help="What the summary should concentrate on.")
    parser.add_argument("--model", help=f"Gemini model (default: $GEMINI_MODEL or {DEFAULT_MODEL}).")
    parser.add_argument("--json", action="store_true", help="Print the structured result as JSON.")
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Summarize one document with fixed-size chunks, recursive chunking and a LangGraph graph, and compare them.",
    )
    parser.add_argument(
        "--chunk-chars",
        type=int,
        default=CHUNK_CHARS,
        help=f"Chunk size for --compare, {MIN_CHUNK_CHARS}-{MAX_CHUNK_CHARS} characters (default: {CHUNK_CHARS}).",
    )
    args = parser.parse_args()
    if not MIN_CHUNK_CHARS <= args.chunk_chars <= MAX_CHUNK_CHARS:
        parser.error(f"--chunk-chars must be between {MIN_CHUNK_CHARS} and {MAX_CHUNK_CHARS}.")

    # The Gemini SDK warns about function-call parts on every tool call; they are expected here.
    logging.getLogger("google_genai.types").setLevel(logging.ERROR)

    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        sys.exit("Set GEMINI_API_KEY (get one at https://aistudio.google.com/apikey).")

    try:
        documents = find_documents(args.paths)
    except (FileNotFoundError, ValueError) as error:
        sys.exit(str(error))
    if not documents:
        sys.exit("No supported documents found.")

    if args.compare and len(documents) != 1:
        sys.exit("--compare takes exactly one document.")

    options = dict(model=args.model, length=args.length, focus=args.focus)
    try:
        if args.compare:
            text = load_text(documents[0])
            calls = plan_calls(text, args.chunk_chars)
            print(f"Comparing with about {calls} Gemini calls (at least {calls * 5} s at 12 calls a minute)…", file=sys.stderr)
            comparison = compare(documents[0].name, text, chunk_chars=args.chunk_chars, **options)
            print(comparison.model_dump_json(indent=2) if args.json else comparison_to_markdown(comparison))
        else:
            report = summarize({str(path): load_text(path) for path in documents}, **options)
            print(report.model_dump_json(indent=2) if args.json else to_markdown(report))
    except Exception as error:
        if is_rate_limit_error(error):
            sys.exit(RATE_LIMIT_MESSAGE)
        raise
