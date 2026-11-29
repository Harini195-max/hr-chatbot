
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta

from .api import HRAPIError
from .nlu import FALLBACK, Turn
from .responses import Card, ListBlock, Response
from .utils import add_working_days, fmt_date, is_working_day, money, working_days


DIGRESSION_CONFIDENCE = 0.55


class Flow:
    title = "task"
    intents: tuple[str, ...] = ()
    done = False

    def start(self, turn: Turn | None, bot) -> Response:
        raise NotImplementedError

    def handle(self, turn: Turn, bot) -> Response | None:
        
        raise NotImplementedError

    def reprompt(self, bot) -> Response:
        raise NotImplementedError

    def is_digression(self, turn: Turn) -> bool:
        return (turn.intent not in (FALLBACK, "affirm", "deny", *self.intents)
                and turn.confidence >= DIGRESSION_CONFIDENCE)


@dataclass
class Slot:
    name: str
    prompt: str
    quick_replies: list[str] = field(default_factory=list)


class FormFlow(Flow):
    slots: list[Slot] = []
    confirm = True
    max_retries = 3
    change_hint = "No problem. Tell me what to change, or say cancel."

    def __init__(self, initial: dict | None = None):
        self.initial = dict(initial or {})     # candidate values, e.g. from context
        self.values: dict = {}
        self.awaiting: str | None = None
        self.confirming = False
        self.retries = 0
        self.done = False


    def extract(self, turn: Turn, bot) -> dict:
        
        return {}

    def validate(self, name: str, value, bot):
        
        return value

    def precheck(self, bot) -> str | None:
        
        return None

    def prompt(self, slot: Slot, bot) -> Response:
        return Response.text(slot.prompt, quick_replies=slot.quick_replies)

    def confirmation(self, bot) -> Response:
        raise NotImplementedError

    def submit(self, bot) -> Response:
        raise NotImplementedError

    # ---- engine
    def start(self, turn, bot):
        candidates = {**self.initial, **(self.extract(turn, bot) if turn else {})}
        return self.next_step(bot, self._apply(candidates, bot))

    def handle(self, turn, bot):
        if self.confirming:
            if turn.intent == "affirm":
                return self._submit(bot)
            if turn.intent == "deny":
                self.confirming = False
                return Response.text(self.change_hint, quick_replies=["Cancel"])
        candidates = self.extract(turn, bot)
        digression = self.is_digression(turn)
        if digression:   # only accept a direct answer to the question we just asked
            candidates = {k: v for k, v in candidates.items() if k == self.awaiting}
        if not candidates:
            if digression:
                return None
            self.retries += 1
            if self.retries >= self.max_retries:
                self.done = True
                return Response.text(f"Sorry, I'm having trouble understanding, so I've stopped the {self.title}. "
                                     "You can start again any time.", quick_replies=["Help"])
            return self.next_step(bot, "Sorry, I didn't catch that.")
        self.retries = 0
        self.confirming = False
        return self.next_step(bot, self._apply(candidates, bot))

    def _apply(self, candidates: dict, bot) -> str | None:
        for name, value in candidates.items():
            try:
                value = self.validate(name, value, bot)
            except ValueError as exc:
                return str(exc)
            if not name.startswith("_"):
                self.values[name] = value
        return None

    def _missing(self) -> Slot | None:
        return next((s for s in self.slots if s.name not in self.values), None)

    def next_step(self, bot, error: str | None = None) -> Response:
        missing = self._missing()
        if missing is None:
            problem = self.precheck(bot)
            if problem:
                error, missing = problem, self._missing()
        if missing is not None:
            self.awaiting = missing.name
            resp = self.prompt(missing, bot)
        elif self.confirm:
            self.awaiting, self.confirming = None, True
            resp = self.confirmation(bot)
        else:
            resp = self._submit(bot)
        return resp.prepend(error) if error else resp

    def _submit(self, bot) -> Response:
        self.done, self.confirming = True, False
        return self.submit(bot)

    def reprompt(self, bot):
        return self.confirmation(bot) if self.confirming else self.next_step(bot)




_END_MARKERS = {"until", "till", "to", "through", "thru", "end", "ends", "ending", "last"}
_START_MARKERS = {"from", "start", "starts", "starting", "beginning", "begin", "begins", "choose", "chose", "pick", "picked", "on"}
_SAME_DAY = re.compile(r"\b(same day|that day|just (that|the one|one) day|only (that|one) day|single day|just that)\b", re.I)


