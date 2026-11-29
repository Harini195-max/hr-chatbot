
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from hr_chatbot import DEFAULT_DB, create_bot
from hr_chatbot.nlp import analyze

DEMO = [
    "hello", "what's my leave balance?", "E1001",
    "I want to book annual leave", "next monday", "how many public holidays are coming up?",
    "2 weeks", "1 week", "actually make it sick leave", "yes",
    "cancel my leave request", "LR-0003", "yes",
    "show my payslip", "how much tax did I pay?", "what about August?",
    "tell me about dental", "how much does it cost?", "am I enrolled in dental?", "yes", "yes",
    "what's the 401k match?",
    "who is on my team?",
    "i need an employment verification letter",
    "what is the sick leave policy?",
    "who is my manager?",
    "blorp fizzle", "wibble wobble", "zzzz qqq",
    "this is really frustrating, my payslip is wrong!!",
    "show my tickets",
    "log out", "start onboarding", "james.carter@acme.com", "done", "what's the dress code?", "repeat", "pause",
    "tell me a joke", "thanks", "bye",
]


def print_analysis(bot, text: str) -> None:
    a = analyze(text, bot.today, bot.people)
    turn = bot.last_turn if bot.last_turn and bot.last_turn.text == a.text else bot.understand(text)
    print("  ┊ tokens   :", a.tokens)
    print("  ┊ POS      :", " ".join(f"{w}/{t}" for w, t in a.pos))
    print("  ┊ entities :", a.entities or "-")
    print("  ┊ sentiment:", a.sentiment)
    print("  ┊ intent   :", turn.intent + (" (from context)" if turn.followup else ""),
          "| top-3:", ", ".join(f"{i} {s:.2f}" for i, s in turn.ranking))
    print("  ┊ flows    :", [f.title for f in bot.ctx.flows] or "-",
          "| contexts:", {k: v["lifespan"] for k, v in bot.ctx.contexts.items()} or "-")


def main() -> None:
    parser = argparse.ArgumentParser(description="Emma, an HR chatbot")
    parser.add_argument("--debug", action="store_true", help="print NLP analysis for each message")
    parser.add_argument("--demo", action="store_true", help="run a scripted demo conversation")
    parser.add_argument("--as", dest="employee", help="sign in as this employee ID")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite file for the mock HR database")
    parser.add_argument("--reset", action="store_true", help="recreate the mock database")
    parser.add_argument("--api-url", help="use an already running HR API instead of starting one")
    args = parser.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.demo and args.db == str(DEFAULT_DB):
        args.db = str(DEFAULT_DB.with_name("demo.db"))      # keep the demo away from your chat data
    if args.reset or args.demo:
        Path(args.db).unlink(missing_ok=True)

    bot, server = create_bot(args.db, today=date.today(), seed=7, api_url=args.api_url)
    if server:
        print(f"(mock HR API running at {server.url})")
    debug = args.debug

    def show(response) -> None:
        print("\nEmma:\n" + "\n".join("  " + line for line in response.render().splitlines()) + "\n")

    def chat(text: str) -> None:
        response = bot.handle(text)
        if debug:
            print_analysis(bot, text)
        show(response)

    print("Emma: Hi! I'm Emma, your HR assistant. Type 'help' for ideas, 'quit' to exit.")
    if args.employee:
        show(bot.handle(f"my employee id is {args.employee}"))
    if args.demo:
        try:
            for text in DEMO:
                print(f"You: {text}")
                chat(text)
        finally:
            if server:
                try:
                    server.stop()
                except Exception:
                    pass
        return

    try:
        while True:
            try:
                text = input("You: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not text:
                continue
            low = text.lower().strip()
            if low in ("/quit", "/exit", "quit", "exit", "q", ":q", "/q"):
                print("\nEmma: Goodbye! Have a great day.\n")
                break
            if text == "/debug":
                debug = not debug
                print(f"(debug {'on' if debug else 'off'})")
            elif text.startswith("/nlp "):
                print_analysis(bot, text[5:])
            elif text == "/json":
                print(json.dumps(bot.handle(input("message: ")).to_dict(), indent=2, default=str))
            elif text == "/context":
                print({"employee": bot.employee_id, "flows": [f.title for f in bot.ctx.flows],
                       "contexts": bot.ctx.contexts, "fallbacks": bot.ctx.fallback_count})
            elif text == "/reset":
                bot.reset()
                print("(conversation reset)")
            else:
                chat(text)
    finally:
        if server:
            try:
                server.stop()
            except Exception:
                pass
    sys.exit(0)


if __name__ == "__main__":
    main()
