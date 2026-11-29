# Emma: an HR chatbot in Python

A small working HR assistant that covers the core chatbot concepts end to end: NLP basics,
conversational design, dialogue flows, and fulfilment against a mock HR database and REST API.
It uses only the **Python standard library** (3.10+). There is nothing to install, and every
NLP step is written out in readable code instead of being hidden inside a library.

**Website:** run `python web.py`, which opens http://127.0.0.1:5000. You get a chat page with cards,
quick-reply buttons, and an optional **NLP inspector** panel that shows the tokens, POS tags, entities,
sentiment, intent scores and dialogue state for each message.

**Terminal:**

```bash
python main.py --demo          # scripted conversation that exercises every feature
python main.py                 # chat (try: "hi", "what's my leave balance?", "E1001")
python main.py --debug         # also show tokens, POS tags, entities, sentiment, intent scores
python main.py --as E1002      # start signed in (E1002 is a new joiner, good for onboarding)
python -m unittest discover -s tests -t .     # 61 tests (100% held-out intent accuracy)
```

In-chat commands: `quit`, `exit`, `/quit`, `/debug`, `/nlp <text>`, `/json` (shows the rich-response JSON), `/context`, `/reset`.

Demo employees:
- **E1001** Priya Sharma (Senior Software Engineer, Engineering)
- **E1002** James Carter (Marketing Associate, New Joiner)
- **E1003** Maria Lopez (Engineering Manager)
- **E1004** Tom Nguyen (Head of Marketing)
- **E1005** Aisha Khan (HR Business Partner, People & HR)
- **E1006** Rahul Verma (Staff Frontend Engineer)
- **E1007** Ananya Iyer (Senior Product Manager)
- **E1008** Vikram Patel (Financial Analyst, Finance)
- **E1009** Sneha Reddy (Customer Success Lead)
- **E1010** Arjun Nair (DevOps & Cloud Engineer)
- **E1011** Pooja Deshmukh (Content Specialist, Marketing)
- **E1012** Rohan Mehta (Lead UI/UX Designer)
- **E1013** Kavita Krishnan (Talent Acquisition Lead)
- **E1014** Daniel Kim (Backend Engineer)
- **E1015** Neha Gupta (Senior Accountant, Finance)

You can also sign in with an email, e.g. `priya.sharma@acme.com` or `ananya.iyer@acme.com`. All payroll figures, stipends, and benefit deductions are in Indian Rupees (₹).

## Architecture

```
 user text
    │
    ▼
 nlp.py ──────── tokenize → POS tag → NER → sentiment
    │
    ▼
 nlu.py ──────── intent classification (TF-IDF + cosine over training phrases) → Turn
    │
    ▼
 bot.py ──────── dialogue manager: contexts, flow stack, digressions, auth, fallback, empathy
    │                 │
    │             flows.py ── slot-filling forms (non-linear) and onboarding (linear)
    ▼
 fulfillment.py ─ one handler per intent ──HTTP──▶ api.py (mock REST API) ─▶ database.py (SQLite)
    │
    ▼
 responses.py ─── rich responses: text, cards, lists, quick replies (terminal or JSON)
```

## Where each concept lives

### 1. NLP basics: [hr_chatbot/nlp.py](hr_chatbot/nlp.py)

| Concept | Implementation |
|---|---|
| **Tokenization** | A regex tokenizer that keeps emails, ISO dates, money, `401k` and `E1001` whole, and splits clitics Penn-style (`can't` → `ca` `n't`). |
| **POS tagging** | A lexicon of closed-class and domain words, plus contextual rules for noun/verb ambiguity (`I need to **leave**`/VB vs `my **leave**`/NN) and suffix heuristics for unknown words (`-tion`→NN, `-ly`→RB, `-ed`→VBD). |
| **NER** | Regex patterns for DATE (`next friday`, `12th Oct`, `15/01`), DURATION (`2 weeks` = 10 working days), MONTH, MONEY, EMAIL, EMPLOYEE_ID. Gazetteers for LEAVE_TYPE, BENEFIT, PLAN_TIER, POLICY, DEPARTMENT and PERSON (names loaded from the HR API). Values are normalised (`vacation` → `annual`, `next friday` → `2026-10-09`), and overlapping matches are resolved longest-first. `May I…` is not tagged as a month. |
| **Sentiment** | A lexicon scorer with negation scope (`not bad` → positive), intensifiers (`really`, `EXTREMELY`, `!!!`), and VADER-style normalisation to [-1, 1]. HR domain words such as "sick" are deliberately neutral. |

### 2. Conversational design

