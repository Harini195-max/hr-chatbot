"""The dialogue manager.

For every message:
  1. NLP analysis (tokens, POS, entities, sentiment) and intent classification.
  2. Context lifespans tick down (Dialogflow-style output contexts).
  3. Routing:
     - "cancel" aborts the active flow.
     - The active flow (top of the flow stack) gets the first chance to consume the turn.
     - Otherwise the turn is a new request or a digression: low-confidence follow-ups
       are resolved from context ("what about August?"), personal requests wait for
       sign-in, and then the fulfilment handler runs.
     - A paused flow is resumed afterwards ("Back to your leave request: ...").
  4. Error handling: escalating fallback (rephrase -> menu -> human handoff) and graceful
     messages when the HR API fails.
  5. Sentiment: empathetic prefix for negative messages; offer a human for very negative ones.
"""
from __future__ import annotations

import json
import random
from datetime import date
from pathlib import Path

from .api import HRAPIError, HRClient
from .flows import Flow, IdentifyFlow
from .fulfillment import HANDLERS, MENU
from .nlp import analyze, extract_entities, normalize
from .nlu import FALLBACK, IntentClassifier, Turn
from .responses import ListBlock, Response

DATA_DIR = Path(__file__).parent / "data"
FOLLOWUP_CONFIDENCE = 0.6
_PAYROLL_WORDS = {"tax", "taxes", "net", "gross", "deduction", "deductions", "deducted", "bonus", "pension", "401k"}
_SUGGESTIONS = {"apply_leave": "Apply for leave", "leave_balance": "Leave balance", "leave_status": "My leave requests",
                "cancel_leave": "Cancel a leave request", "payslip": "Show my payslip", "pay_date": "When is payday?",
                "benefits_info": "Benefits", "benefits_enrolled": "What am I enrolled in?", "benefits_enroll": "Enroll in a benefit",
                "onboarding": "Start onboarding", "holidays": "Public holidays", "policy": "HR policies",
                "employee_profile": "Show my profile", "team_directory": "My team",
                "employment_letter": "Employment letter", "ticket_status": "My HR tickets",
                "human_agent": "Talk to a human"}


class DialogueContext:
    """Conversation state: who the user is, active flows, contexts and history."""

    def __init__(self):
        self.employee: dict | None = None
        self.flows: list[Flow] = []                 # stack; the last one is active
        self.contexts: dict[str, dict] = {}         # name -> {"lifespan": n, "params": {...}}
        self.fallback_count = 0
        self.history: list[tuple[str, str]] = []

    def set_context(self, name: str, lifespan: int = 3, **params) -> None:
        self.contexts[name] = {"lifespan": lifespan, "params": params}

    def get_context(self, name: str) -> dict | None:
        ctx = self.contexts.get(name)
        return ctx["params"] if ctx else None

    def pop_context(self, name: str) -> dict | None:
        ctx = self.contexts.pop(name, None)
        return ctx["params"] if ctx else None

    def tick(self) -> None:
        for name in list(self.contexts):
            self.contexts[name]["lifespan"] -= 1
            if self.contexts[name]["lifespan"] < 0:
                del self.contexts[name]

    @property
    def flow(self) -> Flow | None:
        return self.flows[-1] if self.flows else None


