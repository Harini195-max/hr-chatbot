
from __future__ import annotations

from datetime import date
from typing import Callable

from .api import HRAPIError
from .flows import BenefitsEnrollFlow, CancelLeaveFlow, IdentifyFlow, LeaveFlow, OnboardingFlow
from .responses import Card, ListBlock, Response
from .utils import fmt_date, fmt_month, money

HANDLERS: dict[str, tuple[Callable, bool]] = {}

MENU = ["Apply for leave", "Leave balance", "Show my payslip", "Benefits", "Start onboarding", "Public holidays"]
SMALL_TALK = ("goodbye", "thanks", "how_are_you", "bot_identity", "joke")


def handles(*intents: str, auth: bool = False):
    def register(fn):
        for intent in intents:
            HANDLERS[intent] = (fn, auth)
        return fn
    return register


# --------------------------------------------------------------------------- small talk & meta

@handles("greet")
def greet(turn, bot):
    emp = bot.ctx.employee
    hello = f"Hi {emp['name'].split()[0]}!" if emp else bot.pick("greet")
    return Response.text(f"{hello} I'm Emma, your HR assistant. I can help with leave, payroll, benefits, "
                         "onboarding and HR policies.", quick_replies=MENU)


@handles(*SMALL_TALK)
def small_talk(turn, bot):
    return Response.text(bot.pick(turn.intent))


@handles("help")
def help_menu(turn, bot):
    return Response([ListBlock("Here's what I can do:", [
        "Leave: 'book annual leave', 'leave balance', 'cancel leave'",
        "Payroll: 'show my payslip', 'how much tax did I pay in August?', 'when is payday?'",
        "Benefits: 'what benefits do I get?', 'enroll me in dental', 'what's the 401k match?'",
        "Onboarding: 'start onboarding'",
        "Company info: 'who is my manager?', 'public holidays', 'remote work policy'",
        "Support: 'talk to a human'",
    ])], MENU)


@handles("affirm")
def affirm(turn, bot):
    if bot.ctx.pop_context("offer_human") is not None:
        return human_agent(turn, bot)
    offer = bot.ctx.pop_context("offer_enroll")
    if offer:
        return bot.start_flow(BenefitsEnrollFlow({"benefit": offer["benefit"]}), None)
    return Response.text("Great! What would you like to do next?", quick_replies=MENU)


@handles("deny")
def deny(turn, bot):
    for name in ("offer_human", "offer_enroll"):
        bot.ctx.pop_context(name)
    return Response.text("No problem. Is there anything else I can help with?", quick_replies=MENU)


@handles("cancel")
def cancel(turn, bot):
    if turn.text.lower().strip() in ("quit", "exit") and not bot.ctx.flows:
        return Response.text(bot.pick("goodbye"))
    return Response.text("There's nothing in progress to cancel. To withdraw a leave request that's "
                         "already submitted, please ask your manager.", quick_replies=MENU)


@handles("human_agent")
def human_agent(turn, bot):
    transcript = "\n".join(f"{who}: {msg}" for who, msg in bot.ctx.history[-10:])
    ticket = bot.client.create_ticket(bot.employee_id or "anonymous", "Escalated from HR chatbot", transcript)
    contact = f" at {bot.ctx.employee['email']}" if bot.ctx.employee else ""
    return Response([Card("HR ticket created", [("Ticket", ticket["id"]), ("Status", "Open"),
                                                ("Response time", f"Within {ticket['sla']}")]),
                     f"I've passed our conversation to the HR team. Someone will contact you{contact} soon."])


# --------------------------------------------------------------------------- identity

@handles("identify")
def identify(turn, bot):
    if bot.ctx.employee and not (turn.ent("EMPLOYEE_ID") or turn.ent("EMAIL")):
        return Response.text(f"You're signed in as {bot.ctx.employee['name']}. Say 'log out' to switch user.")
    return bot.start_flow(IdentifyFlow(), turn)


@handles("logout")
def logout(turn, bot):
    name = bot.ctx.employee["name"] if bot.ctx.employee else None
    bot.reset()
    return Response.text(f"You've been signed out{', ' + name if name else ''}. See you next time!")


# --------------------------------------------------------------------------- leave

@handles("apply_leave", auth=True)
def apply_leave(turn, bot):
    return bot.start_flow(LeaveFlow(), turn)


