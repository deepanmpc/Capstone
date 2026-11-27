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
INTENTS = ("search", "count", "last_seen", "repeat_visits", "alerts", "monitor", "stats", "summary")
STATUSES = ("accepted_fast", "fallback_resolved", "review_pending", "operator_corrected")
SOURCES = ("ocr", "vlm", "ensemble", "fused", "operator")
REASONS = ("accept", "low_conf", "grammar", "disagree", "corrected")
FORMATS = ("standard", "delhi", "bh", "invalid")
GROUPS = ("state", "camera", "direction", "status", "source", "reason", "format", "hour", "day", "weekday", "plate")
METRICS = ("count", "avg_conf")
SOURCE_NAMES = {"ocr": "primary OCR", "vlm": "VLM fallback", "ensemble": "local re-reader", "fused": "fused frames", "operator": "operator"}
REASON_NAMES = {"accept": "not escalated", "low_conf": "low confidence", "grammar": "format violation", "disagree": "reads disagree",
                "corrected": "heavy correction"}
STATUS_NAMES = {"accepted_fast": "fast path", "fallback_resolved": "fallback resolved", "review_pending": "needs review",
                "operator_corrected": "operator verified"}


@dataclass
class Query:
    intent: str = "search"
    plate: str | None = None              # full or partial, normalised (A-Z0-9)
    states: list[str] = field(default_factory=list)   # two-letter codes and/or "BH" (any of them matches)
    status: list[str] = field(default_factory=list)
    direction: str | None = None          # entry | exit
    cameras: list[str] = field(default_factory=list)   # camera ids
    sources: list[str] = field(default_factory=list)   # who produced the stored reading
    reasons: list[str] = field(default_factory=list)   # why the winning reading was escalated
    formats: list[str] = field(default_factory=list)   # standard | delhi | bh | invalid
    conf_min: float | None = None
    conf_max: float | None = None
    valid: bool | None = None
    readings_min: int | None = None       # frames fused
    readings_max: int | None = None
    reviewed_by: str | None = None
    group_by: str | None = None           # stats: which column to break down by
    metric: str = "count"                 # stats: count | avg_conf
    start: str | None = None              # ISO 8601 with offset
    end: str | None = None
    hour_from: int | None = None          # time-of-day window in IST, 0-23 (end exclusive, may wrap midnight)
    hour_to: int | None = None
    min_visits: int | None = None
    list_type: str | None = None          # deny | watch (alerts)
    limit: int = 50

    def as_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, [], "") and not (k == "metric" and v == "count")}

    def describe(self, camera_names: dict[str, str] | None = None) -> list[str]:
        """Human-readable chips: what was understood."""
        out = [{"search": "Search passes", "count": "Count passes", "last_seen": "Last sighting",
                "repeat_visits": "Repeat visitors", "alerts": "Watchlist alerts", "monitor": "New watch rule",
                "stats": "Statistics", "summary": "Summary of the records"}[self.intent]]
        if self.intent == "stats":
            out.append(("average confidence" if self.metric == "avg_conf" else "passes") + (f" by {self.group_by}" if self.group_by else ""))
        if self.plate:
            out.append(f"plate contains {self.plate}" if not grammar.parse(self.plate).valid else f"plate {grammar.format_plate(self.plate)}")
        if self.states:
            names = ["Bharat series" if c == "BH" else f"{grammar.STATES.get(c, c)} ({c})" for c in self.states]
            out.append(" or ".join(names))
        if self.direction:
            out.append("entering" if self.direction == "entry" else "leaving")
        if self.status:
            out.append(" or ".join(STATUS_NAMES[s] for s in self.status))
        if self.cameras:
            out.append("camera " + " or ".join((camera_names or {}).get(c, c) for c in self.cameras))
        if self.sources:
            out.append("read by " + " or ".join(SOURCE_NAMES[x] for x in self.sources))
        if self.reasons:
            out.append("escalated for " + " or ".join(REASON_NAMES[x] for x in self.reasons))
        if self.formats:
            out.append("format " + " or ".join(self.formats))
        if self.valid is not None:
            out.append("valid format" if self.valid else "invalid format")
        if self.conf_min is not None or self.conf_max is not None:
            lo = f"{round(self.conf_min * 100)}%" if self.conf_min is not None else None
            hi = f"{round(self.conf_max * 100)}%" if self.conf_max is not None else None
            out.append(f"confidence {lo} to {hi}" if lo and hi else f"confidence at least {lo}" if lo else f"confidence below {hi}")
        if self.readings_min is not None or self.readings_max is not None:
            if self.readings_min is not None and self.readings_max is not None:
                out.append(f"{self.readings_min} to {self.readings_max} frames fused")
            else:
                out.append(f"at least {self.readings_min} frames fused" if self.readings_min is not None else f"at most {self.readings_max} frames fused")
        if self.reviewed_by:
            out.append(f"reviewed by {self.reviewed_by}")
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