class LeaveFlow(FormFlow):
    title = "leave request"
    intents = ("apply_leave",)
    slots = [
        Slot("leave_type", "What type of leave is it: annual, sick, parental or unpaid?",
             ["Annual", "Sick", "Parental", "Unpaid"]),
        Slot("start_date", "What's the first day of your leave? You can choose a date below, pick from the calendar, or type one.",
             ["Tomorrow", "Next Monday"]),
        Slot("end_date", "And what's the last day (end date) of your leave? You can choose a date below, pick from the calendar, or give a duration like 'Same day' or '3 days'.",
             ["Same day", "2 days", "1 week"]),
    ]
    change_hint = ("No problem. Tell me what to change, e.g. 'make it sick leave' or 'end on Friday', "
                   "or say cancel.")

    def __init__(self, initial=None):
        super().__init__(initial)
        self.pending_days: int | None = None
        self.days = 0
        self.available: float | None = None

    def prompt(self, slot, bot):
        if slot.name == "start_date":
            t = bot.today
            tomorrow = t + timedelta(days=1)
            days_until_mon = (0 - t.weekday()) % 7
            if days_until_mon <= 0:
                days_until_mon += 7
            next_mon = t + timedelta(days=days_until_mon)
            days_until_fri = (4 - t.weekday()) % 7
            if days_until_fri <= 0:
                days_until_fri += 7
            next_fri = t + timedelta(days=days_until_fri)
            next_week = t + timedelta(days=7)

            chips = [
                "Tomorrow",
                "Next Monday",
                next_fri.strftime("%a %d %b"),
                next_week.strftime("%a %d %b"),
            ]
            unique_chips = list(dict.fromkeys(chips))
            return Response.text(slot.prompt, quick_replies=unique_chips)
        if slot.name == "end_date":
            start = self.values.get("start_date") or bot.today
            chips = ["Same day"]
            days_to_fri = (4 - start.weekday()) % 7
            if days_to_fri > 0:
                fri = start + timedelta(days=days_to_fri)
                chips.append(fri.strftime("%a %d %b"))
            chips.extend(["2 days", "3 days", "1 week"])
            unique_chips = list(dict.fromkeys(chips))
            return Response.text(slot.prompt, quick_replies=unique_chips)
        return super().prompt(slot, bot)

    def extract(self, turn, bot):
        c = {}
        if turn.ent("LEAVE_TYPE"):
            c["leave_type"] = turn.value("LEAVE_TYPE")
        dates = turn.ents("DATE")
        if len(dates) >= 2:
            c["start_date"], c["end_date"] = dates[0].value, dates[1].value
        elif dates:
            words = turn.text[:dates[0].start].lower().split()
            marker = words[-2] if len(words) > 1 and words[-1] == "on" else (words[-1] if words else "")
            if marker in _END_MARKERS or (marker not in _START_MARKERS and self.awaiting == "end_date"):
                c["end_date"] = dates[0].value
            else:
                c["start_date"] = dates[0].value
        start = c.get("start_date") or self.values.get("start_date")
        if _SAME_DAY.search(turn.text) and start:
            c["end_date"] = start
        if turn.ent("DURATION"):
            if start:
                c["end_date"] = add_working_days(start, turn.value("DURATION"), bot.holidays())
            else:
                self.pending_days = turn.value("DURATION")
                c["_duration"] = self.pending_days
        elif self.pending_days and "start_date" in c and "end_date" not in c:
            c["end_date"] = add_working_days(c["start_date"], self.pending_days, bot.holidays())
            self.pending_days = None
        return c

    def validate(self, name, value, bot):
        if name == "start_date":
            if value < bot.today:
                raise ValueError(f"{fmt_date(value)} is in the past. Leave has to start today or later.")
            if self.values.get("end_date") and self.values["end_date"] < value:
                del self.values["end_date"]          # stale end date; ask again
        if name == "end_date":
            start = self.values.get("start_date")
            if start and value < start:
                raise ValueError(f"The last day ({fmt_date(value)}) is before the first day ({fmt_date(start)}).")
        return value

    def precheck(self, bot):
        start, end, kind = self.values["start_date"], self.values["end_date"], self.values["leave_type"]
        self.days = working_days(start, end, bot.holidays())
        if self.days == 0:
            del self.values["start_date"], self.values["end_date"]
            return ("That period is only weekends or public holidays, so there's nothing to book. "
                    "Please pick different dates.")
        holidays = bot.holidays()                      # trim non-working days off both ends
        while not is_working_day(start, holidays):
            start += timedelta(days=1)
        while not is_working_day(end, holidays):
            end -= timedelta(days=1)
        self.values["start_date"], self.values["end_date"] = start, end
        self.available = None
        if kind != "unpaid":
            self.available = bot.client.leave_balance(bot.employee_id)[kind]["available"]
            if self.days > self.available:
                del self.values["end_date"]
                return (f"That's {self.days} working days, but you only have {self.available:g} {kind} days "
                        "available. Pick an earlier last day, say 'make it unpaid', or cancel.")
        return None

    def confirmation(self, bot):
        start, end = self.values["start_date"], self.values["end_date"]
        fields = [("Type", self.values["leave_type"].title() + " leave"), ("From", fmt_date(start)),
                  ("To", fmt_date(end)), ("Working days", str(self.days))]
        if self.available is not None:
            fields.append(("Balance after", f"{self.available - self.days:g} days"))
        skipped = sorted(h for h in bot.holidays() if start <= h <= end and h.weekday() < 5)
        footer = f"Excludes public holiday(s): {', '.join(fmt_date(h) for h in skipped)}" if skipped else ""
        return Response([Card("Confirm leave request", fields, footer=footer), "Shall I submit this?"],
                        ["Yes", "No", "Cancel"])

    def submit(self, bot):
        v = self.values
        try:
            req = bot.client.create_leave_request(bot.employee_id, v["leave_type"],
                                                  v["start_date"].isoformat(), v["end_date"].isoformat())
        except HRAPIError as exc:
            if exc.status >= 500:
                raise
            return Response.text(f"The HR system rejected the request: {exc.message}.",
                                 quick_replies=["Apply for leave", "My leave requests"])
        bot.ctx.set_context("leave", 3)
        status = req["status"]
        note = (f"It's been sent to {req['approver']} for approval." if status == "pending"
                else "Short sick leave is approved automatically.")
        resp = Response([Card("Leave request submitted",
                              [("Reference", req["id"]), ("Status", status.title()), ("Approver", req["approver"])]),
                         note], ["My leave requests", "Leave balance"])
        if v["leave_type"] == "sick":
            resp.add("Get well soon!")
        return resp


