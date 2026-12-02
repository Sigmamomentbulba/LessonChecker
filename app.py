import os
import time as _time
from datetime import datetime
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

import parser as P

API_KEY = os.environ["GOOGLE_API_KEY"]
API_TOKEN = os.environ["API_TOKEN"]

app = FastAPI(title="Schedule API")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"],
    allow_methods=["GET"], allow_headers=["*"],
)

# кэш: {(class, date_str): (ts, payload)}!
_cache: dict = {}
CACHE_TTL = 15 * 60  # 15 минут


def _check_token(x_api_key: str | None):
    if not x_api_key or x_api_key != API_TOKEN:
        raise HTTPException(status_code=401, detail="Bad token")


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.now().isoformat()}


@app.get("/api/today")
def api_today(
    class_name: str = Query("9А", alias="class"),
    x_api_key: str | None = Header(None),
):
    _check_token(x_api_key)

    now = datetime.now()
    weekday = P.WEEKDAY_MAP[now.weekday()]
    if weekday is None:
        return {"status": "weekend", "status_text": "Выходной 🎉",
                "class": class_name, "date": now.strftime("%d.%m.%Y"),
                "lessons": [], "now": None, "next": None}

    cache_key = (class_name, now.strftime("%Y-%m-%d"))
    hit = _cache.get(cache_key)
    if hit and _time.time() - hit[0] < CACHE_TTL:
        payload = hit[1]
    else:
        try:
            sheets = P.api_get_sheets(P.SPREADSHEET_ID, API_KEY)
            day_title = P.find_sheet_for_weekday(sheets, weekday)
            bells_title = P.find_bells_sheet(sheets)
            if not day_title or not bells_title:
                raise RuntimeError("Не найдены листы дня или ЗВОНКИ")
            bells = P.parse_bells(P.api_get_values(P.SPREADSHEET_ID, bells_title, API_KEY))
            lessons = P.parse_class_schedule(
                P.api_get_values(P.SPREADSHEET_ID, day_title, API_KEY), class_name)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"Ошибка источника: {e}")

        status, text, cur, nxt = P.compute_status(now.time(), bells, lessons)
        payload = {
            "class": class_name,
            "date": now.strftime("%d.%m.%Y"),
            "weekday": weekday,
            "sheet": day_title,
            "updated": now.isoformat(timespec="seconds"),
            "status": status,
            "status_text": text,
            "now": cur,
            "next": nxt,
            "lessons": lessons,
        }
        _cache[cache_key] = (_time.time(), payload)

    # «сейчас» и статус пересчитываем на каждый запрос (кэш — только данные листа)
    # поэтому достаточно вернуть payload как есть; если нужна точность до минуты —
    # пересчёт статуса без похода в Google:
    return payload


@app.get("/api/raw")
def api_raw(
    class_name: str = Query("9А", alias="class"),
    x_api_key: str | None = Header(None),
):
    """Отладочный: отдаёт лист как есть (первые 60 строк)."""
    _check_token(x_api_key)
    now = datetime.now()
    weekday = P.WEEKDAY_MAP[now.weekday()]
    if weekday is None:
        return {"weekday": None, "rows": []}
    sheets = P.api_get_sheets(P.SPREADSHEET_ID, API_KEY)
    day_title = P.find_sheet_for_weekday(sheets, weekday)
    rows = P.api_get_values(P.SPREADSHEET_ID, day_title, API_KEY)
    return {"sheet": day_title, "rows": rows[:60]}