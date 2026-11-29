import unittest

from hr_chatbot.api import HRAPIError
from tests.helpers import BotTestCase


class MockHRAPITests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.api = self.bot.client

    def test_lookup_by_id_email_and_name(self):
        for query in ("e1001", "PRIYA.SHARMA@acme.com", "priya sharma"):
            self.assertEqual(self.api.find_employee(query)["id"], "E1001")
        with self.assertRaises(HRAPIError) as err:
            self.api.find_employee("E9999")
        self.assertEqual(err.exception.status, 404)

    def test_leave_request_updates_balance(self):
        before = self.api.leave_balance("E1001")["annual"]["available"]
        req = self.api.create_leave_request("E1001", "annual", "2026-10-12", "2026-10-13")
        self.assertEqual((req["status"], req["days"], req["approver"]), ("pending", 2, "Maria Lopez"))
        self.assertEqual(self.api.leave_balance("E1001")["annual"]["available"], before - 2)

    def test_leave_business_rules(self):
        cases = [("annual", "2026-10-12", "2026-10-30", 422),     # more than the balance
                 ("annual", "2026-09-01", "2026-09-02", 400),     # in the past
                 ("annual", "2026-10-10", "2026-10-11", 400),     # weekend only
                 ("annual", "2026-11-02", "2026-11-03", 409),     # overlaps a pending request
                 ("holiday", "2026-10-12", "2026-10-12", 400)]    # unknown type
        for kind, start, end, status in cases:
            with self.assertRaises(HRAPIError) as err:
                self.api.create_leave_request("E1001", kind, start, end)
            self.assertEqual(err.exception.status, status, (kind, start, end))

    def test_payroll(self):
        slip = self.api.payslip("E1001")
        self.assertEqual(slip["month"], "2026-09")
        self.assertAlmostEqual(slip["net"], slip["gross"] - slip["income_tax"] - slip["social_security"]
                               - slip["retirement"] - slip["benefits"], places=2)
        self.assertEqual(self.api.next_payday()["date"], "2026-10-30")

    def test_benefits_enrollment(self):
        res = self.api.enroll("E1001", "dental", "standard")
        self.assertEqual(res["effective"], "2026-11-01")
        with self.assertRaises(HRAPIError) as err:
            self.api.enroll("E1001", "dental", "standard")
        self.assertEqual(err.exception.status, 409)

    def test_onboarding_and_tickets(self):
        self.api.complete_onboarding_step("E1002", 2)
        self.assertEqual([t["done"] for t in self.api.onboarding("E1002")][:3], [True, True, False])
        self.assertTrue(self.api.create_ticket("E1002", "help", "transcript")["id"].startswith("HR-"))
        tickets = self.api.tickets("E1002")
        self.assertTrue(len(tickets) >= 1)
        self.assertEqual(tickets[0]["status"], "open")

    def test_cancel_leave_request(self):
        before = self.api.leave_balance("E1001")["annual"]["available"]
        req = self.api.create_leave_request("E1001", "annual", "2026-10-12", "2026-10-13")
        self.assertEqual(self.api.leave_balance("E1001")["annual"]["available"], before - 2)
        res = self.api.cancel_leave_request("E1001", req["id"])
        self.assertEqual(res["status"], "cancelled")
        self.assertEqual(self.api.leave_balance("E1001")["annual"]["available"], before)
        with self.assertRaises(HRAPIError) as err:
            self.api.cancel_leave_request("E1001", req["id"])
        self.assertEqual(err.exception.status, 400)

    def test_team_and_letter(self):
        team = self.api.team("E1001")
        self.assertEqual(team["department"], "Engineering")
        self.assertIsNotNone(team["manager"])
        letter = self.api.verification_letter("E1001")
        self.assertTrue(letter["reference"].startswith("EV-E1001-"))
        self.assertEqual(letter["employee_id"], "E1001")

    def test_search_policies(self):
        results = self.api.search_policies("doctor note sick")
        self.assertTrue(any(r["key"] == "sick_leave" for r in results))
        wfh = self.api.search_policies("remote work home")
        self.assertTrue(any(r["key"] == "remote_work" for r in wfh))


if __name__ == "__main__":
    unittest.main()