@handles("leave_balance", auth=True)
def leave_balance(turn, bot):
    balance = bot.client.leave_balance(bot.employee_id)
    bot.ctx.set_context("leave", 3)
    kind = turn.value("LEAVE_TYPE")
    if kind == "unpaid":
        return Response.text("Unpaid leave doesn't have a balance. It just needs manager approval.")
    if kind:
        b = balance[kind]
        return Response.text(f"You have {b['available']:g} {kind} leave days available "
                             f"({b['used']:g} used, {b['pending']:g} pending approval, out of {b['entitled']:g}).",
                             quick_replies=["Apply for leave", "My leave requests"])
    fields = [(k.title(), f"{b['available']:g} available ({b['used']:g} used, {b['pending']:g} pending, "
                          f"{b['entitled']:g} total)") for k, b in sorted(balance.items())]
    return Response([Card("Your leave balance", fields, footer="Unpaid leave has no limit.")],
                    ["Apply for leave", "My leave requests"])


@handles("leave_status", auth=True)
def leave_status(turn, bot):
    requests = bot.client.leave_requests(bot.employee_id)
    if not requests:
        return Response.text("You don't have any leave requests yet.", quick_replies=["Apply for leave"])
    items = [f"{r['id']}: {r['leave_type'].title()}, {fmt_date(r['start_date'])} to {fmt_date(r['end_date'])} "
             f"({r['days']:g} days), {r['status'].upper()}" for r in requests]
    pending = sum(r["status"] == "pending" for r in requests)
    return Response([ListBlock("Your leave requests", items),
                     f"{pending} request(s) still waiting for approval." if pending else "Everything has been approved."],
                    ["Leave balance", "Apply for leave", "Cancel a leave request"])


@handles("cancel_leave", auth=True)
def cancel_leave(turn, bot):
    import re
    req_id = turn.value("REQUEST_ID")
    if not req_id:
        m = re.search(r"\b(?:lr-?)?(\d{1,4})\b", turn.text, re.I)
        if m and ("lr" in turn.text.lower() or "request" in turn.text.lower()):
            req_id = f"LR-{int(m.group(1)):04d}"
    initial = {"request_id": req_id} if req_id else {}
    return bot.start_flow(CancelLeaveFlow(initial), turn)


# --------------------------------------------------------------------------- payroll

