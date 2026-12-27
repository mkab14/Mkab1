from io import BytesIO
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

SUPPORTED_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".pdf", ".docx"}


def is_supported(filename: str) -> bool:
    return Path(filename).suffix.lower() in SUPPORTED_SUFFIXES


def find_documents(inputs: list[str]) -> list[Path]:
    """Expand files and directories into a sorted, de-duplicated list of supported documents."""
    found: set[Path] = set()
    for raw in inputs:
        path = Path(raw).expanduser().resolve()
        if path.is_dir():
            found.update(p for p in path.rglob("*") if p.is_file() and is_supported(p.name))
        elif path.is_file():
            if not is_supported(path.name):
                raise ValueError(f"Unsupported file type: {path}")
            found.add(path)
        else:
            raise FileNotFoundError(f"No such file or directory: {raw}")
    return sorted(found)


def extract_text(filename: str, data: bytes) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        reader = PdfReader(BytesIO(data))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages).strip()
    if suffix == ".docx":
        return "\n".join(p.text for p in DocxDocument(BytesIO(data)).paragraphs).strip()
    return data.decode("utf-8", errors="replace").strip()


def load_text(path: Path) -> str:
    return extract_text(path.name, path.read_bytes())
