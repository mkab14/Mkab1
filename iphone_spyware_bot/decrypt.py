"""פיענוח גיבוי iPhone מוצפן (עוטף mvt-ios)."""

from __future__ import annotations

import getpass
import os
import shutil
import subprocess
from pathlib import Path


def find_mvt_ios() -> str | None:
    return shutil.which("mvt-ios") or shutil.which("mvt-ios3")


def decrypt_backup(
    backup_path: Path,
    destination: Path,
    *,
    password: str | None = None,
) -> Path:
    """Decrypt an encrypted iTunes/Finder backup into ``destination``.

    Uses ``mvt-ios decrypt-backup``. Password is read interactively if omitted
    (never print/log it).
    """
    backup_path = backup_path.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if not backup_path.is_dir():
        raise FileNotFoundError(f"תיקיית גיבוי לא נמצאה: {backup_path}")

    mvt = find_mvt_ios()
    if not mvt:
        raise RuntimeError(
            "mvt-ios לא מותקן. התקינו עם:\n"
            "  pip3 install --user mvt\n"
            "ואז ודאו שהנתיב ב-PATH, למשל:\n"
            "  export PATH=\"$HOME/Library/Python/3.9/bin:$PATH\""
        )

    if password is None:
        password = os.environ.get("MVT_IOS_BACKUP_PASSWORD") or os.environ.get(
            "IOS_BACKUP_PASSWORD"
        )
    if not password:
        password = getpass.getpass("סיסמת הגיבוי (לא תוצג): ")
    if not password:
        raise ValueError("לא הוזנה סיסמה.")

    destination.mkdir(parents=True, exist_ok=True)
    cmd = [
        mvt,
        "decrypt-backup",
        "-d",
        str(destination),
        "-p",
        password,
        str(backup_path),
    ]
    # Do not echo password; pass via argv to mvt (same as upstream CLI).
    print(f"מפענח גיבוי אל: {destination}")
    print("(זה יכול לקחת כמה דקות...)")
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        err = (result.stderr or result.stdout or "").strip()
        # Scrub accidental password leaks from error text
        if password and password in err:
            err = err.replace(password, "****")
        raise RuntimeError(
            "פיענוח נכשל. בדקו שהסיסמה נכונה ושיש מקום פנוי בדיסק.\n"
            f"פרטים: {err or f'exit {result.returncode}'}"
        )
    if result.stdout.strip():
        print(result.stdout.strip())
    print("הפיענוח הושלם.")
    return destination
