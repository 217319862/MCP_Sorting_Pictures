import json
import shutil
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image
from hachoir.parser import createParser
from hachoir.metadata import extractMetadata
from pyluach import dates
import re
from datetime import date, datetime, timedelta
import os
# ← כאן משנים לנתיב של תיקיית היעד אצלך
# ---------- הגדרות (מגיעות ממשתני סביבה, עם ברירות מחדל כלליות) ----------

# לאן מסדרים את הקבצים
OUTPUT_ROOT = Path(os.environ.get(
    "PHOTO_OUTPUT_ROOT",
    str(Path.home() / "Pictures" / "SortedPhotos")))

# מאילו תיקיות מותר לקרוא. כמה נתיבים מפרידים ב-; (ב-Windows)
ALLOWED_INPUT_ROOTS = [
    Path(p) for p in os.environ.get(
        "PHOTO_ALLOWED_INPUTS",
        str(Path.home() / "Pictures")).split(os.pathsep)
    if p.strip()
]


def is_allowed_input(folder: Path) -> bool:
    """בודקת שהתיקייה נמצאת בתוך אחת מהתיקיות המותרות (וחוסמת ../)."""
    resolved = folder.resolve()
    return any(resolved == r.resolve() or r.resolve() in resolved.parents
               for r in ALLOWED_INPUT_ROOTS)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".tiff"}
VIDEO_EXTS = {".mp4", ".mov"}
MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS
# ימים שידוע שהתאריך בהם שגוי (למשל שעון מצלמה לא מכוון).
UNRELIABLE_DATES = set()     # ריק: לא פוסלים שום תאריך
MIN_YEAR = 1995       # תאריך לפני זה נחשב לא אמין
MIN_EVENT_SIZE = 3    # אירוע עם פחות קבצים לא מקבל תיקייה משלו
USE_MTIME_FALLBACK = True    # קובץ בלי EXIF ← תאריך שינוי (מסומן בתצוגה המקדימה)

LOG_FILE = Path(__file__).parent / "sort_log.json"
PENDING_FILE = Path(__file__).parent / "pending_plan.json"

MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני",
          "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]

HEB_MONTHS = ["תשרי", "חשוון", "כסלו", "טבת", "שבט", "אדר",
              "ניסן", "אייר", "סיוון", "תמוז", "אב", "אלול"]
HEB_MONTHS_LEAP = ["תשרי", "חשוון", "כסלו", "טבת", "שבט", "אדר א׳", "אדר ב׳",
                   "ניסן", "אייר", "סיוון", "תמוז", "אב", "אלול"]


# ---------- קריאת תאריכים ----------

def is_valid(d: datetime) -> bool:
    return MIN_YEAR <= d.year <= datetime.now().year + 1


def read_exif_date(path: Path) -> datetime | None:
    try:
        with Image.open(path) as img:
            exif = img.getexif()
            # 36867 = שעת הצילום המקורית, 306 = תאריך כללי
            raw = exif.get_ifd(0x8769).get(36867) or exif.get_ifd(0x8769).get(36868)
            if raw:
                return datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass
    return None


def read_video_date(path: Path) -> datetime | None:
    try:
        parser = createParser(str(path))
        if parser:
            with parser:
                meta = extractMetadata(parser)
            if meta and meta.has("creation_date"):
                return meta.get("creation_date")
    except Exception:
        pass
    return None

def read_filename_date(path: Path) -> datetime | None:
    """IMG-20250110-WA0003.jpg ← 10.1.2025   PXL_20250110_123456.jpg ← גם שעה"""
    m = re.search(r"(20\d{2})(\d{2})(\d{2})(?:[_-]?(\d{2})(\d{2})(\d{2}))?", path.stem)
    if not m:
        return None
    h, mi, s = (int(m[4]), int(m[5]), int(m[6])) if m[4] else (12, 0, 0)
    try:
        return datetime(int(m[1]), int(m[2]), int(m[3]), h, mi, s)
    except ValueError:
        return None

def get_media_date(path: Path) -> tuple[datetime | None, str]:
    """מחזיר (תאריך, מקור). מקורות: exif / video_meta / filename / mtime / none.
    none רק כשאין שום תאריך סביר (למשל 1980)."""
    if path.suffix.lower() in VIDEO_EXTS:
        d, source = read_video_date(path), "video_meta"
    else:
        d, source = read_exif_date(path), "exif"

    if not (d and is_valid(d)):
        d, source = read_filename_date(path), "filename"
    if not (d and is_valid(d)) and USE_MTIME_FALLBACK:
        d, source = datetime.fromtimestamp(path.stat().st_mtime), "mtime"
    if not (d and is_valid(d)):
        return None, "none"

    if d.date() in UNRELIABLE_DATES:
        return None, "none"
    return d, source
# ---------- תאריך עברי ----------

