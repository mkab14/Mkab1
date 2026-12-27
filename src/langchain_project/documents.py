from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".pdf", ".docx"}


def find_documents(inputs: list[str]) -> list[Path]:
    """Expand files and directories into a sorted, de-duplicated list of supported documents."""
    found: set[Path] = set()
    for raw in inputs:
        path = Path(raw).expanduser().resolve()
        if path.is_dir():
            found.update(
                p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
            )
        elif path.is_file():
            if path.suffix.lower() not in SUPPORTED_SUFFIXES:
                raise ValueError(f"Unsupported file type: {path}")
            found.add(path)
        else:
            raise FileNotFoundError(f"No such file or directory: {raw}")
    return sorted(found)


def load_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(path)
        return "\n\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if suffix == ".docx":
        return "\n".join(p.text for p in DocxDocument(path).paragraphs).strip()
    return path.read_text(encoding="utf-8", errors="replace").strip()
