
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, timedelta



_TOKEN_RE = re.compile(
    r"""
      [\w.+-]+@[\w-]+(?:\.[\w-]+)+          # email address
    | \d{4}-\d{2}-\d{2}                     # ISO date 2026-10-12
    | \d{1,2}/\d{1,2}(?:/\d{2,4})?          # 12/10 or 12/10/2026
    | (?:[$£€₹]|(?:Rs\.?|INR)\s*)\d+(?:,\d+)*(?:\.\d+)? # money $1,200.50, ₹1,200.50, Rs. 5000
    | \d+(?:\.\d+)?%                        # percentage
    | [A-Za-z]+-\d+                          # LR-0001, HR-00001
    | \d+[A-Za-z]+                          # 401k, 12th
    | \d+(?:,\d{3})*(?:\.\d+)?              # plain number
    | [A-Za-z]+\d+                          # employee ID E1001
    | [A-Za-z]+(?:'[A-Za-z]+)?              # word, with optional clitic
    | \.\.\.|[^\w\s]                        # punctuation
    """,
    re.X,
)
_CLITICS = ("n't", "'s", "'m", "'re", "'ll", "'ve", "'d")


def normalize(text: str) -> str:
    """Unify curly quotes and trim whitespace."""
    for curly, plain in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"')):
        text = text.replace(curly, plain)
    return text.strip()


def tokenize(text: str) -> list[str]:
    tokens = []
    for match in _TOKEN_RE.finditer(text):
        tok = match.group()
        low = tok.lower()
        for clitic in _CLITICS:
            if low.endswith(clitic) and len(tok) > len(clitic):
                tokens += [tok[: -len(clitic)], tok[-len(clitic):]]
                break
        else:
            tokens.append(tok)
    return tokens