# --------------------------------------------------------------------------- cancel leave

class CancelLeaveFlow(FormFlow):
    title = "leave cancellation"
    intents = ("cancel_leave",)
    slots = [
        Slot("request_id", "Which leave request would you like to cancel? (e.g. LR-0001)"),
    ]
    change_hint = "Tell me which leave request ID you'd like to cancel, or say abort."

    def __init__(self, initial: dict | None = None):
        super().__init__(initial)
        self.req_info: dict | None = None

    def _active_requests(self, bot) -> list[dict]:
        all_reqs = bot.client.leave_requests(bot.employee_id)
        return [r for r in all_reqs if r["status"] in ("pending", "approved")]

    def extract(self, turn, bot):
        c = {}
        if turn.ent("REQUEST_ID"):
            c["request_id"] = turn.value("REQUEST_ID")
        else:
            m = re.search(r"\b(?:LR|lr)-?(\d{1,4})\b", turn.text)
            if m:
                c["request_id"] = f"LR-{int(m.group(1)):04d}"
            elif turn.text.strip().isdigit():
                c["request_id"] = f"LR-{int(turn.text.strip()):04d}"
        return c

    def start(self, turn, bot):
        active = self._active_requests(bot)
        if not active:
            self.done = True
            return Response.text("You don't have any active or upcoming leave requests to cancel.",
                                 quick_replies=["Apply for leave", "Leave balance"])
        candidates = {**self.initial, **(self.extract(turn, bot) if turn else {})}
        if not candidates.get("request_id") and len(active) == 1:
            candidates["request_id"] = active[0]["id"]
            self.req_info = active[0]
        return self.next_step(bot, self._apply(candidates, bot))

    def validate(self, name, value, bot):
        if name == "request_id":
            val = str(value).upper().strip()
            if not re.match(r"^LR-\d{4}$", val):
                m = re.search(r"\d+", val)
                if m:
                    val = f"LR-{int(m.group()):04d}"
                else:
                    raise ValueError(f"'{value}' is not a valid leave request ID (e.g. LR-0001).")
            active = self._active_requests(bot)
            match = next((r for r in active if r["id"] == val), None)
            if not match:
                active_ids = [r["id"] for r in active]
                options = f" Active requests: {', '.join(active_ids)}." if active_ids else ""
                raise ValueError(f"I couldn't find an active leave request '{val}'.{options}")
            self.req_info = match
            return val
        return value

    def prompt(self, slot, bot):
        active = self._active_requests(bot)
        items = [f"{r['id']}: {r['leave_type'].title()} leave ({fmt_date(r['start_date'])} to {fmt_date(r['end_date'])}, {r['days']:g} days, {r['status'].upper()})"
                 for r in active]
        return Response([ListBlock("Your active leave requests", items), slot.prompt],
                        [r["id"] for r in active] + ["Cancel"])

    def confirmation(self, bot):
        r = self.req_info
        if not r:
            active = self._active_requests(bot)
            r = next((x for x in active if x["id"] == self.values.get("request_id")), None)
            self.req_info = r
        if not r:
            return Response.text("Could not find the request details.")
        card = Card("Confirm leave cancellation", [
            ("Reference", r["id"]),
            ("Type", f"{r['leave_type'].title()} leave"),
            ("Dates", f"{fmt_date(r['start_date'])} to {fmt_date(r['end_date'])}"),
            ("Working days", f"{r['days']:g} days"),
            ("Status", r["status"].title()),
        ], footer="Cancelling this will return the days to your available balance.")
        return Response([card, f"Are you sure you want to cancel request {r['id']}?"], ["Yes", "No", "Cancel"])

    def submit(self, bot):
        req_id = self.values["request_id"]
        try:
            res = bot.client.cancel_leave_request(bot.employee_id, req_id)
        except HRAPIError as exc:
            if exc.status >= 500:
                raise
            return Response.text(f"Could not cancel request: {exc.message}.",
                                 quick_replies=["My leave requests", "Leave balance"])
        card = Card("Leave request cancelled", [
            ("Reference", res["id"]),
            ("Type", f"{res['leave_type'].title()} leave"),
            ("Status", "Cancelled"),
            ("Refunded days", f"{res['refunded_days']:g} days"),
        ], footer="Your leave balance has been updated.")
        return Response([card, f"Leave request {res['id']} has been successfully cancelled."],
                        ["Leave balance", "My leave requests", "Apply for leave"])


