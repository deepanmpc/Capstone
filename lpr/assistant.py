"""Natural-language access to the plate records.

Design rule: the language model never answers from its own knowledge. It only translates a question into a
small, validated query (the schema below); the database answers that query and the reply is written from the
rows. Every reply shows the interpreted query so the operator can see what was actually searched.

Two parsers produce the same query:
* ``rules`` - deterministic, offline, always available (keywords, plate patterns, state names, time phrases)
* ``model`` - an OpenAI-compatible chat model (vLLM / Ollama / LM Studio) asked for JSON only; its output is
  treated as untrusted data and validated field by field. On any failure the rule parser is used instead.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, time as dtime, timedelta, timezone

from . import grammar

IST = timezone(timedelta(hours=5, minutes=30))
INTENTS = ("search", "count", "last_seen", "repeat_visits", "alerts", "monitor")
STATUSES = ("accepted_fast", "fallback_resolved", "review_pending", "operator_corrected")


@dataclass
class Query:
    intent: str = "search"
    plate: str | None = None              # full or partial, normalised (A-Z0-9)
    state: str | None = None              # two-letter code, or "BH"
    status: list[str] = field(default_factory=list)
    direction: str | None = None          # entry | exit
    camera: str | None = None             # camera id
    start: str | None = None              # ISO 8601 with offset
    end: str | None = None
    hour_from: int | None = None          # time-of-day window in IST, 0-23 (end exclusive, may wrap midnight)
    hour_to: int | None = None
    min_visits: int | None = None
    list_type: str | None = None          # deny | watch (alerts)
    limit: int = 50

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], "")}

    def describe(self) -> list[str]:
        """Human-readable chips: what was understood."""
        out = [{"search": "Search passes", "count": "Count passes", "last_seen": "Last sighting",
                "repeat_visits": "Repeat visitors", "alerts": "Watchlist alerts", "monitor": "New watch rule"}[self.intent]]
        if self.plate:
            out.append(f"plate contains {self.plate}" if not grammar.parse(self.plate).valid else f"plate {grammar.format_plate(self.plate)}")
        if self.state:
            out.append("Bharat series" if self.state == "BH" else f"{grammar.STATES.get(self.state, self.state)} ({self.state})")
        if self.direction:
            out.append("entering" if self.direction == "entry" else "leaving")
        if self.status:
            names = {"accepted_fast": "fast path", "fallback_resolved": "fallback resolved", "review_pending": "needs review",
                     "operator_corrected": "operator verified"}
            out.append(", ".join(names[s] for s in self.status))
        if self.camera:
            out.append(f"camera {self.camera}")
        if self.start or self.end:
            f = lambda s: datetime.fromisoformat(s).astimezone(IST).strftime("%d %b %H:%M")
            out.append(f"{f(self.start) if self.start else 'start'} to {f(self.end) if self.end else 'now'} IST")
        if self.hour_from is not None or self.hour_to is not None:
            out.append(f"between {self.hour_from if self.hour_from is not None else 0:02d}:00 and {self.hour_to if self.hour_to is not None else 24:02d}:00 IST")
        if self.min_visits:
            out.append(f"at least {self.min_visits} visits")
        if self.list_type:
            out.append(f"{self.list_type}-list")
        return out


# ---------------------------------------------------------------------------------------------- validation
def validate(raw: dict, cameras: dict[str, str]) -> Query:
    """Turn untrusted parser output into a safe Query. Unknown or malformed fields are dropped."""
    q = Query()
    intent = str(raw.get("intent", "search")).lower()
    q.intent = intent if intent in INTENTS else "search"
    plate = grammar.normalise(str(raw.get("plate") or ""))
    q.plate = plate[:12] or None
    st = str(raw.get("state") or "").upper().strip()
    if st in grammar.STATES or st == "BH":
        q.state = st
    else:  # allow a state name
        for code, name in grammar.STATES.items():
            if st and st.lower() == name.lower():
                q.state = code
    status = raw.get("status") or []
    if isinstance(status, str):
        status = [status]
    q.status = [s for s in status if s in STATUSES]
    d = str(raw.get("direction") or "").lower()
    q.direction = d if d in ("entry", "exit") else None
    cam = str(raw.get("camera") or "")
    q.camera = cam if cam in cameras else next((cid for cid, n in cameras.items() if cam and cam.lower() in n.lower()), None)
    for k in ("start", "end"):
        v = raw.get(k)
        if v:
            try:
                dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
                setattr(q, k, (dt if dt.tzinfo else dt.replace(tzinfo=IST)).isoformat())
            except ValueError:
                pass
    for k in ("hour_from", "hour_to"):
        v = raw.get(k)
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            iv = int(v)
            if 0 <= iv <= 24:
                setattr(q, k, iv)
    mv = raw.get("min_visits")
    if isinstance(mv, (int, float)) or (isinstance(mv, str) and mv.isdigit()):
        q.min_visits = max(2, min(1000, int(mv)))
    lt = str(raw.get("list_type") or "").lower()
    q.list_type = lt if lt in ("deny", "watch") else None
    try:
        q.limit = max(1, min(200, int(raw.get("limit") or 50)))
    except (TypeError, ValueError):
        q.limit = 50
    if q.intent == "repeat_visits" and not q.min_visits:
        q.min_visits = 3
    return q


# ---------------------------------------------------------------------------------------------- rule parser
_PLATE_TOKEN = re.compile(r"\b(\d{2}\s?BH\s?\d{0,4}\s?[A-Z]{0,2}|[A-Z]{2}[\s-]?\d{1,2}(?:[\s-]?[A-Z]{1,3})?(?:[\s-]?\d{1,4})?)\b")
_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
              "twice": 2, "thrice": 3}


def _hour(h: str, ampm: str | None) -> int:
    v = int(h) % 24
    if ampm:
        ampm = ampm.lower()
        if ampm.startswith("p") and v < 12:
            v += 12
        if ampm.startswith("a") and v == 12:
            v = 0
    return v


def _day_bounds(day: datetime) -> tuple[datetime, datetime]:
    start = datetime.combine(day.date(), dtime(0), IST)
    return start, start + timedelta(days=1)


def parse_rules(text: str, cameras: dict[str, str], now: datetime | None = None) -> dict:
    now = (now or datetime.now(IST)).astimezone(IST)
    t = " " + text.strip() + " "
    low = t.lower()
    raw: dict = {}

    # intent
    if re.search(r"\b(alert|notify|tell|warn|ping) me\b|\blet me know\b|\bwatch (out )?for\b|\bkeep an eye\b", low):
        raw["intent"] = "monitor"
    elif re.search(r"\bhow many\b|\bcount\b|\bnumber of\b|\btotal\b", low):
        raw["intent"] = "count"
    elif re.search(r"\blast seen\b|\bwhen (was|did|is)\b|\blast time\b|\bmost recent(ly)?\b", low):
        raw["intent"] = "last_seen"
    elif re.search(r"\b(more than|at least|over|repeat(ed)?|frequent(ly)?|often|regular)\b.*\b(times?|visits?|visitors?)\b|\brepeat(ed)? visit", low):
        raw["intent"] = "repeat_visits"
    elif re.search(r"\balerts?\b|\bdeny[- ]?list(ed)?\b|\bwatch[- ]?list(ed)?\b|\bblacklist(ed)?\b|\bblocked vehicles?\b", low):
        raw["intent"] = "alerts"

    m = re.search(r"\b(?:more than|over)\s+(\d+|\w+)\s+times?\b", low)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1))
        if n:
            raw["min_visits"] = n + 1
    m = re.search(r"\bat least\s+(\d+|\w+)\s+(?:times?|visits?)\b", low) or re.search(r"\b(\d+|\w+)\s+(?:or more )?(?:times|visits)\b", low)
    if m and "min_visits" not in raw:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1))
        if n and n >= 2:
            raw["min_visits"] = n
    if "deny" in low or "blacklist" in low or "blocked" in low:
        raw["list_type"] = "deny"
    elif "watch list" in low or "watchlist" in low or "watch-list" in low:
        raw["list_type"] = "watch" if raw.get("intent") == "alerts" else None

    # plate (only tokens written in capitals, so words such as "up" or "an" are never read as state codes)
    for m in _PLATE_TOKEN.finditer(t):
        tok = grammar.normalise(m.group(1))
        has_digit = any(c.isdigit() for c in tok)
        if not has_digit:
            continue
        if tok[:2] in grammar.STATES or "BH" in tok[2:4]:
            raw["plate"] = tok
            break

    # state by name, by "<CODE> vehicles/plates", or Bharat series
    if re.search(r"\bbharat series\b|\bbh[- ]series\b|\bbh plates?\b", low):
        raw["state"] = "BH"
    for code, name in sorted(grammar.STATES.items(), key=lambda kv: -len(kv[1])):
        base = name.split(" (")[0].lower()
        if re.search(rf"\b{re.escape(base)}\b", low) and code != "TS":
            raw.setdefault("state", code)
            break
    m = re.search(r"\b([A-Z]{2})[- ](?:registered |registration )?(?:vehicles?|cars?|plates?|registered|bikes?|numbers?)\b", t)
    if m and m.group(1) in grammar.STATES:
        raw.setdefault("state", m.group(1))
    if raw.get("plate") and len(raw["plate"]) <= 2:
        raw.pop("plate")

    # status
    if re.search(r"\bneeds? (a )?review\b|\bpending\b|\bunreviewed\b|\bnot (yet )?reviewed\b|\breview queue\b|\buncertain\b", low):
        raw["status"] = ["review_pending"]
    elif re.search(r"\bfallback\b|\bvlm\b|\bescalated\b", low):
        raw["status"] = ["fallback_resolved"]
    elif re.search(r"\bcorrected\b|\bverified\b|\bconfirmed\b", low):
        raw["status"] = ["operator_corrected"]
    elif re.search(r"\bfast path\b|\bauto[- ]?accepted\b", low):
        raw["status"] = ["accepted_fast"]

    # direction
    if re.search(r"\b(enter(ed|ing|s)?|entr(y|ies)|came in|comes in|coming in|arriv(es|ed|ing|als?)|in ?bound)\b", low):
        raw["direction"] = "entry"
    elif re.search(r"\b(exit(ed|ing|s)?|left|leaves?|leaving|went out|goes out|going out|depart(s|ed|ing|ures?)?|out ?bound)\b", low):
        raw["direction"] = "exit"

    # camera by name words ("main gate", "entry gate", "north gate")
    for cid, name in cameras.items():
        key = name.lower().split("(")[0].split(":")[0].strip()
        if key and len(key) > 4 and key in low:
            raw["camera"] = cid
            break

    # dates
    start = end = None
    if "yesterday" in low:
        start, end = _day_bounds(now - timedelta(days=1))
    elif re.search(r"\btoday\b|\btonight\b|\bthis (morning|afternoon|evening)\b", low):
        start, end = _day_bounds(now)
    elif "this week" in low:
        start = datetime.combine((now - timedelta(days=now.weekday())).date(), dtime(0), IST)
    elif "last week" in low:
        this_monday = datetime.combine((now - timedelta(days=now.weekday())).date(), dtime(0), IST)
        start, end = this_monday - timedelta(days=7), this_monday
    elif "this month" in low:
        start = datetime.combine(now.date().replace(day=1), dtime(0), IST)
    m = re.search(r"\b(?:last|past|previous)\s+(\d+|\w+)\s+(hours?|days?|weeks?)\b", low)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1), 1)
        unit = {"h": timedelta(hours=n), "d": timedelta(days=n), "w": timedelta(weeks=n)}[m.group(2)[0]]
        start, end = now - unit, None
    elif re.search(r"\b(last|past) (hour|day|24 hours)\b", low):
        start = now - (timedelta(hours=1) if "hour" in low and "24" not in low else timedelta(days=1))
    m = re.search(r"\bon (\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", low)
    if m:
        y = int(m.group(3)) if m.group(3) else now.year
        y = y + 2000 if y < 100 else y
        try:
            start, end = _day_bounds(datetime(y, int(m.group(2)), int(m.group(1)), tzinfo=IST))
        except ValueError:
            pass
    if start:
        raw["start"] = start.isoformat()
    if end:
        raw["end"] = end.isoformat()

    # time-of-day window
    m = re.search(r"\bbetween\s+(\d{1,2})(?::\d{2})?\s*(am|pm)?\s+and\s+(\d{1,2})(?::\d{2})?\s*(am|pm)?\b", low)
    if m:
        a2 = m.group(4)
        raw["hour_from"], raw["hour_to"] = _hour(m.group(1), m.group(2) or a2), _hour(m.group(3), a2)
    else:
        m = re.search(r"\b(?:after|since|from)\s+(\d{1,2})(?::\d{2})?\s*(am|pm)\b|\b(?:after|since)\s+(\d{1,2})(?::\d{2})?\b(?!\s*(?:days?|hours?|weeks?|times?))", low)
        if m:
            raw["hour_from"] = _hour(m.group(1) or m.group(3), m.group(2))
            raw["hour_to"] = 24
        m = re.search(r"\bbefore\s+(\d{1,2})(?::\d{2})?\s*(am|pm)?\b", low)
        if m:
            raw.setdefault("hour_from", 0)
            raw["hour_to"] = _hour(m.group(1), m.group(2))
    if "hour_from" not in raw:
        if re.search(r"\bat night\b|\bnight[- ]?time\b|\bovernight\b|\btonight\b", low):
            raw["hour_from"], raw["hour_to"] = 20, 6
        elif re.search(r"\b(in the |this )?morning\b", low):
            raw["hour_from"], raw["hour_to"] = 5, 12
        elif re.search(r"\b(in the |this )?evening\b", low):
            raw["hour_from"], raw["hour_to"] = 17, 21
        elif re.search(r"\b(in the |this )?afternoon\b", low):
            raw["hour_from"], raw["hour_to"] = 12, 17
    if raw.get("intent") == "last_seen" and not raw.get("plate"):
        raw["intent"] = "search"
    return raw


def in_hour_window(dt: datetime, q: Query) -> bool:
    if q.hour_from is None and q.hour_to is None:
        return True
    h = dt.astimezone(IST).hour
    a = q.hour_from if q.hour_from is not None else 0
    b = q.hour_to if q.hour_to is not None else 24
    return a <= h < b if a <= b else (h >= a or h < b)   # wraps midnight, e.g. 20 -> 6


# ---------------------------------------------------------------------------------------------- model parser
SCHEMA_HELP = """Return ONLY a JSON object with these optional keys:
intent: one of "search","count","last_seen","repeat_visits","alerts","monitor" ("monitor" = the user wants to be alerted in future)
plate: registration characters, full or partial, no spaces (e.g. "KL07AB1234" or "KL07")
state: two-letter Indian state code (e.g. "KA") or "BH" for Bharat series
status: list from ["accepted_fast","fallback_resolved","review_pending","operator_corrected"]
direction: "entry" or "exit"
camera: one of the camera ids listed below
start, end: ISO 8601 datetimes with +05:30 offset for absolute date ranges
hour_from, hour_to: integers 0-24, a daily time-of-day window in IST (may wrap midnight, e.g. 20 and 6)
min_visits: integer, for repeat visitors
list_type: "deny" or "watch"
Do not invent values the user did not ask for. No explanations, no markdown."""


def parse_with_model(text: str, cameras: dict[str, str], cfg, now: datetime | None = None) -> dict:
    import httpx
    now = (now or datetime.now(IST)).astimezone(IST)
    cams = "\n".join(f"- {cid}: {name}" for cid, name in cameras.items())
    system = (f"You translate questions about vehicle licence-plate records at an Indian campus gate into a JSON query.\n"
              f"Current time: {now.isoformat()} (IST).\nCameras:\n{cams}\n{SCHEMA_HELP}")
    body = {"model": cfg.model, "temperature": 0, "max_tokens": 300,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text[:500]}]}
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    r = httpx.post(cfg.base_url.rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=cfg.timeout_s)
    r.raise_for_status()
    content = r.json()["choices"][0]["message"]["content"] or ""
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        raise ValueError("model did not return JSON")
    data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("model JSON is not an object")
    return data


def ask_image(question: str, image_jpeg: bytes, cfg) -> dict:
    """Visual question about one image (evidence crop or sample photo). Returns plain text, never HTML."""
    import base64
    import time
    import httpx
    t = time.perf_counter()
    b64 = base64.b64encode(image_jpeg).decode()
    body = {"model": cfg.model, "temperature": 0.2, "max_tokens": 400, "messages": [
        {"role": "system", "content": ("You look at images from a vehicle gate camera in India and answer briefly and factually. "
                                       "If something cannot be seen clearly, say so instead of guessing.")},
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                                     {"type": "text", "text": question[:500]}]}]}
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    r = httpx.post(cfg.base_url.rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=max(cfg.timeout_s, 30))
    r.raise_for_status()
    text = (r.json()["choices"][0]["message"]["content"] or "").strip()
    text = re.sub(r"<[^>]+>", "", text)[:2000]          # untrusted output: plain text only
    return {"answer": text, "model": cfg.model, "latency_ms": round((time.perf_counter() - t) * 1000, 1)}
