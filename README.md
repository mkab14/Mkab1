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

Switch the mode to **Compare methods** to summarize one document three ways and chart how they differ.
Pick a chunk size from 100 to 20,000 characters (default 20,000):

- **Fixed-size chunks** cuts the text every chunk-size characters, summarizes each piece, then combines
  all the piece summaries in one final step.
- **Recursive** splits at paragraph and sentence boundaries (LangChain's `RecursiveCharacterTextSplitter`)
  into pieces of up to the chunk size, summarizes each, then merges the summaries in rounds until they
  fit in one final step.
- **Graph** runs the recursive method's split, merge and final steps as a LangGraph `StateGraph`: it
  fans out one branch per piece with `Send`, then a conditional edge loops the merge step until the
  summaries fit, then writes the final summary.

All three run at the same time, and the chart compares time, model calls, tokens, summary length, chunk
count and model calls per step. Without `GEMINI_API_KEY` the chunking and call counts are real, but each
step extracts sentences instead of calling Gemini.

Gemini's free tier allows 15 requests a minute, so every model call in a process shares a rate limiter
of about 12 a minute: bursts wait their turn instead of failing. Every chunk is a Gemini call for each
method, so before it starts, Compare estimates the calls it needs and refuses anything over 40 (about
200 seconds at that rate, inside the host's 300-second limit). That fits documents of about 1,000
characters at a chunk size of 100, or about 170,000 at 20,000; the error says what fits. If Gemini still
answers with a rate limit error, the app says so and asks you to try again in a minute.

The summarize and compare routes only run for a signed-in viewer: when published, they verify the
identity token the hosting gate adds to each request (locally, without `CURSOR_APP_ID`, they run as a
local viewer). Each server instance runs one Gemini job at a time, and allows 20 per viewer and 60 in
total per hour.

`app.py` is the entrypoint the host runs; the FastAPI app lives in `src/langchain_project/web.py`.

## Command line

```bash
uv run summarize report.pdf
uv run summarize docs/                          # every supported file in a folder
uv run summarize notes.md --length short
uv run summarize contract.docx --focus "payment terms and deadlines"
uv run summarize docs/ --json                   # structured output
uv run summarize report.pdf --compare           # fixed vs recursive vs graph, with stats
uv run summarize notes.txt --compare --chunk-chars 100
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
