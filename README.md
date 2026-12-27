# Document summarizer

A LangChain agent that reads documents and summarizes them with Google Gemini.
It reads each file through tools (paging through long ones), then returns a
structured summary per document plus an overall summary when there are several.

Supported files: `.txt`, `.md`, `.markdown`, `.rst`, `.pdf`, `.docx`.

## Setup

```bash
uv sync
export GEMINI_API_KEY="your-key"   # https://aistudio.google.com/apikey
```

## Web app

```bash
uv run uvicorn app:app --reload      # http://127.0.0.1:8000
```

Upload up to 10 documents (4 MB total), pick a length and an optional focus, and get a
summary card per document. Without `GEMINI_API_KEY` the app shows clearly labeled sample
output (each document's opening text) instead of calling Gemini.

`app.py` is the entrypoint the host runs; the FastAPI app lives in `src/langchain_project/web.py`.

## Command line

```bash
uv run summarize report.pdf
uv run summarize docs/                          # every supported file in a folder
uv run summarize notes.md --length short
uv run summarize contract.docx --focus "payment terms and deadlines"
uv run summarize docs/ --json                   # structured output
uv run summarize report.pdf --model gemini-3.5-flash
```

The default model is `gemini-3.5-flash-lite`; override it with `--model` or `GEMINI_MODEL`.

From Python:

```python
from pathlib import Path
from langchain_project import summarize

report = summarize([Path("report.pdf")], length="short")
print(report.documents[0].summary)
```
