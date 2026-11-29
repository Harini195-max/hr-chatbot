import unittest
from datetime import date

from hr_chatbot.nlp import analyze, extract_entities, pos_tag, sentiment, tokenize

TODAY = date(2026, 10, 2)  # Friday


def ents(text, people=()):
    return {(e.label, e.value) for e in extract_entities(text, TODAY, people)}


class TokenizationTests(unittest.TestCase):
    def test_clitics_are_split(self):
        self.assertEqual(tokenize("I can't, I'm busy"), ["I", "ca", "n't", ",", "I", "'m", "busy"])

    def test_special_tokens_stay_whole(self):
        toks = tokenize("Email priya.sharma@acme.com about E1001's 401k on 2026-10-12, $1,200.50, ₹50,000, Rs. 1500")
        for tok in ("priya.sharma@acme.com", "E1001", "401k", "2026-10-12", "$1,200.50", "₹50,000", "Rs. 1500"):
            self.assertIn(tok, toks)


class PosTaggingTests(unittest.TestCase):
    def tags(self, text):
        return dict(pos_tag(tokenize(text)))

    def test_noun_verb_ambiguity(self):
        self.assertEqual(self.tags("I want to leave early")["leave"], "VB")
        self.assertEqual(self.tags("show my leave balance")["leave"], "NN")
        self.assertEqual(self.tags("I need to take leave")["leave"], "NN")

    def test_closed_classes_and_proper_nouns(self):
        tags = self.tags("Can Maria approve my request on Friday?")
        self.assertEqual((tags["Can"], tags["Maria"], tags["my"], tags["Friday"]), ("MD", "NNP", "PRP$", "NNP"))

    def test_suffix_heuristics_for_unknown_words(self):
        tags = self.tags("the reimbursement was quickly processed")
        self.assertEqual((tags["reimbursement"], tags["quickly"], tags["processed"]), ("NN", "RB", "VBD"))


class NERTests(unittest.TestCase):
    def test_dates(self):
        self.assertIn(("DATE", date(2026, 10, 3)), ents("tomorrow"))
        self.assertIn(("DATE", date(2026, 10, 5)), ents("next monday"))
        self.assertIn(("DATE", date(2026, 10, 12)), ents("from 12th October"))
        self.assertIn(("DATE", date(2026, 11, 3)), ents("Nov 3"))
        self.assertIn(("DATE", date(2027, 1, 15)), ents("15/01"))          # past day/month rolls to next year

    def test_duration_and_month(self):
        self.assertIn(("DURATION", 3), ents("three days"))
        self.assertIn(("DURATION", 10), ents("2 weeks"))
        self.assertIn(("MONTH", "2026-08"), ents("payslip for August"))
        self.assertIn(("MONTH", "2026-09"), ents("last month"))
        self.assertIn(("MONTH", "2025-12"), ents("December"))              # most recent December

    def test_money_entities(self):
        self.assertIn(("MONEY", 1200.50), ents("$1,200.50"))
        self.assertIn(("MONEY", 50000.0), ents("₹50,000"))
        self.assertIn(("MONEY", 1500.0), ents("Rs. 1500"))

    def test_modal_may_is_not_a_month(self):
        self.assertFalse(any(label == "MONTH" for label, _ in ents("May I see my payslip?")))
        self.assertIn(("MONTH", "2026-05"), ents("payslip for May"))

    def test_gazetteer_entities_are_normalised(self):
        found = ents("Book vacation, enroll me in the 401(k) premium plan, what's the WFH policy?")
        self.assertTrue({("LEAVE_TYPE", "annual"), ("BENEFIT", "retirement"), ("PLAN_TIER", "premium"),
                         ("POLICY", "remote_work")} <= found)

    def test_ids_emails_people(self):
        found = ents("I'm Maria, ID e1003, maria.lopez@acme.com", people=["Maria Lopez"])
        self.assertTrue({("EMPLOYEE_ID", "E1003"), ("EMAIL", "maria.lopez@acme.com"),
                         ("PERSON", "Maria Lopez")} <= found)

    def test_overlaps_prefer_longest_span(self):
        found = extract_entities("12 October", TODAY)
        self.assertEqual([e.label for e in found], ["DATE"])                # not also MONTH


class SentimentTests(unittest.TestCase):
    def label(self, text):
        return sentiment(tokenize(text)).label

    def test_polarity(self):
        self.assertEqual(self.label("Thanks, that was really helpful!"), "positive")
        self.assertEqual(self.label("This is terrible and I'm frustrated"), "negative")
        self.assertEqual(self.label("Show my payslip"), "neutral")

    def test_negation_and_intensity(self):
        self.assertEqual(self.label("not bad at all, thanks"), "positive")
        self.assertEqual(self.label("I am not happy"), "negative")
        mild = sentiment(tokenize("this is bad")).score
        strong = sentiment(tokenize("this is EXTREMELY bad!!!")).score
        self.assertLess(strong, mild)

    def test_domain_words_are_not_negative(self):
        self.assertEqual(analyze("I need sick leave tomorrow", TODAY).sentiment.label, "neutral")


if __name__ == "__main__":
    unittest.main()
