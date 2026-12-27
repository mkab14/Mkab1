import argparse
import logging
import os
import sys

from langchain_project.agent import DEFAULT_MODEL, SummaryReport, summarize
from langchain_project.documents import find_documents, load_text


def to_markdown(report: SummaryReport) -> str:
    parts = []
    for doc in report.documents:
        points = "\n".join(f"- {point}" for point in doc.key_points)
        parts.append(f"## {doc.title}\n\n_{doc.path}_\n\n{doc.summary}\n\n**Key points**\n\n{points}")
    if report.overall_summary:
        parts.append(f"## Overall\n\n{report.overall_summary}")
    return "\n\n".join(parts)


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
    args = parser.parse_args()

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

    texts = {str(path): load_text(path) for path in documents}
    report = summarize(texts, model=args.model, length=args.length, focus=args.focus)
    print(report.model_dump_json(indent=2) if args.json else to_markdown(report))
