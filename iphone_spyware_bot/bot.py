"""ממשק בוט אינטראקטיבי בעברית לסריקת גיבוי iPhone."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .decrypt import decrypt_backup
from .iocs import download_public_iocs, load_iocs
from .scanner import format_report_he, scan_backup

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CATALOG = ROOT / "data" / "indicators.yaml"
DEFAULT_HEURISTICS = ROOT / "data" / "heuristics.json"
DEFAULT_IOC_DIR = ROOT / "data" / "iocs"
DEFAULT_REPORT_DIR = ROOT / "reports"
DEFAULT_DECRYPTED_DIR = ROOT / "decrypted_backup"


def _load_heuristics() -> dict:
    if DEFAULT_HEURISTICS.is_file():
        return json.loads(DEFAULT_HEURISTICS.read_text(encoding="utf-8"))
    return {}


def _print_banner() -> None:
    print(
        f"""
╔══════════════════════════════════════════════╗
║   בוט סריקת רוגלות לאייפון  v{__version__:<8}   ║
║   סורק גיבוי מול אינדיקטורים ציבוריים        ║
╚══════════════════════════════════════════════╝
"""
    )


def _print_howto() -> None:
    print(
        """
איך זה עובד?
────────────
Apple לא מאפשרת לאפליקציה לסרוק את כל האייפון כמו אנטי-וירוס.
השיטה המקצועית (שגם Amnesty / MVT משתמשים בה):

  1. חברו את האייפון למחשב
  2. ב-macOS Finder (או iTunes ב-Windows): צרו גיבוי מקומי
  3. אם הגיבוי מוצפן — פענחו אותו (פקודה: decrypt) או צרו גיבוי לא מוצפן
  4. סרקו את תיקיית הגיבוי (שם = UDID)
  5. הבוט משווה מול IOCs ציבוריים של Pegasus / Predator ועוד

מיקום גיבויים נפוץ:
  macOS:   ~/Library/Application Support/MobileSync/Backup/
  Windows: %AppData%\\Apple Computer\\MobileSync\\Backup\\