# --------------------------------------------------------------------------- benefits enrollment

class BenefitsEnrollFlow(FormFlow):
    title = "benefits enrollment"
    intents = ("benefits_enroll",)
    slots = [
        Slot("benefit", "Which benefit would you like to enroll in?",
             ["Health insurance", "Dental", "Vision", "401(k)", "Wellness"]),
        Slot("tier", "Which plan would you like?"),
    ]

    def extract(self, turn, bot):
        c = {}
        if turn.ent("BENEFIT"):
            c["benefit"] = turn.value("BENEFIT")
        if turn.ent("PLAN_TIER"):
            c["tier"] = turn.value("PLAN_TIER")
        return c

    def _plans(self, bot, benefit):
        return bot.client.benefit_plans(benefit)

    def validate(self, name, value, bot):
        if name == "benefit":
            plans = self._plans(bot, value)
            if not plans:
                raise ValueError(f"I don't know a '{value}' benefit.")
            if len(plans) == 1:                       # only one plan, so nothing to ask
                self.values["tier"] = plans[0]["tier"]
            elif self.values.get("tier") not in {p["tier"] for p in plans}:
                self.values.pop("tier", None)
        if name == "tier" and "benefit" in self.values:
            tiers = [p["tier"] for p in self._plans(bot, self.values["benefit"])]
            if value not in tiers:
                raise ValueError(f"That benefit doesn't have a {value} plan. Options: {', '.join(tiers)}.")
        return value

    def prompt(self, slot, bot):
        if slot.name == "tier":
            plans = self._plans(bot, self.values["benefit"])
            card = Card(f"{plans[0]['label']} plans",
                        [(p["tier"].title(), f"{money(p['monthly_cost'])}/month. {p['description']}") for p in plans])
            return Response([card, slot.prompt], [p["tier"].title() for p in plans])
        return super().prompt(slot, bot)

    def confirmation(self, bot):
        plan = next(p for p in self._plans(bot, self.values["benefit"]) if p["tier"] == self.values["tier"])
        effective = (bot.today.replace(day=1) + timedelta(days=32)).replace(day=1)
        card = Card("Confirm enrollment", [("Benefit", plan["label"]), ("Plan", plan["tier"].title()),
                                           ("Cost", f"{money(plan['monthly_cost'])}/month"),
                                           ("Starts", fmt_date(effective))], footer=plan["description"])
        return Response([card, "Shall I enroll you?"], ["Yes", "No", "Cancel"])

    def submit(self, bot):
        try:
            res = bot.client.enroll(bot.employee_id, self.values["benefit"], self.values["tier"])
        except HRAPIError as exc:
            if exc.status >= 500:
                raise
            return Response.text(f"{exc.message}.", quick_replies=["What am I enrolled in?"])
        changed = f" (changed from {res['changed_from']})" if res["changed_from"] else ""
        return Response([f"Done! You're enrolled in the {res['tier']} {res['label']} plan{changed}, "
                         f"effective {fmt_date(res['effective'])}. {money(res['monthly_cost'])} a month will be "
                         "deducted from your pay."], ["What am I enrolled in?", "Show my payslip"])


