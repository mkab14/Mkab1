# בוט סריקת רוגלות לאייפון

כלי בעברית שסורק **גיבוי מקומי** של iPhone מול אינדיקטורים ציבוריים (IOCs) לרוגלות כמו Pegasus ו-Predator.

> **חשוב:** אי אפשר לבנות בוט שסורק אייפון "חי" כמו אנטי-וירוס רגיל — Apple חוסמת גישה כזו. השיטה המקצועית היא ניתוח גיבוי (כמו [MVT](https://github.com/mvt-project/mvt) של Amnesty).

## מה הכלי עושה

1. מוריד IOCs ציבוריים (Pegasus, Predator, RCS Lab, Stalkerware)
2. סורק תיקיית גיבוי Finder/iTunes
3. מחפש דומיינים, אימיילים, שמות תהליכים/קבצים חשודים ופרופילי MDM
4. מפיק דוח בעברית

## הרצה מהירה על Mac (מקומי)

```bash
git clone https://github.com/mkab14/Mkab1.git
cd Mkab1
git checkout cursor/iphone-spyware-scanner-35f9
chmod +x scripts/run_on_mac.sh
./scripts/run_on_mac.sh
```

הסקריפט מתקין תלויות, מוריד IOCs, מוצא גיבוי תחת  
`~/Library/Application Support/MobileSync/Backup/` וסורק אותו.

## התקנה ידנית

```bash
pip3 install -r requirements.txt
```

## שימוש

### מצב בוט אינטראקטיבי

```bash
python3 -m iphone_spyware_bot
```

### הורדת אינדיקטורים

```bash
python3 -m iphone_spyware_bot download-iocs
```

### סריקת גיבוי

```bash
python3 -m iphone_spyware_bot scan /path/to/Backup/<UDID> -o ./reports
```

### גיבוי מוצפן — פיענוח ואז סריקה

```bash
pip3 install --user mvt
export PATH="$HOME/Library/Python/3.9/bin:$PATH"   # אם mvt-ios לא נמצא

cd ~/Mkab1
git pull
python3 -m iphone_spyware_bot decrypt \
  "/Users/meidancabessa/Library/Application Support/MobileSync/Backup/00008150-001E1D800A63401C" \
  -d ./decrypted_backup \
  --scan
```

הסיסמה תוזן במסוף (לא נשמרת בדוח).  
לחלופין: ב-Finder בטלו זמנית "Encrypt local backup", צרו גיבוי חדש, וסרקו אותו.

## איך יוצרים גיבוי

1. חברו את האייפון למחשב
2. ב-macOS: Finder → המכשיר → **גבה עכשיו** (גיבוי למחשב זה)
3. ב-Windows: iTunes → סיכום → גיבוי מקומי
4. מיקום נפוץ:
   - macOS: `~/Library/Application Support/MobileSync/Backup/`
   - Windows: `%AppData%\Apple Computer\MobileSync\Backup\`
5. העתיקו את תיקיית ה-UDID והריצו `scan`

אם הגיבוי מוצפן — יש לפענח קודם (למשל עם `mvt-ios decrypt-backup`) או ליצור גיבוי זמני לא מוצפן.

## מגבלות

- תוצאה נקייה **לא מוכיחה** שהמכשיר בטוח
- IOCs ציבוריים לא מכסים את כל הרוגלות / הגרסאות החדשות
- חשד ממשי? פנו ל-[Access Now Helpline](https://www.accessnow.org/help/) או [Amnesty Security Lab](https://securitylab.amnesty.org/get-help/)

## בדיקות

```bash
python3 scripts/make_fixture.py
python3 -m unittest tests.test_scanner -v
```

## רישיון

לשימוש הגנתי אישי. האינדיקטורים הציבוריים שייכים למקורותיהם (Amnesty וכו') תחת הרישיונות שלהם.