def _state_code(v: str) -> str | None:
    v = v.strip()
    up = v.upper()
    if up in grammar.STATES or up == "BH":
        return up
    if v.lower() in ("bharat", "bharat series", "bh series"):
        return "BH"
    for code, name in grammar.STATES.items():
        if v.lower() == name.lower() or v.lower() == name.split(" (")[0].lower():
            return "TG" if code == "TS" else code
    return None


# ---------------------------------------------------------------------------------------------- validation
def validate(raw: dict, cameras: dict[str, str]) -> Query:
    """Turn untrusted parser output into a safe Query. Unknown or malformed fields are dropped."""
    q = Query()
    intent = str(raw.get("intent", "search")).lower()
    q.intent = intent if intent in INTENTS else "search"
    vals = raw.get("states", raw.get("state"))
    vals = vals if isinstance(vals, list) else [vals] if vals else []
    for v in vals:
        code = _state_code(str(v))
        if code and code not in q.states:
            q.states.append(code)
    plate = grammar.normalise(str(raw.get("plate") or ""))[:12]
    if plate and not any(c.isdigit() for c in plate):
        # "TN" or "KA" alone is a state, not a plate fragment
        if plate in grammar.STATES and plate not in q.states:
            q.states.append(plate)
        plate = ""
    q.plate = plate or None
    status = raw.get("status") or []
    if isinstance(status, str):
        status = [status]
    q.status = [s for s in status if s in STATUSES]
    d = str(raw.get("direction") or "").lower()
    q.direction = d if d in ("entry", "exit") else None
    cams = raw.get("cameras", raw.get("camera")) or []
    for cam in (cams if isinstance(cams, list) else [cams]):
        cam = str(cam or "")
        cid = cam if cam in cameras else next((c for c, n in cameras.items() if cam and cam.lower() in n.lower()), None)
        if cid and cid not in q.cameras:
            q.cameras.append(cid)
    for key, allowed in (("sources", SOURCES), ("reasons", REASONS), ("formats", FORMATS)):
        v = raw.get(key, raw.get(key[:-1])) or []
        v = v if isinstance(v, list) else [v]
        setattr(q, key, [x for x in dict.fromkeys(str(i).lower() for i in v) if x in allowed])
    for key in ("conf_min", "conf_max"):
        v = raw.get(key)
        try:
            f = float(v) if v is not None and v != "" else None
        except (TypeError, ValueError):
            f = None
        if f is not None:
            f = f / 100 if f > 1 else f
            if 0 <= f <= 1:
                setattr(q, key, round(f, 4))
    if isinstance(raw.get("valid"), bool):
        q.valid = raw["valid"]
    for key in ("readings_min", "readings_max"):
        v = raw.get(key)
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            if 0 <= int(v) <= 1000:
                setattr(q, key, int(v))
    rb = re.sub(r"[^a-z0-9._-]", "", str(raw.get("reviewed_by") or "").lower())[:32]
    q.reviewed_by = rb or None
    gb = str(raw.get("group_by") or "").lower().rstrip("s")
    gb = {"decision": "status", "route": "reason", "route_reason": "reason", "date": "day", "state_code": "state"}.get(gb, gb)
    q.group_by = gb if gb in GROUPS else None
    mt = str(raw.get("metric") or "count").lower()
    q.metric = mt if mt in METRICS else "count"
    if q.intent == "stats" and not q.group_by and q.metric == "count":
        q.intent = "count"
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
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_NUM_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
              "twice": 2, "thrice": 3}