MONTHS = {name: i for i, name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], start=1)}
MONTHS.update({"jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
               "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12})
WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4,
            "saturday": 5, "sunday": 6, "mon": 0, "tue": 1, "tues": 1, "wed": 2,
            "thu": 3, "thur": 3, "thurs": 3, "fri": 4}

_LEXICON = {
    **dict.fromkeys("the a an this that these those every each any some all".split(), "DT"),
    **dict.fromkeys("i you he she it we they me him us them".split(), "PRP"),
    **dict.fromkeys("my your his her our their its".split(), "PRP$"),
    **dict.fromkeys("in on at from for with about of by until till after before since "
                    "during into if than through per".split(), "IN"),
    **dict.fromkeys("can could will would should may might must shall ca wo 'll 'd".split(), "MD"),
    **dict.fromkeys("not n't very really too also just now soon only already never "
                    "here there off".split(), "RB"),
    **dict.fromkeys("what who whom".split(), "WP"),
    **dict.fromkeys("when where why how".split(), "WRB"),
    **dict.fromkeys("hi hello hey thanks bye goodbye please yes ok okay yeah nope oops".split(), "UH"),
    **dict.fromkeys("and or but".split(), "CC"),
    **dict.fromkeys("today tomorrow yesterday week month year day salary payslip benefit "
                    "manager policy holiday insurance plan balance tax pay".split(), "NN"),
    **dict.fromkeys("days weeks months benefits holidays payslips".split(), "NNS"),
    **dict.fromkeys("good great bad happy sad annual sick new next last unpaid parental "
                    "dental net gross public remote premium basic standard wrong right late "
                    "available current".split(), "JJ"),
    "to": "TO", "which": "WDT", "no": "DT",
    "is": "VBZ", "'s": "VBZ", "does": "VBZ", "has": "VBZ",
    "am": "VBP", "are": "VBP", "'m": "VBP", "'re": "VBP", "'ve": "VBP", "do": "VBP", "have": "VBP",
    "was": "VBD", "were": "VBD", "did": "VBD", "had": "VBD",
    "be": "VB", "been": "VBN", "being": "VBG", "paid": "VBN",
    **dict.fromkeys("want need apply take book show check tell give get see help start cancel "
                    "enroll enrol know like go request leave work submit join sign find make "
                    "approve claim view list".split(), "VB"),
}

_NOUN_VERB = {"leave", "request", "work", "pay", "check", "book", "start", "help", "need",
              "claim", "view", "list", "sign"}
_SUFFIX_RULES = [
    (("ing",), "VBG"), (("ed",), "VBD"), (("ly",), "RB"),
    (("tion", "sion", "ment", "ness", "ity", "ance", "ence", "ship", "er", "or", "ist"), "NN"),
    (("ous", "ful", "able", "ible", "ive", "al", "ic", "less", "ish"), "JJ"),
]


def _tag_word(tok: str, i: int, prev: str | None, prev2: str | None) -> str:
    low = tok.lower()
    if low == "'s" and prev in ("NN", "NNS", "NNP"):
        return "POS"                                   # possessive: "last month's"
    if re.fullmatch(r"(?:[$£€₹]|(?:Rs\.?|INR)\s*)?\d[\d,.]*%?", tok, re.I) or re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d+/\d+(/\d+)?", tok):
        return "CD"
    if re.fullmatch(r"\d+(st|nd|rd|th)", low):
        return "JJ"                                    # ordinal
    if not re.search(r"\w", tok):
        return "." if tok in ".!?..." else ("," if tok == "," else ":")
    if "@" in tok or re.fullmatch(r"[A-Za-z]+\d+|\d+[A-Za-z]+", tok):
        return "NNP"
    if low in MONTHS and low != "may" or low in WEEKDAYS:
        return "NNP"
    if low in _LEXICON:
        tag = _LEXICON[low]
        if low in _NOUN_VERB and prev in ("DT", "PRP$", "JJ", "CD", "IN", "VB", "VBP", "VBZ", "VBD"):
            return "NN"                                # "my leave", "take leave"
        if tag == "VB" and prev == "PRP":
            return "VBP"                               # "I need"
        return tag
    if tok[0].isupper() and (i > 0 or (tok.isupper() and len(tok) > 1)):
        return "NNP"                                   # proper noun / acronym
    if prev in ("TO", "MD") or (prev == "RB" and prev2 == "MD"):
        return "VB"                                    # "to ...", "can't ..."
    for suffixes, tag in _SUFFIX_RULES:
        if low.endswith(suffixes) and len(low) > 4:
            return tag
    if low.endswith("s") and not low.endswith("ss") and len(low) > 3:
        return "NNS"
    return "NN"


def pos_tag(tokens: list[str]) -> list[tuple[str, str]]:
    tags: list[str] = []
    for i, tok in enumerate(tokens):
        tags.append(_tag_word(tok, i, tags[-1] if tags else None, tags[-2] if len(tags) > 1 else None))
    return list(zip(tokens, tags))




@dataclass
class Entity:
    label: str
    text: str
    value: object
    start: int
    end: int

    def __repr__(self) -> str:
        return f"{self.label}({self.text!r} -> {self.value!r})"


_MONTH_ALT = "|".join(sorted(MONTHS, key=len, reverse=True))
_WEEKDAY_ALT = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                 "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_NUM_ALT = r"\d+|" + "|".join(_NUMBER_WORDS)


_GAZETTEER = [
    ("LEAVE_TYPE", "annual", r"annual|vacation|pto|holiday leave|paid time off"),
    ("LEAVE_TYPE", "sick", r"sick|medical leave|unwell|not feeling well"),
    ("LEAVE_TYPE", "parental", r"parental|maternity|paternity"),
    ("LEAVE_TYPE", "unpaid", r"unpaid"),
    ("BENEFIT", "health", r"health(?:care)?(?: insurance| plan| cover(?:age)?)?|medical (?:insurance|plan|cover(?:age)?)"),
    ("BENEFIT", "dental", r"dental"),
    ("BENEFIT", "vision", r"vision|eye care|optical"),
    ("BENEFIT", "retirement", r"401\(?k\)?|retirement(?: plan)?|pension"),
    ("BENEFIT", "life", r"life insurance|life cover"),
    ("BENEFIT", "wellness", r"wellness|gym(?: membership)?"),
    ("PLAN_TIER", "basic", r"basic"),
    ("PLAN_TIER", "standard", r"standard"),
    ("PLAN_TIER", "premium", r"premium"),
    ("POLICY", "remote_work", r"remote work(?:ing)?|work(?:ing)? from home|wfh|hybrid"),
    ("POLICY", "dress_code", r"dress code"),
    ("POLICY", "expenses", r"expenses?|reimburse(?:ment)?s?"),
    ("POLICY", "overtime", r"overtime"),
    ("POLICY", "notice_period", r"notice period|resign(?:ation)?|quit my job"),
    ("POLICY", "sick_leave", r"sick(?: leave)? policy|doctor'?s? note|medical cert(?:ificate)?"),
    ("POLICY", "parental_leave", r"parental(?: leave)? policy|maternity policy|paternity policy"),
    ("POLICY", "equipment", r"equipment(?: policy)?|laptop policy|home office (?:equipment|stipend)"),
    ("POLICY", "referral", r"referral(?: bonus)?(?: policy)?|refer a friend"),
    ("POLICY", "bereavement", r"bereavement(?: leave)?|compassionate leave"),
    ("POLICY", "performance", r"performance review(?:s)?|appraisal|promotion"),
    ("DEPARTMENT", "Engineering", r"engineering"),
    ("DEPARTMENT", "Marketing", r"marketing"),
    ("DEPARTMENT", "People & HR", r"people (?:&|and) hr|human resources"),
]


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _future(d: date | None, today: date) -> date | None:
    """A date written without a year means the next occurrence."""
    if d and d < today:
        return _safe_date(d.year + 1, d.month, d.day)
    return d


def _parse_date(m: re.Match, kind: str, today: date) -> date | None:
    g = m.groups()
    if kind == "iso":
        return _safe_date(int(g[0]), int(g[1]), int(g[2]))
    if kind == "slash":                                 # day/month[/year]
        if g[2]:
            year = int(g[2]) + (2000 if len(g[2]) == 2 else 0)
            return _safe_date(year, int(g[1]), int(g[0]))
        return _future(_safe_date(today.year, int(g[1]), int(g[0])), today)
    if kind in ("day_month", "month_day"):
        day, month = (g[0], g[1]) if kind == "day_month" else (g[1], g[0])
        d = _safe_date(int(g[2]) if g[2] else today.year, MONTHS[month.lower()], int(day))
        return d if g[2] else _future(d, today)
    if kind == "relative":
        word = g[0].lower()
        offset = 2 if word == "day after tomorrow" else 0 if word == "today" else 1
        return today + timedelta(days=offset)
    if kind == "weekday":
        target = WEEKDAYS[g[1].lower()]
        ahead = (target - today.weekday()) % 7 or 7     # next occurrence, never today
        return today + timedelta(days=ahead)
    if kind == "next_week":
        return today + timedelta(days=7 - today.weekday())
    return None


_DATE_PATTERNS = [
    ("iso", r"\b(\d{4})-(\d{2})-(\d{2})\b"),
    ("slash", r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b"),
    ("day_month", rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MONTH_ALT})\b(?:,?\s+(\d{{4}}))?"),
    ("month_day", rf"\b({_MONTH_ALT})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?"),
    ("relative", r"\b(day after tomorrow|today|tomorrow|tmrw)\b"),
    ("weekday", rf"\b(?:(next|this|coming|on)\s+)?({_WEEKDAY_ALT})\b"),
    ("next_week", r"\b(next week)\b"),
]


def _month_value(word: str, year: str | None, today: date) -> str:
    word = word.lower()
    if word in ("last", "previous"):
        first = today.replace(day=1) - timedelta(days=1)
        return f"{first.year}-{first.month:02d}"
    if word in ("this", "current"):
        return f"{today.year}-{today.month:02d}"
    month = MONTHS[word]
    y = int(year) if year else (today.year if month <= today.month else today.year - 1)
    return f"{y}-{month:02d}"                            # most recent past/current month


def extract_entities(text: str, today: date | None = None, known_people=()) -> list[Entity]:
    today = today or date.today()
    found: list[Entity] = []

    def add(label, m, value, group=0):
        if value is not None:
            found.append(Entity(label, m.group(group), value, m.start(group), m.end(group)))

    for kind, pattern in _DATE_PATTERNS:
        for m in re.finditer(pattern, text, re.I):
            add("DATE", m, _parse_date(m, kind, today))

    for m in re.finditer(rf"\b(last|previous|this|current)\s+month\b|\b({_MONTH_ALT})\b(?:\s+(\d{{4}}))?", text, re.I):
        if m.group(1):
            add("MONTH", m, _month_value(m.group(1), None, today))
            continue
        if m.group(2).lower() == "may" and not (
                m.group(3) or re.search(r"\b(in|for|of|from|since)\s+$", text[:m.start()], re.I)):
            continue                                     # "May I ..." is a modal verb
        add("MONTH", m, _month_value(m.group(2), m.group(3), today))

    for m in re.finditer(rf"\b({_NUM_ALT})\s+(?:working\s+|business\s+)?(days?|weeks?)\b", text, re.I):
        n = int(m.group(1)) if m.group(1).isdigit() else _NUMBER_WORDS[m.group(1).lower()]
        add("DURATION", m, n * (5 if m.group(2).lower().startswith("week") else 1))

    for m in re.finditer(r"(?:[$£€₹]|(?:Rs\.?|INR)\s*)\s?(\d+(?:,\d+)*(?:\.\d+)?)", text, re.I):
        val = m.group(1).replace(",", "")
        if val:
            add("MONEY", m, float(val))
    for m in re.finditer(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b", text):
        add("EMAIL", m, m.group().lower())
    for m in re.finditer(r"\b[Ee]\d{4}\b", text):
        add("EMPLOYEE_ID", m, m.group().upper())
    for m in re.finditer(r"\b[Ll][Rr]-?\d{1,4}\b", text):
        digits = re.search(r"\d+", m.group()).group()
        add("REQUEST_ID", m, f"LR-{int(digits):04d}")

    for label, value, pattern in _GAZETTEER:
        for m in re.finditer(rf"(?<!\w)(?:{pattern})(?!\w)", text, re.I):
            add(label, m, value)

    for full in known_people:
        for m in re.finditer(rf"\b{re.escape(full)}\b", text, re.I):
            add("PERSON", m, full)
        first = full.split()[0]
        for m in re.finditer(rf"\b{re.escape(first)}\b", text):   # capitalised first name only
            add("PERSON", m, full)
    intro = r"(?i:\b(?:my name is|i am|i'm|this is|call me))\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"
    for m in re.finditer(intro, text):
        if m.group(1).split()[0].lower() not in MONTHS and m.group(1).split()[0].lower() not in WEEKDAYS:
            add("PERSON", m, m.group(1), group=1)

    # Resolve overlaps: longest span wins, then earliest.
    kept: list[Entity] = []
    for ent in sorted(found, key=lambda e: (-(e.end - e.start), e.start)):
        if all(ent.end <= k.start or ent.start >= k.end for k in kept):
            kept.append(ent)
    return sorted(kept, key=lambda e: e.start)


# --------------------------------------------------------------------------- sentiment

_POLARITY = {
    # positive
    "good": 2, "great": 3, "excellent": 3, "amazing": 3, "awesome": 3, "happy": 2, "glad": 2,
    "love": 3, "thanks": 2, "thank": 2, "helpful": 2, "nice": 2, "perfect": 3, "wonderful": 3,
    "excited": 2, "cool": 1, "fantastic": 3, "pleased": 2, "appreciate": 2, "best": 2,
    "brilliant": 3, "easy": 1, "fine": 1,
    # negative
    "bad": -2, "terrible": -3, "awful": -3, "horrible": -3, "hate": -3, "sad": -2, "angry": -3,
    "upset": -2, "frustrated": -2, "frustrating": -2, "annoyed": -2, "annoying": -2,
    "stressed": -2, "worried": -2, "disappointed": -2, "unfair": -2, "wrong": -2, "broken": -2,
    "useless": -3, "stupid": -3, "confusing": -2, "confused": -1, "problem": -1, "issue": -1,
    "missing": -2, "late": -1, "unhappy": -2, "ridiculous": -2, "worst": -3, "incorrect": -2,
    "overworked": -2, "exhausted": -2, "furious": -3, "unacceptable": -3, "rubbish": -2,
}
_NEGATORS = {"not", "no", "never", "n't", "hardly", "without", "nothing", "nobody"}
_INTENSIFIERS = {"very": 1.5, "really": 1.4, "so": 1.3, "extremely": 1.8, "super": 1.5,
                 "totally": 1.4, "absolutely": 1.5, "too": 1.2, "incredibly": 1.7}


@dataclass
class Sentiment:
    score: float          # compound score in [-1, 1]
    label: str            # positive | neutral | negative

    def __repr__(self) -> str:
        return f"{self.label} ({self.score:+.2f})"


def sentiment(tokens: list[str]) -> Sentiment:
    total, negate_window, boost = 0.0, 0, 1.0
    for tok in tokens:
        low = tok.lower()
        if not re.search(r"\w", tok):
            negate_window = 0                            # punctuation ends a negation scope
            continue
        if low in _NEGATORS:
            negate_window = 3
            continue
        if low in _INTENSIFIERS:
            boost *= _INTENSIFIERS[low]
            continue
        if low in _POLARITY:
            value = _POLARITY[low] * boost
            if tok.isupper() and len(tok) > 1:
                value *= 1.3                             # SHOUTING amplifies
            if negate_window:
                value *= -0.6
            total += value
        boost = 1.0
        negate_window = max(0, negate_window - 1)
    exclaims = min(tokens.count("!"), 3)
    if total:
        total += math.copysign(0.3 * exclaims, total)
    score = total / math.sqrt(total * total + 15)
    label = "positive" if score >= 0.25 else "negative" if score <= -0.25 else "neutral"
    return Sentiment(round(score, 3), label)


# --------------------------------------------------------------------------- pipeline

@dataclass
class Analysis:
    text: str
    tokens: list[str] = field(default_factory=list)
    pos: list[tuple[str, str]] = field(default_factory=list)
    entities: list[Entity] = field(default_factory=list)
    sentiment: Sentiment = field(default_factory=lambda: Sentiment(0.0, "neutral"))


def analyze(text: str, today: date | None = None, known_people=()) -> Analysis:
    text = normalize(text)
    tokens = tokenize(text)
    return Analysis(text, tokens, pos_tag(tokens),
                    extract_entities(text, today, known_people), sentiment(tokens))
