from collections import Counter
from pathlib import Path

from mcp.server import MCPServer
from sorter import build_plan, save_pending, apply_plan, undo_last_sort, is_allowed_input
from sorter import (build_plan, save_pending, apply_plan, undo_last_sort,
                    rename_event_folder)
from typing import Literal
mcp = MCPServer("photo-sorter")


@mcp.tool()
def preview_sort(folder: str, mode: Literal["month", "events"] = "month", gap_hours: float = 6,
                 calendar: Literal["gregorian", "hebrew"] = "gregorian") -> dict:
    """תצוגה מקדימה של סידור תמונות וסרטונים. לא מזיז שום קובץ.

    Use when: המשתמשת מבקשת לסדר תמונות, לפני כל העברה בפועל.
    Args:
        folder: נתיב מלא לתיקיית הקלט.
        mode: "month" (לפי חודש, ברירת מחדל) או "events" (לפי אירועים).
        gap_hours: רק ב-events. פער מקסימלי בשעות בין שני קבצים
            באותו אירוע. ברירת מחדל 6. לטיול של כמה ימים מומלץ 12.
        calendar: "gregorian" (לועזי, ברירת מחדל) או "hebrew" (תאריך עברי).
            להשתמש ב-hebrew כשהמשתמשת מבקשת לסדר לפי תאריך עברי.
    Returns: ok, מספר קבצים, ספירה לפי תיקיית יעד, רשימת אירועים,
        קבצים שנפלו לגיבוי תאריך שינוי, וקבצים שדורשים בדיקה ידנית.
    """
    path = Path(folder)
    if not path.is_dir():
        return {"ok": False, "error": {
            "code": "FOLDER_NOT_FOUND",
            "hint": "בדקי שהנתיב נכון ושהתיקייה קיימת."}}
    if not is_allowed_input(path):
        return {"ok": False, "error": {
            "code": "FOLDER_NOT_ALLOWED",
            "hint": "התיקייה הזו לא ברשימת התיקיות המותרות."}}
    if mode not in ("month", "events"):
        return {"ok": False, "error": {
            "code": "BAD_MODE",
            "hint": "mode חייב להיות 'month' או 'events'."}}
    if calendar not in ("gregorian", "hebrew"):
        return {"ok": False, "error": {
            "code": "BAD_CALENDAR",
            "hint": "calendar חייב להיות 'gregorian' או 'hebrew'."}}
    if gap_hours <= 0:
        return {"ok": False, "error": {
            "code": "BAD_GAP",
            "hint": "gap_hours חייב להיות מספר חיובי, למשל 6 או 12."}}

    plan, skipped = build_plan(path, mode, gap_hours, calendar)
    save_pending(path, mode, gap_hours, plan, calendar)  # apply_sort יבצע בדיוק את מה שהוצג

    by_folder = Counter(str(Path(m["to"]).parent) for m in plan)
    fallback = [m["file"] for m in plan if m["date_source"] == "mtime"]
    to_check = [m["file"] for m in plan if m["date_source"] == "none"]
    events = sorted({m["event"] for m in plan if m.get("event")})

    LIMITS = {"events": 30, "examples": 20, "fallback": 50, "check": 50, "folders": 50}

    return {
        "ok": True,
        "mode": mode,
        "calendar": calendar,
        "gap_hours": gap_hours if mode == "events" else None,
        "total_files": len(plan),
        "skipped_non_media": skipped,
        "by_folder": dict(list(by_folder.items())[:LIMITS["folders"]]),
        "events": events[:LIMITS["events"]],
        "examples": plan[:LIMITS["examples"]],
        "used_file_date_fallback": fallback[:LIMITS["fallback"]],
        "need_manual_check": to_check[:LIMITS["check"]],
        "truncated": {
            "by_folder": len(by_folder) > LIMITS["folders"],
            "events": len(events) > LIMITS["events"],
            "examples": len(plan) > LIMITS["examples"],
            "used_file_date_fallback": len(fallback) > LIMITS["fallback"],
            "need_manual_check": len(to_check) > LIMITS["check"],
        },
        "counts": {"used_file_date_fallback": len(fallback),
                   "need_manual_check": len(to_check),
                   "events": len(events)},
    }


@mcp.tool()
def apply_sort(folder: str, mode: Literal["month", "events"] = "month", gap_hours: float = 6,
               calendar: Literal["gregorian", "hebrew"] = "gregorian") -> dict:
    """מעביר את הקבצים בפועל, לפי התצוגה המקדימה האחרונה.

    Use when: רק אחרי ש-preview_sort הוצג והמשתמשת אישרה במפורש.
    אסור להפעיל בלי אישור. השתמשי באותם folder, mode, gap_hours
    ו-calendar כמו בתצוגה המקדימה.
    Returns: ok, כמה קבצים הועברו, ופירוט לפי תיקיית יעד.
    """
    path = Path(folder)
    if not path.is_dir():
        return {"ok": False, "error": {
            "code": "FOLDER_NOT_FOUND",
            "hint": "בדקי שהנתיב נכון."}}
    if not is_allowed_input(path):
        return {"ok": False, "error": {
            "code": "FOLDER_NOT_ALLOWED",
            "hint": "התיקייה הזו לא ברשימת התיקיות המותרות."}}
    result = apply_plan(path, mode, gap_hours, calendar)
    if result is None:
        return {"ok": False, "error": {
            "code": "NO_MATCHING_PREVIEW",
            "hint": "קודם להריץ preview_sort עם אותם folder, mode, gap_hours ו-calendar."}}
    moves, errors = result
    by_folder = Counter(str(Path(m["to"]).parent) for m in moves)
    return {"ok": True, "moved": len(moves),
            "by_folder": dict(list(by_folder.items())[:50]),
            "failed": errors[:20],
            "truncated": {"by_folder": len(by_folder) > 50,
                          "failed": len(errors) > 20},
            "failed_count": len(errors)}

@mcp.tool()
def undo_last() -> dict:
    """מבטל את הסידור האחרון ומחזיר את הקבצים למקומם לפי הלוג.

    Use when: המשתמשת מבקשת לבטל או להחזיר את הסידור האחרון.
    Returns: ok, כמה קבצים הוחזרו, ובעיות אם היו.
    """
    result = undo_last_sort()
    if result is None:
        return {"ok": False, "error": {
            "code": "NOTHING_TO_UNDO",
            "hint": "אין סידור אחרון לבטל."}}
    return {"ok": True, **result}

@mcp.tool()
def rename_event(old_name: str, new_name: str) -> dict:
    """משנה שם של תיקיית אירוע שכבר נוצרה בסידור.

    Use when: המשתמשת מבקשת לשנות שם של אירוע.
    Args:
        old_name: חלק מהשם הנוכחי, למשל התאריך "2025-08-10".
        new_name: השם החדש לאירוע, בלי התאריך ובלי מספר התמונות.
    Returns: ok, השם הישן והחדש, או שגיאה עם הסבר.
    """
    return rename_event_folder(old_name, new_name)
if __name__ == "__main__":
    mcp.run()  # stdio כברירת מחדל