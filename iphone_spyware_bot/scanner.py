"""סריקת גיבוי iPhone מול IOCs והיוריסטיקות."""

from __future__ import annotations

import json
import plistlib
import re
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .iocs import Indicator, IndicatorSet

DOMAIN_IN_TEXT = re.compile(
    r"\b(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\b",
    re.IGNORECASE,
)
EMAIL_IN_TEXT = re.compile(r"\b[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,63}\b", re.IGNORECASE)


@dataclass
class Finding:
    severity: str  # critical | high | medium | info
    title: str
    detail: str
    malware: str = ""
    source: str = ""


@dataclass
class ScanReport:
    backup_path: Path
    findings: list[Finding] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    @property
    def has_detections(self) -> bool:
        return any(f.severity in {"critical", "high"} for f in self.findings)


def _is_backup_dir(path: Path) -> bool:
    return (path / "Manifest.db").is_file() or (path / "Manifest.plist").is_file()


def _find_manifest_db(backup: Path) -> Path | None:
    candidate = backup / "Manifest.db"
    return candidate if candidate.is_file() else None


@contextmanager
def _open_sqlite(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a SQLite DB, with macOS TCC-friendly fallbacks.

    On macOS, reading MobileSync backups from Terminal often fails with
    ``authorization denied`` unless Full Disk Access is granted — or when
    opening via URI mode. Fall back to a temp copy when needed.
    """
    errors: list[str] = []

    # 1) Direct open (works when FDA is granted / non-macOS)
    try:
        conn = sqlite3.connect(str(path))
        try:
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            yield conn
            return
        finally:
            conn.close()
    except sqlite3.Error as exc:
        errors.append(f"direct: {exc}")

    # 2) URI read-only
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone()
            yield conn
            return
        finally:
            conn.close()
    except sqlite3.Error as exc:
        errors.append(f"uri-ro: {exc}")

    # 3) Copy to temp (bypasses some TCC / lock issues)
    tmp_dir = tempfile.mkdtemp(prefix="iphone_spyware_bot_")
    try:
        tmp_db = Path(tmp_dir) / path.name
        shutil.copy2(path, tmp_db)
        # Also copy WAL/SHM sidecars if present
        for suffix in ("-wal", "-shm"):
            side = Path(str(path) + suffix)
            if side.is_file():
                shutil.copy2(side, Path(str(tmp_db) + suffix))
        conn = sqlite3.connect(str(tmp_db))
        try:
            yield conn
            return
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as exc:
        errors.append(f"temp-copy: {exc}")
        hint = (
            "macOS חסם גישה לגיבוי. העניקו Full Disk Access ל-Terminal:\n"
            "  הגדרות מערכת → פרטיות ואבטחה → Full Disk Access → הפעילו Terminal\n"
            "ואז סגרו ופתחו מחדש את Terminal."
        )
        raise sqlite3.DatabaseError(
            f"לא ניתן לפתוח {path.name} ({'; '.join(errors)}).\n{hint}"
        ) from None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _iter_manifest_files(manifest_db: Path) -> list[tuple[str, str, str]]:
    """Return list of (file_id, domain, relative_path)."""
    with _open_sqlite(manifest_db) as conn:
        rows = conn.execute(
            "SELECT fileID, domain, relativePath FROM Files WHERE relativePath IS NOT NULL"
        ).fetchall()
    return [(r[0], r[1] or "", r[2] or "") for r in rows]


def _backup_file_path(backup: Path, file_id: str) -> Path | None:
    # Modern backups store as XX/XXXXXXXX...
    nested = backup / file_id[:2] / file_id
    if nested.is_file():
        return nested
    flat = backup / file_id
    if flat.is_file():
        return flat
    return None


def _read_text_blob(path: Path, limit: int = 8_000_000) -> str:
    data = path.read_bytes()[:limit]
    # Prefer utf-8 / latin-1 best-effort for binary DBs and plists
    try:
        return data.decode("utf-8", errors="ignore")
    except Exception:  # pragma: no cover
        return data.decode("latin-1", errors="ignore")


def _extract_sqlite_text(path: Path) -> str:
    chunks: list[str] = []
    try:
        with _open_sqlite(path) as conn:
            tables = [
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            for table in tables:
                try:
                    rows = conn.execute(
                        f'SELECT * FROM "{table}" LIMIT 5000'
                    ).fetchall()
                except sqlite3.Error:
                    continue
                for row in rows:
                    for cell in row:
                        if isinstance(cell, str) and cell.strip():
                            chunks.append(cell)
                        elif isinstance(cell, bytes):
                            chunks.append(cell.decode("utf-8", errors="ignore"))
    except (OSError, sqlite3.Error):
        return _read_text_blob(path)
    return "\n".join(chunks)


def _match_iocs_in_text(
    text: str,
    iocs: IndicatorSet,
    *,
    source: str,
) -> list[Finding]:
    findings: list[Finding] = []
    lowered = text.lower()
    seen: set[tuple[str, str]] = set()

    domain_hits = {d for d in DOMAIN_IN_TEXT.findall(lowered)}
    for domain in domain_hits:
        if domain in iocs.domains:
            ind = next(i for i in iocs.by_kind("domain-name") if i.value.lower() == domain)
            key = ("domain", domain)
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                Finding(
                    severity="critical",
                    title=f"דומיין חשוד נמצא: {domain}",
                    detail=f"הותאם לאינדיקטור ידוע של {ind.malware_name} בתוך {source}",
                    malware=ind.malware_name,
                    source=source,
                )
            )

    for email in {e.lower() for e in EMAIL_IN_TEXT.findall(text)}:
        if email in iocs.emails:
            ind = next(i for i in iocs.by_kind("email-addr") if i.value.lower() == email)
            key = ("email", email)
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                Finding(
                    severity="critical",
                    title=f"כתובת אימייל חשודה: {email}",
                    detail=f"הותאמה לאינדיקטור של {ind.malware_name} בתוך {source}",
                    malware=ind.malware_name,
                    source=source,
                )
            )

    for proc in iocs.processes:
        if not proc or len(proc) < 4:
            continue
        # Word-boundary match avoids false positives like "bh" inside random blobs
        if re.search(rf"(?<![a-z0-9_\-]){re.escape(proc)}(?![a-z0-9_\-])", lowered):
            ind = next(i for i in iocs.by_kind("process") if i.value.lower() == proc)
            key = ("process", proc)
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                Finding(
                    severity="critical",
                    title=f"שם תהליך חשוד: {proc}",
                    detail=f"הותאם לאינדיקטור של {ind.malware_name} בתוך {source}",
                    malware=ind.malware_name,
                    source=source,
                )
            )

    for fname in iocs.filenames:
        if not fname or len(fname) < 4:
            continue
        if re.search(rf"(?<![a-z0-9_\-]){re.escape(fname)}(?![a-z0-9_\-])", lowered):
            ind = next(i for i in iocs.by_kind("file") if i.value.lower() == fname)
            key = ("file", fname)
            if key in seen:
                continue
            seen.add(key)
            findings.append(
                Finding(
                    severity="critical",
                    title=f"שם קובץ חשוד: {fname}",
                    detail=f"הותאם לאינדיקטור של {ind.malware_name} בתוך {source}",
                    malware=ind.malware_name,
                    source=source,
                )
            )

    return findings


def _scan_config_profiles(backup: Path, manifest_rows: list[tuple[str, str, str]]) -> list[Finding]:
    findings: list[Finding] = []
    profile_rows = [
        r
        for r in manifest_rows
        if "ConfigurationProfile" in r[2]
        or "configurationprofile" in r[2].lower()
        or "ManagedPreferences" in r[1]
        or r[2].endswith(".mobileconfig")
    ]
    if not profile_rows:
        findings.append(
            Finding(
                severity="info",
                title="לא נמצאו פרופילי תצורה בגיבוי",
                detail="זה סימן טוב יחסית — רוגלות מסוימות / MDM מתקינים פרופילים.",
            )
        )
        return findings

    findings.append(
        Finding(
            severity="medium",
            title=f"נמצאו {len(profile_rows)} קבצים הקשורים לפרופילי תצורה",
            detail="בדקו באייפון: הגדרות ← כללי ← VPN וניהול מכשיר. הסירו פרופילים לא מוכרים.",
        )
    )

    for file_id, domain, rel in profile_rows[:30]:
        path = _backup_file_path(backup, file_id)
        if not path:
            continue
        try:
            raw = path.read_bytes()
            # iOS backup files often have a 0x00.. binary plist after a header;
            # try standard plist first, then raw text search.
            try:
                plist = plistlib.loads(raw)
                blob = json.dumps(plist, default=str).lower()
            except Exception:
                blob = raw.decode("utf-8", errors="ignore").lower()
            if "com.apple.mdm" in blob or "mdm" in blob:
                findings.append(
                    Finding(
                        severity="high",
                        title="פרופיל עם סימני MDM",
                        detail=f"{domain}:{rel} — ודאו שזה ארגון/בית ספר שאתם מכירים.",
                        source=rel,
                    )
                )
        except OSError:
            continue
    return findings


def scan_backup(
    backup_path: Path,
    iocs: IndicatorSet,
    *,
    heuristics: dict[str, Any] | None = None,
) -> ScanReport:
    backup = backup_path.resolve()
    report = ScanReport(backup_path=backup)
    heuristics = heuristics or {}
    report.notes = list(heuristics.get("notes_he") or [])

    if not backup.is_dir():
        report.findings.append(
            Finding(severity="high", title="נתיב גיבוי לא תקין", detail=str(backup))
        )
        return report

    if not _is_backup_dir(backup):
        report.findings.append(
            Finding(
                severity="high",
                title="זו לא תיקיית גיבוי iPhone מזוהה",
                detail="חסר Manifest.db / Manifest.plist. העתיקו את תיקיית ה-UDID מתוך גיבוי Finder/iTunes.",
            )
        )
        return report

    # Encrypted backup check
    manifest_plist = backup / "Manifest.plist"
    if manifest_plist.is_file():
        try:
            meta = plistlib.loads(manifest_plist.read_bytes())
            if meta.get("IsEncrypted"):
                report.findings.append(
                    Finding(
                        severity="high",
                        title="הגיבוי מוצפן",
                        detail=(
                            "יש לפענח לפני הסריקה. אפשר עם: "
                            "mvt-ios decrypt-backup -d ./decrypted <backup> "
                            "או לבטל הצפנה זמנית ב-Finder וליצור גיבוי חדש."
                        ),
                    )
                )
                report.stats["encrypted"] = True
                return report
        except Exception:
            pass

    manifest_db = _find_manifest_db(backup)
    if not manifest_db:
        report.findings.append(
            Finding(
                severity="high",
                title="חסר Manifest.db",
                detail="לא ניתן למפות קבצים בגיבוי.",
            )
        )
        return report

    rows = _iter_manifest_files(manifest_db)
    report.stats["manifest_files"] = len(rows)
    report.stats["ioc_count"] = len(iocs.indicators)

    # Path / filename IOC matches from Manifest itself
    for file_id, domain, rel in rows:
        combined = f"{domain}/{rel}".lower()
        for fname in iocs.filenames:
            if fname in combined or fname == Path(rel).name.lower():
                ind = next(i for i in iocs.by_kind("file") if i.value.lower() == fname)
                report.findings.append(
                    Finding(
                        severity="critical",
                        title=f"קובץ חשוד במניפסט: {rel}",
                        detail=f"הותאם ל-{ind.malware_name}",
                        malware=ind.malware_name,
                        source=f"{domain}/{rel}",
                    )
                )
        for proc in iocs.processes:
            if len(proc) < 4:
                continue
            if re.search(rf"(?<![a-z0-9_\-]){re.escape(proc)}(?![a-z0-9_\-])", combined):
                ind = next(i for i in iocs.by_kind("process") if i.value.lower() == proc)
                report.findings.append(
                    Finding(
                        severity="critical",
                        title=f"תהליך חשוד במניפסט: {proc}",
                        detail=f"הותאם ל-{ind.malware_name} בנתיב {rel}",
                        malware=ind.malware_name,
                        source=f"{domain}/{rel}",
                    )
                )

    report.findings.extend(_scan_config_profiles(backup, rows))

    interesting_suffixes = tuple(heuristics.get("interesting_backup_paths") or [])
    scanned_files = 0
    for file_id, domain, rel in rows:
        if interesting_suffixes and not any(rel.endswith(s) or s in rel for s in interesting_suffixes):
            # Still scan SMS / Safari / preferences broadly
            if not any(
                x in rel
                for x in (
                    "SMS",
                    "Safari",
                    "History",
                    "Configuration",
                    "Preferences",
                    "DataUsage",
                    "networkd",
                )
            ):
                continue
        path = _backup_file_path(backup, file_id)
        if not path:
            continue
        scanned_files += 1
        if path.suffix == ".db" or rel.endswith(".db"):
            text = _extract_sqlite_text(path)
        else:
            text = _read_text_blob(path)
        report.findings.extend(
            _match_iocs_in_text(text, iocs, source=f"{domain}/{rel}")
        )

    # Also scan Manifest.db blob as text for domains (rare but cheap)
    report.findings.extend(
        _match_iocs_in_text(_read_text_blob(manifest_db), iocs, source="Manifest.db")
    )

    report.stats["scanned_artifact_files"] = scanned_files

    # Deduplicate findings
    unique: list[Finding] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for f in report.findings:
        key = (f.severity, f.title, f.detail)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique.append(f)
    report.findings = unique

    if not any(f.severity == "critical" for f in report.findings):
        report.findings.append(
            Finding(
                severity="info",
                title="לא נמצאו התאמות ל-IOCs הציבוריים שנסרקו",
                detail=(
                    "זה לא אישור שהמכשיר נקי. רוגלות מסחריות מתקדמות עשויות "
                    "לא להשאיר אינדיקטורים פומביים בגיבוי."
                ),
            )
        )

    return report


def format_report_he(report: ScanReport) -> str:
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("דוח סריקת רוגלות — גיבוי iPhone")
    lines.append("=" * 60)
    lines.append(f"נתיב גיבוי: {report.backup_path}")
    for k, v in report.stats.items():
        lines.append(f"  {k}: {v}")
    lines.append("")

    order = {"critical": 0, "high": 1, "medium": 2, "info": 3}
    sorted_findings = sorted(report.findings, key=lambda f: order.get(f.severity, 9))

    icons = {"critical": "🚨", "high": "⚠", "medium": "◆", "info": "ℹ"}
    for f in sorted_findings:
        icon = icons.get(f.severity, "•")
        lines.append(f"{icon} [{f.severity.upper()}] {f.title}")
        lines.append(f"   {f.detail}")
        if f.malware:
            lines.append(f"   משפחה: {f.malware}")
        if f.source:
            lines.append(f"   מקור: {f.source}")
        lines.append("")

    if report.notes:
        lines.append("-" * 60)
        lines.append("הערות חשובות:")
        for note in report.notes:
            lines.append(f" • {note}")
    lines.append("=" * 60)
    return "\n".join(lines)