def _group_by(low: str) -> str | None:
    """Which column a statistics question breaks the passes down by."""
    words = {"state": r"states?|registrations?|regions?", "camera": r"cameras?|gates?|lanes?", "direction": r"directions?",
             "status": r"decisions?|status(es)?|outcomes?", "source": r"sources?|readers?|engines?|models?",
             "reason": r"reasons?|escalations?|routes?", "format": r"formats?|plate types?", "hour": r"hours?|time of day|times of day",
             "day": r"days?|dates?|daily", "weekday": r"weekdays?|days of the week", "plate": r"plates?|vehicles?|cars?"}
    for g, w in words.items():
        if re.search(rf"\b(by|per|each|across|breakdown of|split by|grouped by|group by|for each|by every)\s+({w})\b", low):
            return g
    if re.search(r"\b(busiest|peak|quietest|which|what) (hour|time)\b|\bwhat time (do|does|did|are)\b|\bhourly\b", low):
        return "hour"
    if re.search(r"\b(busiest|quietest|which) day\b|\bper day\b|\bdaily\b", low):
        return "weekday" if "of the week" in low else "day"
    if re.search(r"\bwhich (state|states|registration)\b|\bmost (common|frequent) states?\b|\bstate[- ]wise\b", low):
        return "state"
    if re.search(r"\bwhich (camera|gate)\b|\bcamera[- ]wise\b", low):
        return "camera"
    if re.search(r"\btop\s+(\d+|\w+)\s+(plates?|vehicles?|cars?)\b|\bmost (common|frequent|seen) (plates?|vehicles?|cars?)\b", low):
        return "plate"
    if re.search(r"\bwhich (source|reader)\b|\bentry (vs|versus|or) exit\b|\bentries (vs|versus|and) exits\b", low):
        return "source" if "source" in low or "reader" in low else "direction"
    return None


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
    group = _group_by(low)
    if re.search(r"\b(alert|notify|tell|warn|ping) me\b|\blet me know\b|\bwatch (out )?for\b|\bkeep an eye\b", low):
        raw["intent"] = "monitor"
    elif re.search(r"\bsummar(y|ise|ize)\b|\boverview\b|\breport on\b|\binsights?\b|\bhighlights?\b|"
                   r"\banything (unusual|odd|strange|interesting|suspicious|wrong)\b|\bwhat happened\b|"
                   r"\bhow (is|was|are|were) (it|things|the gate|traffic|recognition)\b|\bgive me (a|an) (picture|update)\b", low):
        raw["intent"] = "summary"
    elif group or re.search(r"\baverage confidence\b|\bmean confidence\b", low):
        raw["intent"] = "stats"
        if group:
            raw["group_by"] = group
        if re.search(r"\b(average|mean) confidence\b", low):
            raw["metric"] = "avg_conf"
        m = re.search(r"\btop\s+(\d+|\w+)\b", low)
        if m:
            n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1))
            if n:
                raw["limit"] = n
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

    # plate: a token with a state code and at least one digit (written in capitals, so ordinary words never match)
    for m in _PLATE_TOKEN.finditer(t):
        tok = grammar.normalise(m.group(1))
        if any(c.isdigit() for c in tok) and (tok[:2] in grammar.STATES or "BH" in tok[2:4]):
            raw["plate"] = tok
            break

    # states: names ("Tamil Nadu"), Bharat series, and codes written in capitals ("TN or MP", "KA vehicles")
    states: list[str] = []
    if re.search(r"\bbharat series\b|\bbh[- ]series\b|\bbh plates?\b", low) or re.search(r"\bBH\b", t):
        states.append("BH")
    for code, name in grammar.STATES.items():
        base = name.split(" (")[0].lower()
        if code != "TS" and re.search(rf"\b{re.escape(base)}\b", low) and code not in states:
            states.append(code)
    mostly_caps = sum(c.isupper() for c in t) > 0.6 * max(1, sum(c.isalpha() for c in t))
    if not mostly_caps:
        plate_span = raw.get("plate", "")
        codes = [c for c in re.findall(r"\b([A-Z]{2})\b", t) if c in grammar.STATES]
        ambiguous = {"AS", "AN"}   # also English words when written in capitals ("AS SOON AS"); need context
        for c in codes:
            if c in ambiguous and len(codes) < 2 and not re.search(rf"\b{c}[- ](?:vehicles?|cars?|plates?|registered|bikes?)\b|\bfrom {c}\b", t):
                continue
            if plate_span.startswith(c) and len(plate_span) > 2:
                continue
            if c not in states:
                states.append(c)
    if states:
        raw["states"] = states

    # status
    if re.search(r"\bneeds? (a )?review\b|\bpending\b|\bunreviewed\b|\bnot (yet )?reviewed\b|\breview queue\b|\buncertain\b", low):
        raw["status"] = ["review_pending"]
    elif re.search(r"\bfallback resolved\b|\bresolved by (the )?fallback\b|\bescalated and resolved\b", low):
        raw["status"] = ["fallback_resolved"]
    elif re.search(r"\bcorrected\b|\bverified\b|\bconfirmed\b", low):
        raw["status"] = ["operator_corrected"]
    elif re.search(r"\bfast path\b|\bauto[- ]?accepted\b", low):
        raw["status"] = ["accepted_fast"]

    # direction (camera names such as "Entry gate" are not directions)
    low_dir = re.sub(r"\b(entry|exit|north|south|main|east|west) gate\b", " ", low)
    if group == "direction":
        pass   # "entries vs exits" is a breakdown, not a filter
    elif re.search(r"\b(enter(ed|ing|s)?|entr(y|ies)|came in|comes in|coming in|arriv(es|ed|ing|als?)|in ?bound)\b", low_dir):
        raw["direction"] = "entry"
    elif re.search(r"\b(exit(ed|ing|s)?|left|leaves?|leaving|went out|goes out|going out|depart(s|ed|ing|ures?)?|out ?bound)\b", low_dir):
        raw["direction"] = "exit"

    # cameras by name words ("entry gate", "manual upload"), the demo camera, uploads
    cams: list[str] = []
    for cid, name in cameras.items():
        key = name.lower().split("(")[0].split(":")[0].strip()
        if key and len(key) > 4 and key in low and cid not in cams:
            cams.append(cid)
    if re.search(r"\b(manual(ly)? upload(ed|s)?|uploaded|upload(ed)? photos?)\b", low) and "upload" in cameras and "upload" not in cams:
        cams.append("upload")
    if re.search(r"\b(demo|synthetic|simulat(or|ed))\b", low):
        cams += [cid for cid, n in cameras.items() if n.lower().startswith("demo") and cid not in cams]
    if re.search(r"\brecorded clips?\b|\bentry gate\b", low):
        cams += [cid for cid, n in cameras.items() if "recorded" in n.lower() and cid not in cams]
    if cams:
        raw["cameras"] = cams
    if re.search(r"\bunknown direction\b|\bno direction\b|\bdirection (is )?unknown\b", low):
        raw["direction"] = "unknown"

    # confidence
    pct = r"(\d{1,3}(?:\.\d+)?)\s*(%|percent)?"
    m = (re.search(rf"\bconfidence\s*(?:is\s*)?(?:below|under|less than|lower than|<)\s*{pct}", low)
         or re.search(rf"\b(?:below|under|less than|lower than)\s*{pct}\s*confidence\b", low))
    if m:
        raw["conf_max"] = float(m.group(1))
    m = (re.search(rf"\bconfidence\s*(?:is\s*)?(?:above|over|more than|greater than|at least|>=?)\s*{pct}", low)
         or re.search(rf"\b(?:above|over|more than|at least)\s*{pct}\s*confidence\b", low))
    if m:
        raw["conf_min"] = float(m.group(1))
    escalation_words = re.search(r"\bescalat|\brouted\b|\bsent to (the )?fallback\b|\bbecause\b", low)
    if "conf_max" not in raw and re.search(r"\b(low|poor|weak) confidence\b|\bnot confident\b|\bunsure\b", low) and not escalation_words:
        raw["conf_max"] = 0.85
    if "conf_min" not in raw and re.search(r"\b(high|very high|strong) confidence\b|\bconfident reads?\b", low):
        raw["conf_min"] = 0.95

    # who produced the stored reading
    sources: list[str] = []
    for key, pat in (("vlm", r"\bvlm\b|\bvision[- ]language\b|\bunlimited[- ]ocr\b|\bvision model\b"),
                     ("ensemble", r"\bre-?reader\b|\bensemble\b|\bmulti[- ]view\b"),
                     ("fused", r"\bfused\b|\bfusion\b|\bmulti[- ]frame\b"),
                     ("operator", r"\b(manually|operator|human)[- ]corrected\b|\bcorrected by (an? |the )?(operator|human|person)\b|\bfixed by (an? )?operator\b"),
                     ("ocr", r"\bprimary ocr\b|\bfast ocr\b|\bocr only\b|\bread by (the )?ocr\b|\bpaddle\s?ocr\b")):
        if re.search(pat, low):
            sources.append(key)
    if sources:
        raw["sources"] = sources

    # why it was escalated
    reasons: list[str] = []
    for key, pat in (("grammar", r"\bformat violations?\b|\bgrammar\b|\bbroke the (plate )?(rules|format)\b"),
                     ("disagree", r"\bdisagree(d|ment|s)?\b|\breads? (did not|didn't) agree\b"),
                     ("corrected", r"\bheavy correction\b|\bheavily corrected\b|\bmany corrections\b"),
                     ("low_conf", r"\b(escalated|routed|sent to (the )?fallback) (for|because of|due to) low confidence\b")):
        if re.search(pat, low):
            reasons.append(key)
    if re.search(r"\bnot escalated\b|\bnever escalated\b|\bwithout (the )?fallback\b", low):
        reasons.append("accept")
    if reasons:
        raw["reasons"] = reasons

    # plate format / validity
    if re.search(r"\binvalid (plates?|format|numbers?|reads?|registrations?)\b|\bnot (a )?valid\b|\bbad format\b", low):
        raw["valid"] = False
    elif re.search(r"\bvalid (plates?|format|numbers?)\b", low):
        raw["valid"] = True
    if re.search(r"\bdelhi[- ]format\b|\bdelhi category\b", low):
        raw["formats"] = ["delhi"]

    # frames fused
    m = re.search(r"\b(?:more than|over|at least|>=?)\s*(\d+|\w+)\s*(frames?|readings?|reads)\b", low)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1))
        if n is not None:
            raw["readings_min"] = n + (1 if re.search(r"more than|over|>(?!=)", m.group(0)) else 0)
    m = re.search(r"\b(?:fewer than|less than|under|at most)\s*(\d+|\w+)\s*(frames?|readings?|reads)\b", low)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else _NUM_WORDS.get(m.group(1))
        if n is not None:
            raw["readings_max"] = n - (0 if "at most" in m.group(0) else 1)
    if re.search(r"\b(single|one|only one) (frame|reading|read)\b", low):
        raw["readings_max"] = 1

    # reviewer
    m = re.search(r"\b(?:reviewed|corrected|confirmed|verified|checked|fixed) by ([a-z0-9._-]{2,32})\b", low)
    if m and m.group(1) not in ("an", "a", "the", "operator", "operators", "human", "person", "someone"):
        raw["reviewed_by"] = m.group(1)
        raw.setdefault("status", ["operator_corrected"])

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
    m = re.search(r"\b(?:on )?(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", low)
    day = None
    if m:
        y = int(m.group(3)) if m.group(3) else None
        day = (int(m.group(1)), int(m.group(2)), (y + 2000 if y and y < 100 else y))
    else:
        mon = "|".join(_MONTHS)
        m = (re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?\s+({mon})[a-z]*\.?(?:,?\s+(\d{{4}}))?\b", low)
             or re.search(rf"\b({mon})[a-z]*\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b", low))
        if m:
            a, b, y = m.group(1), m.group(2), m.group(3)
            d, mname = (a, b) if a.isdigit() else (b, a)
            day = (int(d), _MONTHS.index(mname[:3]) + 1, int(y) if y else None)
    if day:
        d, mo, y = day
        try:
            cand = datetime(y or now.year, mo, d, tzinfo=IST)
            if not y and cand.date() > now.date():   # "27 November" in January means last year
                cand = cand.replace(year=cand.year - 1)
            start, end = _day_bounds(cand)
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