"""
    )


def cmd_download_iocs(args: argparse.Namespace) -> int:
    catalog = Path(args.catalog)
    dest = Path(args.dest)
    print(f"מוריד אינדיקטורים ציבוריים אל {dest} ...")
    files = download_public_iocs(catalog, dest, skip_existing=not args.force)
    if not files:
        print("לא הורדו קבצים. בדקו חיבור רשת / catalog.")
        return 1
    total = 0
    for f in files:
        iocs = load_iocs([f])
        print(f"  ✓ {f.name}: {len(iocs.indicators)} אינדיקטורים")
        total += len(iocs.indicators)
    print(f"סה״כ: {total} אינדיקטורים ב-{len(files)} קבצים")
    return 0


def cmd_decrypt(args: argparse.Namespace) -> int:
    backup = Path(args.backup)
    dest = Path(args.destination)
    try:
        decrypt_backup(backup, dest, password=args.password)
    except Exception as exc:  # noqa: BLE001 — surface clean error to end user
        print(f"שגיאה: {exc}")
        return 1
    print()
    print("עכשיו סרקו את התיקייה המפוענחת:")
    print(f'  python3 -m iphone_spyware_bot scan "{dest}" -o ./reports')
    if args.scan:
        ns = argparse.Namespace(
            backup=str(dest),
            iocs=str(DEFAULT_IOC_DIR),
            catalog=str(DEFAULT_CATALOG),
            output=str(DEFAULT_REPORT_DIR),
        )
        return cmd_scan(ns)
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    backup = Path(args.backup)
    ioc_dir = Path(args.iocs)
    stix_files = sorted(ioc_dir.glob("*.stix2")) + sorted(ioc_dir.glob("*.json"))
    if not stix_files:
        print("אין קבצי IOC. מריץ הורדה אוטומטית...")
        download_public_iocs(Path(args.catalog), ioc_dir)
        stix_files = sorted(ioc_dir.glob("*.stix2")) + sorted(ioc_dir.glob("*.json"))
    if not stix_files:
        print("שגיאה: לא נמצאו IOCs. נסו: python3 -m iphone_spyware_bot download-iocs")
        return 1

    iocs = load_iocs(stix_files)
    print(f"נטענו {len(iocs.indicators)} אינדיקטורים מ-{len(stix_files)} קבצים")
    print(f"סורק: {backup}")
    report = scan_backup(backup, iocs, heuristics=_load_heuristics())
    text = format_report_he(report)
    print(text)

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "scan_report.txt"
    json_path = out_dir / "scan_report.json"
    report_path.write_text(text, encoding="utf-8")
    json_path.write_text(
        json.dumps(
            {
                "backup": str(report.backup_path),
                "stats": report.stats,
                "findings": [f.__dict__ for f in report.findings],
                "notes": report.notes,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"הדוח נשמר ב: {report_path}")
    return 2 if report.has_detections else 0


def cmd_interactive(_: argparse.Namespace) -> int:
    _print_banner()
    _print_howto()
    heuristics = _load_heuristics()
    for note in heuristics.get("notes_he", []):
        print(f" • {note}")
    print()

    while True:
        print("תפריט:")
        print("  1) הורדת אינדיקטורים ציבוריים (Pegasus / Predator / ...)")
        print("  2) סריקת תיקיית גיבוי")
        print("  3) פיענוח גיבוי מוצפן")
        print("  4) הסבר קצר")
        print("  5) יציאה")
        choice = input("בחירה: ").strip()
        if choice == "1":
            ns = argparse.Namespace(
                catalog=str(DEFAULT_CATALOG),
                dest=str(DEFAULT_IOC_DIR),
                force=False,
            )
            cmd_download_iocs(ns)
        elif choice == "2":
            path = input("נתיב לתיקיית הגיבוי (UDID): ").strip().strip("'\"")
            if not path:
                print("לא הוזן נתיב.")
                continue
            ns = argparse.Namespace(
                backup=path,
                iocs=str(DEFAULT_IOC_DIR),
                catalog=str(DEFAULT_CATALOG),
                output=str(DEFAULT_REPORT_DIR),
            )
            cmd_scan(ns)
        elif choice == "3":
            path = input("נתיב לגיבוי המוצפן (UDID): ").strip().strip("'\"")
            if not path:
                print("לא הוזן נתיב.")
                continue
            ns = argparse.Namespace(
                backup=path,
                destination=str(DEFAULT_DECRYPTED_DIR),
                password=None,
                scan=True,
            )
            cmd_decrypt(ns)
        elif choice == "4":
            _print_howto()
        elif choice in {"5", "q", "יציאה"}:
            print("להתראות. שמרו על עצמכם.")
            return 0
        else:
            print("בחירה לא מוכרת.")
        print()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iphone-spyware-bot",
        description="בוט לסריקת גיבוי iPhone לאיתור רוגלות (IOCs ציבוריים)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_dl = sub.add_parser("download-iocs", help="הורדת אינדיקטורים ציבוריים")
    p_dl.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    p_dl.add_argument("--dest", default=str(DEFAULT_IOC_DIR))
    p_dl.add_argument("--force", action="store_true", help="הורדה מחדש גם אם קיים")
    p_dl.set_defaults(func=cmd_download_iocs)

    p_scan = sub.add_parser("scan", help="סריקת תיקיית גיבוי")
    p_scan.add_argument("backup", help="נתיב לתיקיית גיבוי (UDID)")
    p_scan.add_argument("--iocs", default=str(DEFAULT_IOC_DIR))
    p_scan.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    p_scan.add_argument("--output", "-o", default=str(DEFAULT_REPORT_DIR))
    p_scan.set_defaults(func=cmd_scan)

    p_dec = sub.add_parser("decrypt", help="פיענוח גיבוי מוצפן (דורש mvt)")
    p_dec.add_argument("backup", help="נתיב לגיבוי מוצפן (UDID)")
    p_dec.add_argument(
        "-d",
        "--destination",
        default=str(DEFAULT_DECRYPTED_DIR),
        help="תיקיית יעד לגיבוי המפוענח",
    )
    p_dec.add_argument(
        "-p",
        "--password",
        default=None,
        help="סיסמת גיבוי (עדיף להזין באינטראקטיבי)",
    )
    p_dec.add_argument(
        "--scan",
        action="store_true",
        help="אחרי פיענוח — סרוק מיד",
    )
    p_dec.set_defaults(func=cmd_decrypt)

    p_i = sub.add_parser("interactive", help="מצב בוט אינטראקטיבי")
    p_i.set_defaults(func=cmd_interactive)

    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv:
        return cmd_interactive(argparse.Namespace())
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        return cmd_interactive(args)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