def heb_letters(n: int) -> str:
    """787 ← תשפ״ז"""
    out = ""
    for val, ch in [(400, "ת"), (300, "ש"), (200, "ר"), (100, "ק"), (90, "צ"),
                    (80, "פ"), (70, "ע"), (60, "ס"), (50, "נ"), (40, "מ"),
                    (30, "ל"), (20, "כ"), (10, "י"), (9, "ט"), (8, "ח"),
                    (7, "ז"), (6, "ו"), (5, "ה"), (4, "ד"), (3, "ג"),
                    (2, "ב"), (1, "א")]:
        while n >= val:
            out += ch
            n -= val
    out = out.replace("יה", "טו").replace("יו", "טז")
    return out + "׳" if len(out) == 1 else out[:-1] + "״" + out[-1]


def hebrew_parts(d: datetime) -> tuple[int, int, int, str]:
    """מחזירה (שנה, מיקום החודש מתשרי, יום, שם החודש)."""
    h = dates.HebrewDate.from_pydate(d.date())
    leap = (7 * h.year + 1) % 19 < 7           # שנה מעוברת
    names = HEB_MONTHS_LEAP if leap else HEB_MONTHS
    pos = (h.month - 7) % (13 if leap else 12)  # 0 = תשרי
    return h.year, pos, h.day, names[pos]


# ---------- שמות תיקיות ----------

def month_folder(d: datetime, calendar: str = "gregorian") -> Path:
    """תמונות/2026/11-נובמבר   או   תמונות/תשפ״ז/02-חשוון"""
    if calendar == "hebrew":
        year, pos, _, name = hebrew_parts(d)
        return OUTPUT_ROOT / heb_letters(year % 1000) / f"{pos + 1:02d}-{name}"
    return OUTPUT_ROOT / str(d.year) / f"{d.month:02d}-{MONTHS[d.month - 1]}"


def event_label(start: datetime, n: int, count: int, calendar: str) -> str:
    suffix = "" if n == 1 else f" {n}"
    if calendar == "hebrew":
        _, _, day, name = hebrew_parts(start)
        return f"{day:02d}-{name}_אירוע{suffix} ({count} תמונות)"
    return f"{start:%Y-%m-%d}_אירוע{suffix} ({count} תמונות)"


# ---------- מצב 1: לפי חודש ----------

def build_month_plan(folder: Path, calendar: str = "gregorian") -> tuple[list[dict], int]:
    """בונה רשימת העברות לפי חודש. לא מזיז כלום."""
    plan = []
    skipped = 0   # קבצים שאינם תמונות או סרטונים
    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        if f.suffix.lower() not in MEDIA_EXTS:
            skipped += 1   # לא נוגעים בקבצים אחרים
            continue
        date, source = get_media_date(f)
        if date is None:
            target = OUTPUT_ROOT / "לבדיקה" / f.name
        else:
            target = month_folder(date, calendar) / f.name
        plan.append({"file": f.name, "from": str(f), "to": str(target),
                     "date_source": source, "event": None})
    return plan, skipped


# ---------- מצב 2: לפי אירועים ----------

def build_events_plan(folder: Path, gap_hours: float = 6,
                      calendar: str = "gregorian") -> tuple[list[dict], int]:
    """מקבצת קבצים לאירועים לפי פער זמן. לא מזיזה כלום."""
    plan = []
    items = []   # (תאריך, קובץ, מקור) רק לקבצים עם תאריך אמין
    skipped = 0

    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        if f.suffix.lower() not in MEDIA_EXTS:
            skipped += 1
            continue
        date, source = get_media_date(f)
        if date is None:  # בלי תאריך אמין ← לבדיקה
            plan.append({"file": f.name, "from": str(f),
                         "to": str(OUTPUT_ROOT / "לבדיקה" / f.name),
                         "date_source": "none", "event": None})
        else:
            items.append((date, f, source))

    # 1. ממיינים לפי שעת הצילום
    items.sort(key=lambda x: x[0])

    # 2. בודקים את הפער מהקובץ הקודם: פער גדול ← אירוע חדש
    events, current = [], []
    for item in items:
        if current and item[0] - current[-1][0] > timedelta(hours=gap_hours):
            events.append(current)
            current = []
        current.append(item)
    if current:
        events.append(current)

    # 3. שם ויעד לכל אירוע
    day_counter = Counter()   # שני אירועים באותו יום ← מספור
    for ev in events:
        start = ev[0][0]
        if len(ev) >= MIN_EVENT_SIZE:
            day_counter[start.date()] += 1
            name = event_label(start, day_counter[start.date()], len(ev), calendar)
            target_dir = month_folder(start, calendar) / name
        else:
            name = None       # אירוע קטן ← תיקיית החודש הכללית
            target_dir = None

        for date, f, source in ev:
            dest_dir = target_dir if target_dir else month_folder(date, calendar)
            plan.append({"file": f.name, "from": str(f), "to": str(dest_dir / f.name),
                         "date_source": source, "event": name})
    return plan, skipped


def build_plan(folder: Path, mode: str, gap_hours: float = 6,
               calendar: str = "gregorian"):
    if mode == "events":
        return build_events_plan(folder, gap_hours, calendar)
    return build_month_plan(folder, calendar)


# ---------- שמירה, ביצוע וביטול ----------

