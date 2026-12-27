import sys
from pathlib import Path

# The host installs dependencies but not this project itself, so make the src/ package importable.
sys.path.insert(0, str(Path(__file__).parent / "src"))

from langchain_project.web import app  # noqa: E402

__all__ = ["app"]
