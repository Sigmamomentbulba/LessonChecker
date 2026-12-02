import json
import re
from datetime import datetime, time, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen, Request
#s
SPREADSHEET_ID = "1xzpX5Gq6y6-f2HpEIo5TtS1loRUcZwPEVSNh7-VhWQU"
WEEKDAY_MAP = {0: "понедельник", 1: "вторник", 2: "среда",
               3: "четверг", 4: "пятница", 5: None, 6: None}
CLASS_MARKERS = {"5А", "5И", "8А", "8И", "9А", "9И", "10И", "11И",
                 "6А", "6Б", "6И", "7А", "7Б", "7И", "2 СМЕНА"}


def api_get_sheets(spreadsheet_id, api_key):
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}"
           f"?fields=sheets.properties&key={api_key}")
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    return [{"sheetId": s.get("properties", {}).get("sheetId"),
             "title": s.get("properties", {}).get("title", "")}
            for s in data.get("sheets", [])]


def api_get_values(spreadsheet_id, sheet_title, api_key):
    url = (f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}"
           f"/values/{urlencode({'': sheet_title})[1:]}"
           f"?majorDimension=ROWS&key={api_key}")
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=20) as r:
        return json.loads(r.read().decode("utf-8")).get("values", [])


def find_sheet_for_weekday(sheets, weekday):
    cands = [s for s in sheets if weekday in s["title"].lower()]
    if not cands:
        return None
    def d(t):
        m = re.search(r"(\d{1,2})\.(\d{1,2})", t)
        return (int(m.group(2)), int(m.group(1))) if m else (0, 0)
    cands.sort(key=lambda s: d(s["title"]), reverse=True)
    return cands[0]["title"]


def find_bells_sheet(sheets):
    for s in sheets:
        if "звон" in s["title"].lower():
            return s["title"]
    return None


def _norm_time(cell):
    if not cell:
        return None
    s = str(cell).strip().replace(".", ":").replace(",", ":")
    m = re.fullmatch(r"(\d{1,2}):(\d{1,2})(?::\d{1,2})?", s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return None
    return f"{h:02d}:{mi:02d}"


def _norm_room(cell):
    s = str(cell or "").strip()
    if not s:
        return "—"
    try:
        f = float(s)
        return str(int(f)) if f.is_integer() else s
    except ValueError:
        return s


def parse_bells(rows):
    out = []
    for row in rows:
        if not row or not str(row[0]).strip():
            continue
        label = str(row[0]).lower()
        if "урок" in label and "смена" not in label:
            s = _norm_time(row[1]) if len(row) > 1 else None
            e = _norm_time(row[2]) if len(row) > 2 else None
            if s and e:
                out.append((datetime.strptime(s, "%H:%M").time(),
                            datetime.strptime(e, "%H:%M").time()))
    return out


def parse_class_schedule(rows, class_name):
    start = None
    for i, row in enumerate(rows):
        if len(row) > 1 and str(row[1]).strip() == class_name:
            start = i
            break
    if start is None:
        return []
    lessons = []
    for row in rows[start + 1:]:
        r = (row + ["", "", ""])[:3]
        t, subj, room = str(r[0]).strip(), str(r[1]).strip(), str(r[2]).strip()
        other = [str(c).strip() for c in row
                 if str(c).strip() in CLASS_MARKERS and str(c).strip() != class_name]
        if other:
            break
        if t == "№" or subj.lower() == "предмет" or room.lower() == "каб":
            continue
        if not subj:
            continue
        lessons.append({"num": len(lessons) + 1, "time": _norm_time(t),
                        "subject": subj, "room": _norm_room(room)})
    return lessons


def compute_status(now, bells, lessons):
    if not lessons:
        return ("empty", "На сегодня уроков нет 🎉", None, None)
    pairs = []
    for lesson in lessons:
        if not lesson["time"]:
            continue
        st = datetime.strptime(lesson["time"], "%H:%M").time()
        en = next((e for s, e in bells if s == st), None)
        if en is None:
            en = (datetime.combine(datetime.today(), st) + timedelta(minutes=45)).time()
        pairs.append((lesson, st, en))
    if not pairs:
        return ("empty", "Не удалось определить время уроков.", None, None)

    first_start, last_end = pairs[0][1], pairs[-1][2]
    if now < first_start:
        return ("before",
                f"Уроки ещё не начались. Первый — в {first_start.strftime('%H:%M')}.",
                None, pairs[0][0])
    for i, (lesson, st, en) in enumerate(pairs):
        if st <= now <= en:
            nxt = pairs[i + 1][0] if i + 1 < len(pairs) else None
            return ("lesson",
                    f"Сейчас идёт {i+1}-й урок: {lesson['subject']} "
                    f"(каб. {lesson['room']}), до {en.strftime('%H:%M')}.",
                    lesson, nxt)
        if i + 1 < len(pairs):
            nst = pairs[i + 1][1]
            if en < now < nst:
                nxt = pairs[i + 1][0]
                return ("break",
                        f"Перемена. Следующий — {i+2}-й урок: {nxt['subject']} "
                        f"(каб. {nxt['room']}) в {nst.strftime('%H:%M')}.",
                        None, nxt)
    return ("after",
            f"Уроки закончились (последний — до {last_end.strftime('%H:%M')}).",
            None, None)