# ---------------------------------------------------------------------------------------------- grounding
_DATE_WORDS = re.compile(r"\b(today|tonight|yesterday|week|month|last|past|previous|since|ago|"
                         r"jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|monday|tuesday|wednesday|thursday|friday|"
                         r"saturday|sunday|\d{1,2}(st|nd|rd|th)|\d{1,2}[/-]\d{1,2})", re.I)
_TIME_WORDS = re.compile(r"\b(\d{1,2}\s*(am|pm)|\d{1,2}:\d{2}|after|before|between|morning|afternoon|evening|night|"
                         r"midnight|noon|o'?clock|overnight)\b", re.I)
_VISIT_WORDS = re.compile(r"\b(times?|visits?|visitors?|repeat(ed)?|frequent(ly)?|often|regular)\b", re.I)
_LIST_WORDS = re.compile(r"\b(deny|watch|blacklist|blocked|alerts?)\b", re.I)


def ground(model_raw: dict, rule_raw: dict, text: str, cameras: dict[str, str]) -> dict:
    """Keep only what the question actually asks for.

    Small models tend to fill every key of the schema. Each field from the model survives only when the question
    contains words that support it; otherwise the rule parser's value (or nothing) is used.
    """
    low = text.lower()
    norm = grammar.normalise(text)
    out: dict = {}
    # intent: prefer the rule parser's keyword-based intent unless the model's is backed by the words used
    mi, ri = str(model_raw.get("intent") or ""), rule_raw.get("intent", "search")
    support = {"count": r"\bhow many\b|\bcount\b|\bnumber of\b|\btotal\b", "last_seen": r"\blast\b|\bwhen\b|\brecent",
               "repeat_visits": _VISIT_WORDS.pattern, "alerts": _LIST_WORDS.pattern,
               "monitor": r"\b(alert|notify|tell|warn|ping) me\b|\blet me know\b|\bwatch (out )?for\b"}
    out["intent"] = ri if ri != "search" else (mi if mi in support and re.search(support[mi], low) else "search")
    # plate: its characters must appear in the question
    mp = grammar.normalise(str(model_raw.get("plate") or ""))
    if mp and any(c.isdigit() for c in mp) and mp in norm:
        out["plate"] = mp
    elif rule_raw.get("plate"):
        out["plate"] = rule_raw["plate"]
    # states: each code or its name must be written in the question
    ms = model_raw.get("states", model_raw.get("state")) or []
    ms = ms if isinstance(ms, list) else [ms]
    states = list(rule_raw.get("states", []))
    for v in ms:
        code = _state_code(str(v))
        if not code or code in states:
            continue
        name = "bharat" if code == "BH" else grammar.STATES.get(code, "").split(" (")[0].lower()
        if re.search(rf"\b{code}\b", text) or (name and name in low):
            states.append(code)
    if states:
        out["states"] = states
    # the rest: only with supporting words
    for k in ("direction", "status", "cameras", "sources", "reasons", "formats", "valid", "conf_min", "conf_max",
              "readings_min", "readings_max", "reviewed_by", "group_by", "metric", "limit"):
        if rule_raw.get(k) is not None and rule_raw.get(k) != []:
            out[k] = rule_raw[k]
    mc = model_raw.get("cameras", model_raw.get("camera")) or []
    for cam in (mc if isinstance(mc, list) else [mc]):
        name = cameras.get(str(cam), str(cam)).lower().split("(")[0].split(":")[0].strip()
        if name and len(name) > 3 and name in low and str(cam) in cameras:
            out.setdefault("cameras", [])
            if cam not in out["cameras"]:
                out["cameras"].append(cam)
    support = {"sources": r"\bvlm\b|vision|\bocr\b|re-?reader|ensemble|fus(ed|ion)|operator|manual",
               "reasons": r"escalat|format|grammar|disagree|correction|rout",
               "formats": r"format|delhi|bharat|\bbh\b|invalid",
               "valid": r"\bvalid\b|\binvalid\b", "conf_min": r"confiden", "conf_max": r"confiden",
               "readings_min": r"frames?|readings?|reads\b", "readings_max": r"frames?|readings?|reads\b",
               "group_by": r"\bby\b|\bper\b|\beach\b|\bwhich\b|busiest|quietest|\btop\b|\bmost\b|breakdown|wise\b|\bvs\b|versus|compare",
               "metric": r"average|mean", "direction": r"\b(enter|entr|came in|comes in|arriv|exit|left|leav|depart|went out|direction)",
               "status": r"review|pending|fallback|verified|corrected|confirmed|fast path|accepted"}
    for k, pat in support.items():
        if k not in out and model_raw.get(k) not in (None, "", []) and re.search(pat, low):
            out[k] = model_raw[k]
    rb = str(model_raw.get("reviewed_by") or "").lower()
    if "reviewed_by" not in out and rb and re.search(rf"\b{re.escape(rb)}\b", low):
        out["reviewed_by"] = rb
    if _DATE_WORDS.search(text):
        for k in ("start", "end"):
            if rule_raw.get(k) or model_raw.get(k):
                out[k] = rule_raw.get(k) or model_raw.get(k)
    if _TIME_WORDS.search(text):
        for k in ("hour_from", "hour_to"):
            v = rule_raw.get(k, model_raw.get(k))
            if v is not None:
                out[k] = v
    if _VISIT_WORDS.search(text):
        if rule_raw.get("min_visits") or model_raw.get("min_visits"):
            out["min_visits"] = rule_raw.get("min_visits") or model_raw.get("min_visits")
    if _LIST_WORDS.search(text):
        lt = rule_raw.get("list_type") or model_raw.get("list_type")
        if lt:
            out["list_type"] = lt
    return out


