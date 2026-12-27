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

## Usage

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
