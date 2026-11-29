import json
import unittest
from pathlib import Path

from hr_chatbot.nlu import FALLBACK, IntentClassifier

# Phrasings that are NOT in the training data.
HELD_OUT = {
    "greet": ["hey emma", "hey ava", "good morning!", "hi there"],
    "goodbye": ["ok see ya", "that's everything, bye"],
    "thanks": ["thanks so much", "cheers mate"],
    "apply_leave": ["can I book vacation for next week", "I'd like to request 3 days of annual leave",
                    "I feel unwell, need sick leave today", "put in a leave request for Friday",
                    "I want time off from 19 October to 21 October"],
    "leave_balance": ["how many vacation days are left", "what's my remaining sick leave", "how much pto do i have"],
    "leave_status": ["was my time off approved?", "status of my leave"],
    "payslip": ["can I see my pay slip", "what was my net salary in July", "how much tax was deducted",
                "show me last month's payslip"],
    "pay_date": ["when's the next payday", "what date do we get paid"],
    "benefits_info": ["what benefits does the company offer", "tell me about the vision plan", "what's the 401k match"],
    "benefits_enrolled": ["which benefits am i on", "am i enrolled in health insurance"],
    "benefits_enroll": ["i'd like to enroll in vision", "sign me up for the gym"],
    "onboarding": ["I'm a new hire, what should I do", "show my onboarding tasks"],
    "employee_profile": ["who's my line manager", "what is my title"],
    "holidays": ["next public holiday?", "what holidays are coming up"],
    "policy": ["what is the work from home policy", "how do expenses work"],
    "human_agent": ["I'd like to talk to a real human", "let me speak to someone"],
    "help": ["what can you do for me", "help me please"],
    FALLBACK: ["what's the weather like", "order me a pizza", "asdf qwerty", "who won the football"],
}


class IntentClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec = json.loads((Path(__file__).parents[1] / "hr_chatbot" / "data" / "intents.json").read_text("utf-8"))
        cls.clf = IntentClassifier({name: s["phrases"] for name, s in spec.items()})

    def test_training_phrases_classify_to_their_intent(self):
        self.assertEqual(self.clf.predict("show my payslip")[0], "payslip")

    def test_entities_generalise_training_phrases(self):
        # "11 November" never appears in training; it becomes the ENTDATE placeholder.
        self.assertEqual(self.clf.predict("can i take leave from 11 November to 13 November")[0], "apply_leave")

    def test_held_out_accuracy(self):
        results = [(expected, text, self.clf.predict(text)[0])
                   for expected, texts in HELD_OUT.items() for text in texts]
        misses = [r for r in results if r[0] != r[2]]
        accuracy = 1 - len(misses) / len(results)
        print(f"\nheld-out intent accuracy: {accuracy:.0%} ({len(results) - len(misses)}/{len(results)})")
        for expected, text, got in misses:
            print(f"  miss: {text!r}: expected {expected}, got {got}")
        self.assertGreaterEqual(accuracy, 0.85)

    def test_out_of_scope_goes_to_fallback(self):
        for text in HELD_OUT[FALLBACK]:
            self.assertEqual(self.clf.predict(text)[0], FALLBACK, text)


if __name__ == "__main__":
    unittest.main()
