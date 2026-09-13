#!/usr/bin/env bash
# התקנה והרצה על Mac מקומי — לא בענן
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

BACKUP_ROOT="${BACKUP_ROOT:-$HOME/Library/Application Support/MobileSync/Backup}"

echo "═══════════════════════════════════════"
echo "  בוט סריקת רוגלות — התקנה מקומית"
echo "═══════════════════════════════════════"
echo

if ! command -v python3 >/dev/null 2>&1; then
  echo "שגיאה: python3 לא מותקן."
  echo "התקינו מ: https://www.python.org/downloads/ או: brew install python"
  exit 1
fi

echo "→ Python: $(python3 --version)"
echo "→ מתקין תלויות..."
python3 -m pip install --user -q -r requirements.txt

echo "→ מוריד אינדיקטורים לרוגלות..."
python3 -m iphone_spyware_bot download-iocs

echo
if [[ ! -d "$BACKUP_ROOT" ]]; then
  echo "לא נמצאה תיקיית גיבויים ב:"
  echo "  $BACKUP_ROOT"
  echo
  echo "צרו גיבוי ב-Finder ואז הריצו שוב:"
  echo "  ./scripts/run_on_mac.sh"
  exit 1
fi

echo "גיבויים שנמצאו ב:"
echo "  $BACKUP_ROOT"
echo

BACKUPS=()
while IFS= read -r line; do
  BACKUPS+=("$line")
done <<EOF
$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | sort)
EOF

if [[ ${#BACKUPS[@]} -eq 0 ]]; then
  echo "התיקייה ריקה — אין עדיין גיבוי. צרו אחד ב-Finder ואז הריצו שוב."
  exit 1
fi

if [[ ${#BACKUPS[@]} -eq 1 ]]; then
  TARGET="${BACKUPS[0]}"
  echo "נמצא גיבוי אחד:"
  echo "  $TARGET"
else
  echo "נמצאו כמה גיבויים:"
  i=1
  for b in "${BACKUPS[@]}"; do
    echo "  $i) $(basename "$b")"
    i=$((i + 1))
  done
  # Non-interactive: scan the newest backup (by mtime)
  TARGET="$(ls -td "${BACKUPS[@]}" | head -1)"
  echo
  echo "בוחרים אוטומטית את הגיבוי החדש ביותר:"
  echo "  $TARGET"
fi

echo
echo "→ סורק: $TARGET"
mkdir -p "$ROOT/reports"
python3 -m iphone_spyware_bot scan "$TARGET" -o "$ROOT/reports"
echo
echo "הדוח נשמר ב: $ROOT/reports/scan_report.txt"
echo "פתחו אותו עם: open \"$ROOT/reports/scan_report.txt\""
