"""C5 Validator / Corrector - Indian registration-mark grammar (REQ-F-06, REQ-F-07).

Supported formats
-----------------
* Standard marks:   SS RR [XXX] NNNN   e.g. KL 07 AB 1234, TN 10 CD 4567, MH 12 A 9
* Delhi variant:    DL R[R] C [XX] NNNN   (category letter C/S/E/P/R/T/V/Y), e.g. DL 3C AB 1234
* Bharat series:    YY BH NNNN X[X]     e.g. 22 BH 1234 AA

Correction is *position-aware*: a template (L = letter, D = digit) is chosen whose
length matches the read string, and only look-alike substitutions (0/O, 1/I, 2/Z,
5/S, 6/G, 8/B ...) that turn the string into a *valid* mark with a *real* state code
are accepted. Every substitution is returned so reviewers can see what changed.
If no template yields a valid mark, the raw string is returned unchanged and the
router escalates the crop to the fallback reader.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, asdict
from itertools import product

STATES: dict[str, str] = {
    "AN": "Andaman & Nicobar", "AP": "Andhra Pradesh", "AR": "Arunachal Pradesh",
    "AS": "Assam", "BR": "Bihar", "CG": "Chhattisgarh", "CH": "Chandigarh",
    "DD": "Dadra & Nagar Haveli and Daman & Diu", "DL": "Delhi", "GA": "Goa",
    "GJ": "Gujarat", "HP": "Himachal Pradesh", "HR": "Haryana", "JH": "Jharkhand",
    "JK": "Jammu & Kashmir", "KA": "Karnataka", "KL": "Kerala", "LA": "Ladakh",
    "LD": "Lakshadweep", "MH": "Maharashtra", "ML": "Meghalaya", "MN": "Manipur",
    "MP": "Madhya Pradesh", "MZ": "Mizoram", "NL": "Nagaland", "OD": "Odisha",
    "PB": "Punjab", "PY": "Puducherry", "RJ": "Rajasthan", "SK": "Sikkim",
    "TG": "Telangana", "TN": "Tamil Nadu", "TR": "Tripura", "TS": "Telangana (old)",
    "UK": "Uttarakhand", "UP": "Uttar Pradesh", "WB": "West Bengal",
}
DELHI_CATEGORIES = set("CSEPRTVY")

STD = re.compile(r"^(?P<st>[A-Z]{2})(?P<rto>\d{1,2})(?P<ser>[A-Z]{0,3})(?P<num>\d{1,4})$")
DELHI = re.compile(r"^DL(?P<rto>\d{1,2})(?P<cat>[CSEPRTVY])(?P<ser>[A-Z]{0,2})(?P<num>\d{1,4})$")
BH = re.compile(r"^(?P<yy>\d{2})BH(?P<num>\d{4})(?P<ser>[A-Z]{1,2})$")

# Position-aware confusion maps (report §3.2 REQ-F-07 core set + common OCR digit look-alikes).
TO_LETTER: dict[str, str] = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B", "4": "A", "7": "T"}
TO_DIGIT: dict[str, str] = {"O": "0", "I": "1", "Z": "2", "S": "5", "G": "6", "B": "8",
                            "D": "0", "Q": "0", "L": "1", "A": "4", "T": "7"}


@dataclass
class Fix:
    pos: int
    old: str
    new: str

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class PlateParse:
    valid: bool
    text: str                 # normalised (no spaces)
    display: str              # human format, e.g. "KL 07 AB 1234"
    fmt: str                  # standard | delhi | bh | invalid
    state: str | None
    state_name: str | None
    fixes: list[Fix]

    def as_dict(self) -> dict:
        d = asdict(self)
        d["fixes"] = [f.as_dict() for f in self.fixes]
        return d


def normalise(s: str) -> str:
    """Upper-case, keep A-Z0-9 only, strip the HSRP 'IND' hologram text if read."""
    s = re.sub(r"[^A-Z0-9]", "", (s or "").upper())
    for prefix in ("IND", "1ND", "INO"):
        if s.startswith(prefix) and len(s) - len(prefix) >= 6:
            s = s[len(prefix):]
            break
    return s


STRICT = True   # HSRP: 2-digit RTO (except Delhi) and 4-digit number; set False for legacy plates


def set_strict(flag: bool) -> None:
    global STRICT
    STRICT = bool(flag)


def _plausible(rto: str, num: str, state: str) -> bool:
    if not STRICT:
        return True
    return len(num) == 4 and (len(rto) == 2 or state == "DL")


def parse(s: str) -> PlateParse:
    """Validate an already-normalised string (no correction)."""
    s = normalise(s)
    m = BH.match(s)
    if m:
        return PlateParse(True, s, f"{m['yy']} BH {m['num']} {m['ser']}", "bh", None, "Bharat series", [])
    m = DELHI.match(s)
    if m and _plausible(m["rto"], m["num"], "DL"):
        ser = f" {m['ser']}" if m["ser"] else ""
        return PlateParse(True, s, f"DL {m['rto']}{m['cat']}{ser} {m['num']}", "delhi", "DL", STATES["DL"], [])
    m = STD.match(s)
    if m and m["st"] in STATES and _plausible(m["rto"], m["num"], m["st"]):
        ser = f" {m['ser']}" if m["ser"] else ""
        rto = m["rto"].zfill(2) if len(m["rto"]) == 1 and m["st"] != "DL" else m["rto"]
        return PlateParse(True, s, f"{m['st']} {rto}{ser} {m['num']}", "standard", m["st"], STATES[m["st"]], [])
    return PlateParse(False, s, s, "invalid", s[:2] if s[:2] in STATES else None,
                      STATES.get(s[:2]), [])


def is_valid(s: str) -> bool:
    return parse(s).valid


def _templates(n: int) -> list[str]:
    """All L/D templates of length n, most common layouts first."""
    out: list[tuple[int, str]] = []
    # standard: LL + D{1,2} + L{0,3} + D{1,4}
    for rto, ser, num in product((2, 1), (2, 1, 3, 0), (4, 3, 2, 1)):
        if 2 + rto + ser + num == n:
            prior = (rto != 2) * 2 + (num != 4) * 2 + (ser not in (1, 2))
            out.append((prior, "LL" + "D" * rto + "L" * ser + "D" * num))
    # delhi: DL + D{1,2} + C + L{0,2} + D{1,4}
    for rto, ser, num in product((1, 2), (2, 1, 0), (4, 3, 2, 1)):
        if 2 + rto + 1 + ser + num == n:
            out.append((3 + (num != 4), "LL" + "D" * rto + "L" + "L" * ser + "D" * num))
    # BH: DD BH DDDD L{1,2}
    for ser in (2, 1):
        if 2 + 2 + 4 + ser == n:
            out.append((1, "DDLLDDDD" + "L" * ser))
    seen, res = set(), []
    for _, t in sorted(out):
        if t not in seen:
            seen.add(t)
            res.append(t)
    return res


def _apply(s: str, tpl: str) -> tuple[str, list[Fix]] | None:
    chars, fixes = list(s), []
    for i, (c, want) in enumerate(zip(s, tpl)):
        if want == "L" and c.isdigit():
            if c not in TO_LETTER:
                return None
            chars[i] = TO_LETTER[c]
            fixes.append(Fix(i, c, chars[i]))
        elif want == "D" and c.isalpha():
            if c not in TO_DIGIT:
                return None
            chars[i] = TO_DIGIT[c]
            fixes.append(Fix(i, c, chars[i]))
    return "".join(chars), fixes


def correct(raw: str) -> PlateParse:
    """Normalise, validate and (if needed) correct a reading.

    Returns the parse of the corrected string with the list of substitutions.
    When no template gives a valid mark the result is ``valid=False`` and the
    text is the normalised input (nothing is invented).
    """
    s = normalise(raw)
    direct = parse(s)
    if direct.valid:
        return direct
    best: tuple[int, int, PlateParse] | None = None
    for rank, tpl in enumerate(_templates(len(s))):
        applied = _apply(s, tpl)
        if not applied:
            continue
        fixed, fixes = applied
        p = parse(fixed)
        if p.valid:
            key = (len(fixes), rank)
            if best is None or key < best[:2]:
                p.fixes = fixes
                best = (len(fixes), rank, p)
    if best:
        return best[2]
    return direct


def format_plate(s: str) -> str:
    return parse(s).display