# ---------------------------------------------------------------------------------------------- model parser
SCHEMA_HELP = """Return ONLY a JSON object with these optional keys:
intent: one of "search","count","last_seen","repeat_visits","alerts","monitor","stats","summary"
  ("monitor" = alert me in future; "stats" = a breakdown or ranking; "summary" = a general question about the records)
plate: registration characters, full or partial, no spaces (e.g. "KL07AB1234" or "KL07")
states: list of two-letter Indian state codes (e.g. ["TN","MP"]) or "BH" for Bharat series; several means any of them
status: list from ["accepted_fast","fallback_resolved","review_pending","operator_corrected"]
direction: "entry" or "exit"
cameras: list of camera ids from the list below
sources: list from ["ocr","vlm","ensemble","fused","operator"] (who produced the stored reading)
reasons: list from ["accept","low_conf","grammar","disagree","corrected"] (why the reading was escalated)
formats: list from ["standard","delhi","bh","invalid"]; valid: true/false (valid Indian plate format)
conf_min, conf_max: confidence bounds 0-1; readings_min, readings_max: frames fused into the pass
reviewed_by: username of the operator who reviewed it
group_by: for statistics, one of "state","camera","direction","status","source","reason","format","hour","day","weekday","plate"
metric: "count" or "avg_conf"; limit: how many rows (e.g. top 5)
start, end: ISO 8601 datetimes with +05:30 offset for absolute date ranges
hour_from, hour_to: integers 0-24, a daily time-of-day window in IST (may wrap midnight, e.g. 20 and 6)
min_visits: integer, for repeat visitors
list_type: "deny" or "watch"
Include ONLY keys the user explicitly asked about. Leave every other key out; never fill a key just because it exists.
Example: "any TN or MP vehicles on 3rd March?" -> {"intent":"search","states":["TN","MP"],"start":"<3 March 00:00 IST>","end":"<4 March 00:00 IST>"}
No explanations, no markdown."""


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


def answer_from_facts(question: str, facts: dict, cfg) -> str:
    """Let the model answer a free question, but only from the database digest it is given."""
    import httpx
    system = ("You answer questions about vehicle licence-plate records at an Indian campus gate. Use ONLY the facts in the "
              "JSON below; they come from the database. Quote exact numbers and plates from it. If the facts do not contain "
              "the answer, say that the records shown do not answer it and suggest a more specific question. Never invent "
              "vehicles, numbers or times. Answer in 1-4 short sentences of plain text, no markdown.\n\nFACTS:\n"
              + json.dumps(facts, ensure_ascii=False, default=str)[:12000])
    body = {"model": cfg.model, "temperature": 0.1, "max_tokens": 300,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": question[:500]}]}
    headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {}
    r = httpx.post(cfg.base_url.rstrip("/") + "/chat/completions", json=body, headers=headers, timeout=max(cfg.timeout_s, 30))
    r.raise_for_status()
    text = (r.json()["choices"][0]["message"]["content"] or "").strip()
    text = re.sub(r"<[^>]+>", "", text).replace("**", "")[:1500]     # untrusted output: plain text only
    if not text:
        raise ValueError("empty answer")
    return text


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
