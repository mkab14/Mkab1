"""טעינה והורדה של אינדיקטורים (IOCs) בפורמט STIX2."""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None  # type: ignore

PATTERN_RE = re.compile(
    r"\[(?P<kind>[a-z0-9\-]+):(?P<field>[a-z0-9_\-]+)\s*=\s*'(?P<value>[^']+)'\]",
    re.IGNORECASE,
)

GITHUB_RAW = "https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"


@dataclass
class Indicator:
    kind: str  # domain-name, process, file, email-addr, ...
    value: str
    malware_name: str = "unknown"
    source_file: str = ""


@dataclass
class IndicatorSet:
    indicators: list[Indicator] = field(default_factory=list)

    def by_kind(self, kind: str) -> list[Indicator]:
        return [i for i in self.indicators if i.kind == kind]

    @property
    def domains(self) -> set[str]:
        return {i.value.lower() for i in self.by_kind("domain-name")}

    @property
    def emails(self) -> set[str]:
        return {i.value.lower() for i in self.by_kind("email-addr")}

    @property
    def processes(self) -> set[str]:
        return {i.value.lower() for i in self.by_kind("process")}

    @property
    def filenames(self) -> set[str]:
        return {i.value.lower() for i in self.by_kind("file")}


def parse_stix2(path: Path, malware_hint: str | None = None) -> list[Indicator]:
    data = json.loads(path.read_text(encoding="utf-8"))
    objects = data.get("objects", [])
    malware_by_id: dict[str, str] = {}
    for obj in objects:
        if obj.get("type") == "malware":
            malware_by_id[obj["id"]] = obj.get("name") or malware_hint or path.stem

    indicator_to_malware: dict[str, str] = {}
    for obj in objects:
        if obj.get("type") == "relationship" and obj.get("relationship_type") == "indicates":
            src = obj.get("source_ref", "")
            tgt = obj.get("target_ref", "")
            if tgt in malware_by_id:
                indicator_to_malware[src] = malware_by_id[tgt]

    default_name = malware_hint or path.stem
    out: list[Indicator] = []
    for obj in objects:
        if obj.get("type") != "indicator":
            continue
        pattern = obj.get("pattern") or ""
        match = PATTERN_RE.search(pattern)
        if not match:
            continue
        kind = match.group("kind").lower()
        value = match.group("value")
        name = indicator_to_malware.get(obj.get("id", ""), default_name)
        out.append(
            Indicator(
                kind=kind,
                value=value,
                malware_name=name,
                source_file=str(path),
            )
        )
    return out


def load_iocs(paths: Iterable[Path]) -> IndicatorSet:
    indicators: list[Indicator] = []
    for path in paths:
        if path.suffix.lower() in {".stix2", ".json"} and path.is_file():
            indicators.extend(parse_stix2(path))
    return IndicatorSet(indicators=indicators)


def download_file(url: str, dest: Path, timeout: int = 60) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "iphone-spyware-bot/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        dest.write_bytes(resp.read())


def load_catalog(catalog_path: Path) -> list[dict]:
    text = catalog_path.read_text(encoding="utf-8")
    if yaml is not None:
        data = yaml.safe_load(text)
    else:
        # Minimal fallback: not expected in normal installs
        raise RuntimeError("נדרש PyYAML: pip install -r requirements.txt")
    return list(data.get("indicators") or [])


def download_public_iocs(
    catalog_path: Path,
    dest_dir: Path,
    *,
    skip_existing: bool = True,
) -> list[Path]:
    """מוריד קבצי STIX2 ציבוריים לפי catalog של MVT."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    downloaded: list[Path] = []
    for entry in load_catalog(catalog_path):
        gh = entry.get("github") or {}
        owner = gh.get("owner")
        repo = gh.get("repo")
        branch = gh.get("branch", "main")
        path = gh.get("path")
        if not all([owner, repo, path]):
            continue
        filename = Path(path).name
        out = dest_dir / filename
        if skip_existing and out.exists() and out.stat().st_size > 0:
            downloaded.append(out)
            continue
        url = GITHUB_RAW.format(owner=owner, repo=repo, branch=branch, path=path)
        try:
            download_file(url, out)
            downloaded.append(out)
        except Exception as exc:  # noqa: BLE001 — report per-file failures
            print(f"⚠ נכשל בהורדת {entry.get('name', filename)}: {exc}")
    return downloaded