def _prev_month(ym: str) -> str:
    year, month = map(int, ym.split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


@handles("payslip", auth=True)
def payslip(turn, bot):
    ctx = bot.ctx.get_context("payroll") or {}
    month = turn.value("MONTH") or ctx.get("month") or "latest"
    try:
        slip = bot.client.payslip(bot.employee_id, month)
    except HRAPIError as exc:
        if exc.status != 404:
            raise
        slips = bot.client.payslips(bot.employee_id)
        if not slips:
            return Response.text("You don't have any payslips yet. Your first one arrives on your first payday.",
                                 quick_replies=["When is payday?"])
        return Response.text(f"I couldn't find a payslip for {fmt_month(month)}. I have payslips from "
                             f"{fmt_month(slips[0]['month'])} to {fmt_month(slips[-1]['month'])}.",
                             quick_replies=[f"Payslip for {fmt_month(slips[-1]['month'])}"])
    bot.ctx.set_context("payroll", 3, month=slip["month"])
    period = fmt_month(slip["month"])
    words = turn.words
    quick = [f"Payslip for {fmt_month(_prev_month(slip['month']))}", "When is payday?"]
    if words & {"tax", "taxes", "taxed"}:
        answer = (f"In {period} you paid {money(slip['income_tax'])} in income tax and "
                  f"{money(slip['social_security'])} in social security.")
    elif words & {"net", "home", "take"}:
        answer = f"Your take-home pay for {period} was {money(slip['net'])}, paid on {fmt_date(slip['pay_date'])}."
    elif words & {"gross"}:
        answer = f"Your gross pay for {period} was {money(slip['gross'])}."
    elif words & {"401k", "retirement", "pension"}:
        answer = f"In {period}, {money(slip['retirement'])} went into your 401(k), and Acme matched it."
    elif words & {"deduction", "deductions", "deducted"}:
        total = slip["gross"] - slip["net"]
        answer = (f"Total deductions in {period} were {money(total)}: tax {money(slip['income_tax'])}, social "
                  f"security {money(slip['social_security'])}, 401(k) {money(slip['retirement'])}, "
                  f"benefits {money(slip['benefits'])}.")
    else:
        card = Card(f"Payslip: {period}", [
            ("Pay date", fmt_date(slip["pay_date"])), ("Gross pay", money(slip["gross"])),
            ("Income tax", f"-{money(slip['income_tax'])}"), ("Social security", f"-{money(slip['social_security'])}"),
            ("401(k)", f"-{money(slip['retirement'])}"), ("Benefits", f"-{money(slip['benefits'])}"),
            ("Net pay", money(slip["net"]))])
        return Response([card], quick)
    return Response.text(answer, quick_replies=["Show full payslip", *quick])


@handles("pay_date")
def pay_date(turn, bot):
    info = bot.client.next_payday()
    days = info["days_until"]
    when = "today!" if days == 0 else f"in {days} day{'s' if days != 1 else ''}."
    bot.ctx.set_context("payroll", 3, **(bot.ctx.get_context("payroll") or {}))
    return Response.text(f"The next payday is {fmt_date(info['date'])}, {when} We pay {info['frequency']}.",
                         quick_replies=["Show my payslip"])


# --------------------------------------------------------------------------- benefits

def _benefit_from(turn, bot) -> str | None:
    """The benefit entity, or the one we were just talking about (context carry-over)."""
    return turn.value("BENEFIT") or (bot.ctx.get_context("benefits") or {}).get("benefit")


@handles("benefits_info")
def benefits_info(turn, bot):
    benefit = _benefit_from(turn, bot)
    plans = bot.client.benefit_plans(benefit)
    if not benefit:
        grouped: dict[str, list[str]] = {}
        for p in plans:
            grouped.setdefault(p["label"], []).append(f"{p['tier']} {money(p['monthly_cost'])}/mo")
        return Response([ListBlock("Acme benefits (employee cost per month):",
                                   [f"{label}: {', '.join(tiers)}" for label, tiers in grouped.items()]),
                         "Ask about any of them for details."],
                        ["Health insurance", "Dental", "401(k)", "What am I enrolled in?"])
    bot.ctx.set_context("benefits", 3, benefit=benefit)
    card = Card(f"{plans[0]['label']}", [(p["tier"].title(), f"{money(p['monthly_cost'])}/month. {p['description']}")
                                         for p in plans])
    return Response([card], [f"Enroll me in {plans[0]['label'].lower()}", "What am I enrolled in?"])


@handles("benefits_enrolled", auth=True)
def benefits_enrolled(turn, bot):
    enrolled = bot.client.enrollments(bot.employee_id)
    benefit = turn.value("BENEFIT")
    if benefit:
        bot.ctx.set_context("benefits", 3, benefit=benefit)
        match = next((e for e in enrolled if e["benefit"] == benefit), None)
        if match:
            return Response.text(f"Yes, you're on the {match['tier']} {match['label']} plan "
                                 f"({money(match['monthly_cost'])}/month) since {fmt_date(match['since'])}.")
        label = bot.client.benefit_plans(benefit)[0]["label"]
        bot.ctx.set_context("offer_enroll", 1, benefit=benefit)
        return Response.text(f"No, you're not enrolled in {label}. Would you like to enroll?",
                             quick_replies=["Yes", "No"])
    if not enrolled:
        return Response.text("You're not enrolled in any benefits yet.", quick_replies=["Benefits"])
    total = sum(e["monthly_cost"] for e in enrolled)
    return Response([Card("Your benefits", [(e["label"], f"{e['tier'].title()}, {money(e['monthly_cost'])}/month")
                                            for e in enrolled], footer=f"Total: {money(total)}/month")],
                    ["Benefits", "Enroll in a benefit"])


@handles("benefits_enroll", auth=True)
def benefits_enroll(turn, bot):
    benefit = _benefit_from(turn, bot)
    return bot.start_flow(BenefitsEnrollFlow({"benefit": benefit} if benefit else {}), turn)


# --------------------------------------------------------------------------- onboarding & company info

@handles("onboarding", auth=True)
def onboarding(turn, bot):
    return bot.start_flow(OnboardingFlow(), turn)


@handles("employee_profile", auth=True)
def employee_profile(turn, bot):
    me = bot.ctx.employee
    person = turn.value("PERSON")
    if person and person != me["name"]:
        try:
            other = bot.client.find_employee(person)
        except HRAPIError:
            return Response.text(f"I couldn't find {person} in the directory.")
        return Response([Card(other["name"], [("Title", other["title"]), ("Department", other["department"]),
                                              ("Email", other["email"])])])
    me = bot.client.find_employee(me["id"])                 # refresh from the system of record
    mgr = me["manager"]
    if turn.words & {"manager", "boss", "report"}:
        return Response.text(f"Your manager is {mgr['name']} ({mgr['email']})." if mgr
                             else "You don't have a manager on record.")
    tenure = (bot.today - date.fromisoformat(me["start_date"])).days
    return Response([Card(me["name"], [("Employee ID", me["id"]), ("Title", me["title"]),
                                       ("Department", me["department"]), ("Manager", mgr["name"] if mgr else "None"),
                                       ("Start date", f"{fmt_date(me['start_date'])} ({tenure // 365}y {tenure % 365 // 30}m)"),
                                       ("Email", me["email"])])])


@handles("holidays")
def holidays(turn, bot):
    upcoming = bot.client.holidays(upcoming=True)[:6]
    if not upcoming:
        return Response.text("There are no more public holidays on the calendar.")
    first = date.fromisoformat(upcoming[0]["date"])
    return Response([ListBlock("Upcoming company holidays", [f"{fmt_date(h['date'])}: {h['name']}" for h in upcoming]),
                     f"The next one is {upcoming[0]['name']}, {(first - bot.today).days} days away."],
                    ["Apply for leave"])


@handles("policy")
def policy(turn, bot):
    key = turn.value("POLICY")
    if not key:
        clean_words = [w for w in turn.text.split() if w.lower() not in {"what", "is", "the", "about", "tell", "me", "policy", "policies", "rules"}]
        clean_query = " ".join(clean_words)
        if clean_query:
            matches = bot.client.search_policies(clean_query)
            if matches:
                top = matches[0]
                footer = "Full policy: intranet > People > Policies"
                other_suggestions = [m["title"] for m in matches[1:4]]
                return Response([Card(top["title"], [], subtitle=top["summary"], footer=footer)],
                                other_suggestions + ["Talk to a human"])
        titles = [p["title"] for p in bot.client.policies()]
        return Response.text("Which policy are you interested in?", quick_replies=titles[:6])
    doc = bot.client.policy(key)
    return Response([Card(doc["title"], [], subtitle=doc["summary"], footer="Full policy: intranet > People > Policies")],
                    ["Talk to a human", "More policies"])


@handles("ticket_status", auth=True)
def ticket_status(turn, bot):
    tix = bot.client.tickets(bot.employee_id)
    if not tix:
        return Response.text("You don't have any support tickets on file.",
                             quick_replies=["Talk to a human", "Help"])
    items = [f"{t['id']}: {t['subject']} — {t['status'].upper()} (opened {fmt_date(t['created_at'][:10])})"
             for t in tix]
    open_count = sum(t["status"] == "open" for t in tix)
    subtitle = f"{open_count} open ticket(s) currently being handled by HR." if open_count else "All tickets resolved."
    return Response([ListBlock("Your HR support tickets", items), subtitle],
                    ["Talk to a human", "Help"])


@handles("team_directory", auth=True)
def team_directory(turn, bot):
    data = bot.client.team(bot.employee_id)
    dept = data["department"]
    mgr = data["manager"]
    teammates = data["teammates"]
    reports = data.get("reports", [])
    fields = []
    if mgr:
        fields.append(("Manager", f"{mgr['name']} ({mgr['title']}) — {mgr['email']}"))
    if teammates:
        fields.append(("Teammates", ", ".join(f"{p['name']} ({p['title']})" for p in teammates)))
    if reports:
        fields.append(("Direct reports", ", ".join(f"{r['name']} ({r['title']})" for r in reports)))
    card = Card(f"{dept} Team Directory", fields)
    return Response([card], ["Who is my manager?", "Show my profile", "HR policies"])


@handles("employment_letter", auth=True)
def employment_letter(turn, bot):
    letter = bot.client.verification_letter(bot.employee_id)
    card = Card("Employment Verification Certificate", [
        ("Reference", letter["reference"]),
        ("Employee", f"{letter['name']} ({letter['employee_id']})"),
        ("Title & Dept", f"{letter['title']}, {letter['department']}"),
        ("Start date", f"{fmt_date(letter['start_date'])} (Tenure: {letter['tenure']})"),
        ("Employment status", letter["status"]),
        ("Gross salary", money(letter["salary"]) + " / year"),
        ("Issued by", f"{letter['signatory']}, {letter['employer']}"),
    ], footer="Official digital verification certificate valid for banking, visa, and rental authorities.")
    return Response([card, "Your official employment verification document has been generated."],
                    ["Show my payslip", "Talk to a human"])