class HRBot:
    def __init__(self, client: HRClient, today: date | None = None, seed: int | None = None):
        self.client = client
        self.today = today or date.today()
        self.rng = random.Random(seed)
        self.ctx = DialogueContext()
        self.last_turn: Turn | None = None
        self._holidays: set[date] | None = None
        intents = json.loads((DATA_DIR / "intents.json").read_text(encoding="utf-8"))
        self.responses = {name: spec.get("responses", []) for name, spec in intents.items()}
        try:
            self.people = [e["name"] for e in client.list_employees()]   # gazetteer for PERSON NER
        except HRAPIError:
            self.people = []
        self.nlu = IntentClassifier({name: spec["phrases"] for name, spec in intents.items()},
                                    ner=lambda text: extract_entities(text, self.today, self.people))

    # ------------------------------------------------------------------ helpers used by flows/handlers
    @property
    def employee_id(self) -> str | None:
        return self.ctx.employee["id"] if self.ctx.employee else None

    def pick(self, intent: str) -> str:
        return self.rng.choice(self.responses.get(intent) or ["OK."])

    def holidays(self) -> set[date]:
        if self._holidays is None:
            self._holidays = {date.fromisoformat(h["date"]) for h in self.client.holidays()}
        return self._holidays

    def start_flow(self, flow: Flow, turn: Turn | None) -> Response:
        self.ctx.flows.append(flow)
        return flow.start(turn, self)

    def reset(self) -> None:
        self.ctx = DialogueContext()

    def understand(self, text: str) -> Turn:
        analysis = analyze(text, self.today, self.people)
        ranking = self.nlu.rank(analysis.text, analysis.entities)
        best, score = ranking[0]
        intent = best if score >= self.nlu.threshold else FALLBACK
        return Turn(analysis.text, analysis, intent, score, ranking[:3])

    # ------------------------------------------------------------------ main entry point
    def handle(self, text: str) -> Response:
        text = normalize(text)
        if not text:
            return Response.text("I didn't get any text. Type 'help' to see what I can do.")
        turn = self.last_turn = self.understand(text)
        self.ctx.tick()
        try:
            resp = self._route(turn)
        except HRAPIError as exc:
            resp = self._api_error(exc)
        resp = self._apply_sentiment(turn, resp)
        self.ctx.history += [("user", text), ("bot", resp.plain_text())]
        return resp

    def _route(self, turn: Turn) -> Response:
        flows_before = list(self.ctx.flows)
        active = self.ctx.flow

        if turn.intent == "cancel" and active:
            self.ctx.flows.pop()
            resp = Response.text(f"Okay, I've cancelled the {active.title}.", quick_replies=MENU)
            return self._resume_paused(resp, flows_before, active, handled_by_flow=True)

        resp = active.handle(turn, self) if active else None
        handled_by_flow = resp is not None
        if handled_by_flow:
            self.ctx.fallback_count = 0
        else:
            resp = self.dispatch(turn)
        return self._resume_paused(resp, flows_before, active, handled_by_flow)

    def _resume_paused(self, resp, flows_before, active, handled_by_flow) -> Response:
        self.ctx.flows = [f for f in self.ctx.flows if not f.done]
        top = self.ctx.flow
        # Resume a flow that existed before this turn if we just digressed from it or
        # finished/cancelled the flow on top of it.
        if top is not None and top in flows_before and (top is not active or not handled_by_flow):
            resp.add(f"Now, back to your {top.title}:")
            resp.extend(top.reprompt(self))
        return resp

    def dispatch(self, turn: Turn) -> Response:
        """Run the fulfilment handler for a turn that no flow consumed."""
        if turn.intent == FALLBACK or turn.confidence < FOLLOWUP_CONFIDENCE:
            followup = self._resolve_followup(turn)
            if followup:
                turn.intent, turn.followup = followup, True
        if turn.intent == FALLBACK:
            return self._fallback(turn)
        self.ctx.fallback_count = 0
        handler, needs_auth = HANDLERS[turn.intent]
        if needs_auth and not self.ctx.employee:
            waiting = next((f for f in self.ctx.flows if isinstance(f, IdentifyFlow)), None)
            if waiting:
                waiting.pending = turn
                return waiting.reprompt(self)
            return self.start_flow(IdentifyFlow(pending=turn), None)
        return handler(turn, self)

    def _resolve_followup(self, turn: Turn) -> str | None:
        """Use active contexts to interpret elliptical follow-ups ("and in July?")."""
        labels = {e.label for e in turn.entities}
        if self.ctx.get_context("payroll") is not None and ("MONTH" in labels or turn.words & _PAYROLL_WORDS):
            return "payslip"
        if self.ctx.get_context("benefits") is not None:
            if turn.words & {"enroll", "enrol", "join", "sign", "add"}:
                return "benefits_enroll"
            if "BENEFIT" in labels or turn.words & {"cost", "costs", "price", "cover", "covered", "much"}:
                return "benefits_info"
        if self.ctx.get_context("leave") is not None and "LEAVE_TYPE" in labels:
            return "leave_balance"
        return None

    # ------------------------------------------------------------------ error handling
    def _fallback(self, turn: Turn) -> Response:
        self.ctx.fallback_count += 1
        count = self.ctx.fallback_count
        if count == 1:
            guesses = [_SUGGESTIONS[i] for i, s in turn.ranking if i in _SUGGESTIONS and s >= 0.2][:2]
            if guesses:
                return Response.text("Sorry, I'm not sure I understood. Did you mean one of these?", quick_replies=guesses)
            return Response.text("Sorry, I didn't quite get that. Could you rephrase it?", quick_replies=["Help"])
        if count == 2:
            return Response(["I'm still not following, sorry.",
                             ListBlock("Here's what I can help with:", list(_SUGGESTIONS.values()))], MENU)
        self.ctx.set_context("offer_human", 2)
        return Response.text("I keep missing what you need. Would you like me to pass this to someone in HR?",
                             quick_replies=["Yes", "Show menu"])

    @staticmethod
    def _api_error(exc: HRAPIError) -> Response:
        if exc.status >= 500:
            return Response.text("Sorry, I can't reach the HR system right now. Please try again in a few "
                                 "minutes, or email hr@acme.com if it's urgent.")
        return Response.text(f"Sorry, the HR system couldn't do that: {exc.message}.")

    def _apply_sentiment(self, turn: Turn, resp: Response) -> Response:
        mood = turn.analysis.sentiment
        if mood.label != "negative" or turn.intent in ("deny", "cancel", "human_agent"):
            return resp
        resp.prepend("I'm really sorry you're dealing with this." if mood.score <= -0.6
                     else "Sorry to hear that.")
        if mood.score <= -0.6 and "Talk to a human" not in resp.quick_replies:
            resp.add("If it would help, I can connect you with someone from the HR team.")
            resp.quick_replies.append("Talk to a human")
        return resp