def unique_path(dest: Path) -> Path:
    """אין דריסה: IMG_1.jpg ← IMG_1_2.jpg ← IMG_1_3.jpg"""
    if not dest.exists():
        return dest
    i = 2
    while True:
        candidate = dest.with_name(f"{dest.stem}_{i}{dest.suffix}")
        if not candidate.exists():
            return candidate
        i += 1


def save_pending(folder: Path, mode: str, gap_hours: float,
                 plan: list[dict], calendar: str = "gregorian") -> None:
    """נקראת מהתצוגה המקדימה ושומרת מה שהוצג למשתמשת."""
    data = {"folder": str(folder), "mode": mode, "gap_hours": gap_hours,
            "calendar": calendar, "plan": plan}
    PENDING_FILE.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def apply_plan(folder: Path, mode: str, gap_hours: float,
               calendar: str = "gregorian") -> list[dict] | None:
    """מבצעת את התוכנית השמורה. None אם לא הייתה תצוגה מקדימה תואמת."""
    if not PENDING_FILE.exists():
        return None
    data = json.loads(PENDING_FILE.read_text(encoding="utf-8"))
    if (data["folder"], data["mode"], data["gap_hours"], data.get("calendar")) != \
            (str(folder), mode, gap_hours, calendar):
        return None

    moves, errors = [], []
    for m in data["plan"]:
        src = Path(m["from"])
        if not src.exists():
            continue
        dest = unique_path(Path(m["to"]))
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.move(str(src), str(dest))
        except OSError as e:               # קובץ פתוח, אין הרשאה, וכו'
            errors.append(f"{src.name}: {e.strerror}")
            continue
        moves.append({"from": str(src), "to": str(dest)})

    # הלוג: כל מה שהוזז, כדי שאפשר יהיה לבטל
    LOG_FILE.write_text(
        json.dumps({"time": datetime.now().isoformat(), "moves": moves},
                   ensure_ascii=False, indent=1),
        encoding="utf-8")
    PENDING_FILE.unlink()      # אי אפשר להפעיל את אותה תוכנית פעמיים
    return moves, errors


def undo_last_sort() -> dict | None:
    """מחזירה את הקבצים למקום לפי הלוג. None אם אין מה לבטל."""
    if not LOG_FILE.exists():
        return None
    data = json.loads(LOG_FILE.read_text(encoding="utf-8"))
    restored, problems = 0, []

    for m in reversed(data["moves"]):
        current, original = Path(m["to"]), Path(m["from"])
        if not current.exists():
            problems.append(f"{current.name} לא נמצא ביעד")
            continue
        original = unique_path(original)   # גם כאן לא דורסים
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(current), str(original))
        restored += 1

    # מנקים תיקיות שהתרוקנו (rmdir מוחק רק תיקייה ריקה)
    for m in data["moves"]:
        d = Path(m["to"]).parent
        while d != OUTPUT_ROOT and OUTPUT_ROOT in d.parents:
            try:
                d.rmdir()
            except OSError:
                break
            d = d.parent

    LOG_FILE.unlink()
    return {"restored": restored, "problems": problems[:20]}
def rename_event_folder(old_name: str, new_name: str) -> dict:
    """משנה את החלק האמצעי בשם תיקיית אירוע, בתוך OUTPUT_ROOT בלבד."""
    if not new_name.strip() or any(c in new_name for c in '\\/:*?"<>|'):
        return {"ok": False, "error": {
            "code": "BAD_NAME",
            "hint": 'השם ריק או כולל תו אסור: \\ / : * ? " < > |'}}

    # תיקיות אירוע נמצאות תמיד ברמה השלישית: שנה / חודש / אירוע
    matches = [d for d in OUTPUT_ROOT.glob("*/*/*")
               if d.is_dir() and old_name in d.name]
    if not matches:
        return {"ok": False, "error": {
            "code": "EVENT_NOT_FOUND",
            "hint": "לא נמצאה תיקיית אירוע עם השם הזה. אפשר לכתוב חלק מהשם, למשל התאריך."}}
    if len(matches) > 1:
        return {"ok": False, "error": {
            "code": "AMBIGUOUS_NAME",
            "hint": "נמצאו כמה תיקיות: " + ", ".join(d.name for d in matches[:10])}}

    old = matches[0]
    prefix = old.name.split("_")[0]                 # התאריך בתחילת השם
    count = old.name[old.name.rfind(" ("):] if old.name.endswith(")") else ""
    new = old.with_name(f"{prefix}_{new_name.strip()}{count}")
    if new.exists():
        return {"ok": False, "error": {
            "code": "NAME_EXISTS", "hint": "כבר קיימת תיקייה בשם הזה."}}
    old.rename(new)

    # מעדכנים את הלוג, כדי ש-undo_last ימשיך לעבוד אחרי שינוי השם
    if LOG_FILE.exists():
        data = json.loads(LOG_FILE.read_text(encoding="utf-8"))
        for m in data["moves"]:
            if m["to"].startswith(str(old) + "\\"):
                m["to"] = str(new) + m["to"][len(str(old)):]
        LOG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1),
                            encoding="utf-8")
    return {"ok": True, "old": old.name, "new": new.name}