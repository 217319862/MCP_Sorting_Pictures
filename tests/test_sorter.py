"""בדיקות אוטומטיות ללוגיקה של מסדר התמונות.

הרצה מתיקיית הפרויקט:  python -m pytest -v
"""
import os
from datetime import datetime
from pathlib import Path

import pytest

import sorter


def make_file(path: Path, when: datetime) -> Path:
    """יוצר קובץ ריק וקובע לו תאריך שינוי (הגיבוי כשאין EXIF)."""
    path.write_bytes(b"x")
    ts = when.timestamp()
    os.utime(path, (ts, ts))
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    """מפנה את כל הנתיבים של השרת לתיקיית בדיקה זמנית, כדי לא לגעת בקבצים אמיתיים."""
    inbox = tmp_path / "in"
    inbox.mkdir()
    monkeypatch.setattr(sorter, "OUTPUT_ROOT", tmp_path / "out")
    monkeypatch.setattr(sorter, "LOG_FILE", tmp_path / "log.json")
    monkeypatch.setattr(sorter, "PENDING_FILE", tmp_path / "pending.json")
    monkeypatch.setattr(sorter, "USE_MTIME_FALLBACK", True)
    return inbox


# ---------- תאריכים ושמות ----------

def test_filename_date_whatsapp_and_pixel():
    assert sorter.read_filename_date(Path("IMG-20250110-WA0003.jpg")) == datetime(2025, 1, 10, 12, 0, 0)
    assert sorter.read_filename_date(Path("PXL_20250110_123456.jpg")) == datetime(2025, 1, 10, 12, 34, 56)
    assert sorter.read_filename_date(Path("IMG_1968.JPG")) is None


def test_is_valid_rejects_1980():
    assert not sorter.is_valid(datetime(1980, 1, 1))
    assert sorter.is_valid(datetime(2025, 8, 10))


def test_month_folder_gregorian(env):
    expected = sorter.OUTPUT_ROOT / "2026" / "11-נובמבר"
    assert sorter.month_folder(datetime(2026, 11, 7)) == expected


def test_hebrew_year_letters():
    assert sorter.heb_letters(787) == "תשפ״ז"


def test_unique_path_never_overwrites(tmp_path):
    existing = tmp_path / "IMG_1.jpg"
    existing.write_bytes(b"x")
    assert sorter.unique_path(existing).name == "IMG_1_2.jpg"


# ---------- בניית תוכנית ----------

def test_month_plan_skips_non_media(env):
    make_file(env / "a.jpg", datetime(2025, 3, 1, 10, 0))
    make_file(env / "notes.txt", datetime(2025, 3, 1, 10, 0))
    plan, skipped = sorter.build_month_plan(env)
    assert len(plan) == 1
    assert skipped == 1


def test_events_gap_and_small_event(env):
    # שלושה קבצים בטווח של שעה = אירוע אחד
    for i, minute in enumerate((0, 30, 59)):
        make_file(env / f"a{i}.jpg", datetime(2025, 3, 1, 10, minute))
    # קובץ בודד למחרת = אירוע קטן, ללא תיקייה משלו
    make_file(env / "lonely.jpg", datetime(2025, 3, 2, 20, 0))

    plan, _ = sorter.build_events_plan(env, gap_hours=6)
    events = {m["event"] for m in plan if m["event"]}
    assert len(events) == 1                       # רק האירוע הגדול קיבל שם
    lonely = next(m for m in plan if m["file"] == "lonely.jpg")
    assert lonely["event"] is None                # נכנס לתיקיית החודש
    assert Path(lonely["to"]).parent == sorter.month_folder(datetime(2025, 3, 2))


# ---------- ביצוע וביטול ----------

def test_apply_requires_matching_preview(env):
    make_file(env / "a.jpg", datetime(2025, 3, 1, 10, 0))
    assert sorter.apply_plan(env, "month", 6) is None   # לא הייתה תצוגה מקדימה


def test_apply_and_undo_roundtrip(env):
    f = make_file(env / "a.jpg", datetime(2025, 3, 1, 10, 0))
    plan, _ = sorter.build_plan(env, "month", 6)
    sorter.save_pending(env, "month", 6, plan)

    assert sorter.apply_plan(env, "month", 6) is not None
    assert not f.exists()                               # הקובץ הועבר
    assert Path(plan[0]["to"]).exists()

    result = sorter.undo_last_sort()
    assert result["restored"] == 1
    assert f.exists()                                   # חזר למקום
    assert not Path(plan[0]["to"]).exists()


# ---------- הגבלת נתיבים ----------

def test_allowed_input_roots(tmp_path, monkeypatch):
    allowed = tmp_path / "in"
    monkeypatch.setattr(sorter, "ALLOWED_INPUT_ROOTS", [allowed])
    assert sorter.is_allowed_input(allowed / "sub")
    assert not sorter.is_allowed_input(tmp_path / "other")
    assert not sorter.is_allowed_input(allowed / ".." / "other")   # ניסיון עקיפה עם ..



# ---------- mock: סדר עדיפויות של מקורות התאריך ----------

def test_date_priority_exif_then_filename_then_none(monkeypatch):
    monkeypatch.setattr(sorter, "USE_MTIME_FALLBACK", False)
    exif_date = datetime(2025, 3, 1, 9, 0)

    # 1. יש EXIF: הוא גובר על שם הקובץ
    monkeypatch.setattr(sorter, "read_exif_date", lambda p: exif_date)
    assert sorter.get_media_date(Path("IMG-20250110-WA0001.jpg")) == (exif_date, "exif")

    # 2. אין EXIF: משתמשים בתאריך משם הקובץ
    monkeypatch.setattr(sorter, "read_exif_date", lambda p: None)
    d, source = sorter.get_media_date(Path("IMG-20250110-WA0001.jpg"))
    assert source == "filename" and d.date() == datetime(2025, 1, 10).date()

    # 3. אין שום תאריך ואין גיבוי: none
    assert sorter.get_media_date(Path("IMG_1968.jpg")) == (None, "none")


# ---------- מסלולי כשל ----------

def test_rename_event_errors(env):
    assert sorter.rename_event_folder("x", "a/b")["error"]["code"] == "BAD_NAME"
    assert sorter.rename_event_folder("x", "  ")["error"]["code"] == "BAD_NAME"
    assert sorter.rename_event_folder("2099-01-01", "שם")["error"]["code"] == "EVENT_NOT_FOUND"


def test_undo_with_nothing_to_undo(env):
    assert sorter.undo_last_sort() is None


def test_apply_survives_file_that_vanished(env):
    f = make_file(env / "a.jpg", datetime(2025, 3, 1, 10, 0))
    plan, _ = sorter.build_plan(env, "month", 6)
    sorter.save_pending(env, "month", 6, plan)
    f.unlink()                                        # הקובץ נעלם אחרי התצוגה המקדימה
    assert sorter.apply_plan(env, "month", 6) is not None   # בלי קריסה


def test_undo_reports_missing_file(env):
    make_file(env / "a.jpg", datetime(2025, 3, 1, 10, 0))
    plan, _ = sorter.build_plan(env, "month", 6)
    sorter.save_pending(env, "month", 6, plan)
    sorter.apply_plan(env, "month", 6)
    Path(plan[0]["to"]).unlink()                      # מישהו מחק את הקובץ אחרי הסידור
    result = sorter.undo_last_sort()
    assert result["restored"] == 0
    assert len(result["problems"]) == 1


def test_corrupted_image_does_not_crash(tmp_path):
    bad = tmp_path / "broken.jpg"
    bad.write_bytes(b"not an image")
    assert sorter.read_exif_date(bad) is None