# --------------------------------------------------------------------------- identification

class IdentifyFlow(FormFlow):
    """Asks who the user is before running a personal request, then resumes that request."""
    title = "sign-in"
    intents = ("identify",)
    confirm = False
    slots = [Slot("employee", "First I need to know who you are. What's your employee ID (e.g. E1001) "
                              "or work email?", ["E1001", "E1002"])]

    def __init__(self, pending: Turn | None = None):
        super().__init__()
        self.pending = pending

    def extract(self, turn, bot):
        found = turn.value("EMPLOYEE_ID") or turn.value("EMAIL")
        return {"employee": found} if found else {}

    def validate(self, name, value, bot):
        try:
            return bot.client.find_employee(value)
        except HRAPIError as exc:
            if exc.status == 404:
                raise ValueError(f"I couldn't find an employee matching '{value}'. Please check it and try again.")
            raise

    def submit(self, bot):
        emp = self.values["employee"]
        bot.ctx.employee = emp
        resp = Response.text(f"Thanks, {emp['name'].split()[0]}! You're signed in as {emp['name']} "
                             f"({emp['title']}, {emp['department']}).")
        if self.pending is not None:
            resp.extend(bot.dispatch(self.pending))
        else:
            resp.quick_replies = ["Leave balance", "Show my payslip", "What am I enrolled in?"]
        return resp


# --------------------------------------------------------------------------- onboarding (linear)

_DONE = re.compile(r"\b(done|next|finished|complete[d]?|did it|ok|okay|yes|yep|ready)\b", re.I)
_REPEAT = re.compile(r"\b(repeat|again|say that again|what was)\b", re.I)
_PAUSE = re.compile(r"\b(pause|later|stop|skip|exit)\b", re.I)


class OnboardingFlow(Flow):
    title = "onboarding checklist"
    intents = ("onboarding",)

    def __init__(self):
        self.done = False
        self.tasks: list[dict] = []

    def _current(self):
        return next((t for t in self.tasks if not t["done"]), None)

    def _show(self, bot, intro: str = "") -> Response:
        task = self._current()
        total = len(self.tasks)
        if task is None:
            self.done = True
            return Response.text(f"{intro} You've completed all {total} onboarding steps. Welcome aboard!".strip(),
                                 quick_replies=["What benefits do I get?", "Who is my manager?"])
        card = Card(f"Step {task['step']} of {total}: {task['title']}", [], subtitle=task["detail"])
        return Response([p for p in (intro, card, "Say 'done' when you've finished this step.") if p],
                        ["Done", "Repeat", "Pause"])

    def start(self, turn, bot):
        self.tasks = bot.client.onboarding(bot.employee_id)
        completed = sum(t["done"] for t in self.tasks)
        intro = (f"Welcome to Acme, {bot.ctx.employee['name'].split()[0]}! Let's work through your onboarding "
                 "checklist one step at a time." if completed <= 1
                 else f"Welcome back! You've done {completed} of {len(self.tasks)} steps.")
        return self._show(bot, intro)

    def handle(self, turn, bot):
        if _PAUSE.search(turn.text) or turn.intent in ("deny", "cancel"):
            self.done = True
            completed = sum(t["done"] for t in self.tasks)
            return Response.text(f"No problem, I've saved your progress ({completed}/{len(self.tasks)}). "
                                 "Say 'continue onboarding' whenever you're ready.")
        if _REPEAT.search(turn.text):
            return self._show(bot)
        if _DONE.search(turn.text) or turn.intent == "affirm":
            task = self._current()
            bot.client.complete_onboarding_step(bot.employee_id, task["step"])
            task["done"] = True
            return self._show(bot, f"Great, '{task['title']}' is ticked off.")
        if self.is_digression(turn):
            return None
        return self._show(bot, "This checklist goes in order, so let's finish the current step first.")

    def reprompt(self, bot):
        return self._show(bot)