| Concept | Where |
|---|---|
| **Intents and training phrases** | [data/intents.json](hr_chatbot/data/intents.json): 29 intents covering leave booking, leave cancellation, payroll, benefits, onboarding, team directory, employment certificates, policies, and ticketing. |
| **Entities in training phrases** | Before vectorising, entities are replaced by placeholders, so "leave from 12 October" and "leave from tomorrow" both become `leave from ENTDATE`. This works like annotated training phrases in Dialogflow ([nlu.py](hr_chatbot/nlu.py)). |
| **Entity synonyms & typo resilience** | `_SYNONYMS` in nlu.py (`boss`→`manager`, `someone`→`human`, `rules`→`policy`) and vocabulary typo tolerance via standard-library `difflib` matching. |
| **Rich responses** | [responses.py](hr_chatbot/responses.py): `Card`, `ListBlock`, and quick-reply chips. They render as boxes in the terminal and as JSON for a web front-end. |
| **Small talk** | greet, goodbye, thanks, how_are_you, bot_identity and joke, with randomised responses. |
| **Fallback and error handling** | Escalating fallback in `HRBot._fallback`: the first miss suggests "Did you mean…?" chips, the second shows the menu, and the third offers a human. "Yes" then creates an HR ticket containing the transcript. API failures (503s, validation errors, 404s) become friendly messages. Very negative sentiment adds empathy and a "Talk to a human" chip. |

### 3. Dialogue flows: [hr_chatbot/flows.py](hr_chatbot/flows.py), [hr_chatbot/bot.py](hr_chatbot/bot.py)

| Concept | Example |
|---|---|
| **Slot filling** | `LeaveFlow` needs leave_type, start_date and end_date, and asks only for what's missing. "sick leave from Monday for 3 days" fills everything at once. |
| **Leave cancellation flow** | `CancelLeaveFlow` lists active leave requests, prompts for confirmation, frees up booked days, and restores available balance. |
| **Non-linear flow** | Slots arrive in any order and can be corrected ("actually make it sick leave"). Saying "no" at confirmation lets you change things. A **digression** ("when is payday?") is answered, and then the form resumes ("Now, back to your leave request…"). Flows sit on a stack, so one can pause another. |
| **Linear flow** | `OnboardingFlow` walks fixed steps in order (done / repeat / pause) and saves progress through the API. |
| **Validation inside a flow** | Rejects past dates and reversed ranges, skips weekends and public holidays, trims non-working days off the ends, and checks the leave balance before confirming. |
| **Multi-turn context** | Dialogflow-style contexts with lifespans (`DialogueContext`). After "show my payslip", the follow-ups "how much tax did I pay?" and "what about August?" resolve to the payslip intent with the remembered month. After "tell me about dental", "how much does it cost?" knows you mean dental. "Am I enrolled in dental?" → "No… want to enroll?" → "yes" starts the enrollment form. |
| **Auth before personal intents** | Personal intents wait for an employee ID or email (`IdentifyFlow`), and the original request runs automatically afterwards. |

### 4. Integration: [hr_chatbot/api.py](hr_chatbot/api.py), [hr_chatbot/database.py](hr_chatbot/database.py)

- **Mock HR database**: SQLite with employees, leave balances and requests, payslips, benefit
  plans and enrollments, holidays, policies, onboarding tasks and tickets. It is seeded relative to today's date.
- **Mock HR REST API**: an `http.server` app with about 20 JSON endpoints. It starts on a background
  thread when you run the bot. You can also run it on its own with `python -m hr_chatbot.api --port 8000`,
  then use `python main.py --api-url http://127.0.0.1:8000`.
- **Fulfilment**: [fulfillment.py](hr_chatbot/fulfillment.py) has one handler per intent, the equivalent of a webhook. It calls
  the API over real HTTP through `HRClient`. Business rules are enforced server-side and come back as
  HTTP errors that the bot explains: insufficient balance → 422, overlapping leave → 409,
  past dates → 400, already enrolled → 409.

## Example

```
You: I want to book annual leave
Emma: What's the first day of your leave?            [Tomorrow] [Next Monday]
You: next monday
Emma: And the last day? You can give a date or a duration like '3 days'.
You: when is payday?                                 ← digression
Emma: The next payday is Fri 30 Oct 2026, in 28 days. We pay monthly, on the last working day.
     Now, back to your leave request:
     And the last day? You can give a date or a duration like '3 days'.
You: 2 weeks
Emma: That's 10 working days, but you only have 5 annual days available. Pick an earlier last day…
You: 1 week
Emma: ┌─ Confirm leave request ───────────┐
     │ Type           Annual leave       │
     │ From           Mon 05 Oct 2026    │ …
You: actually make it sick leave                     ← correction
Emma: (updated confirmation card) Shall I submit this?
You: yes
Emma: ┌─ Leave request submitted ─┐ Reference LR-0003 · Pending · Approver Maria Lopez
```

## Tests

`tests/` contains 61 tests: tokenizer, POS, NER and sentiment unit tests; intent accuracy on
**held-out** phrasings that aren't in the training data (currently 100%, with out-of-scope text going to
fallback); end-to-end dialogue tests for slot filling, corrections, digressions, context
follow-ups and expiry, fallback escalation, linear onboarding, leave cancellation, and API outage; and API business-rule tests.

## Extending it

- **New intent**: add phrases to `intents.json` and a `@handles("my_intent")` function in `fulfillment.py`.
- **New form**: subclass `FormFlow`, declare `slots`, then implement `extract`, `confirmation` and `submit`.
- **Swap in real NLP**: `analyze()` and `IntentClassifier` are the only seams. spaCy or an LLM
  can replace them without touching the dialogue manager.
