import unittest
from datetime import date

from hr_chatbot.flows import LeaveFlow, OnboardingFlow
from tests.helpers import BotTestCase


class SmallTalkAndFallbackTests(BotTestCase):
    def test_small_talk(self):
        self.assertIn("Emma", self.say("hello"))
        self.assertIn("bot", self.say("are you a robot?"))
        self.assertTrue(self.say("thank you!"))

    def test_fallback_escalates_to_human_handoff(self):
        self.assertIn("rephrase", self.say("blorp fizzle"))
        self.assertIn("what I can help with", self.say("wibble wobble"))
        self.assertIn("someone in HR", self.say("zzzz qqq"))
        reply = self.say("yes")                       # accepting the offer creates a ticket
        self.assertIn("HR ticket created", reply)
        self.assertIn("HR-", reply)

    def test_successful_turn_resets_fallback_counter(self):
        self.say("blorp")
        self.say("hello")
        self.assertIn("rephrase", self.say("blorp again"))

    def test_negative_sentiment_gets_empathy_and_human_offer(self):
        self.sign_in()
        reply = self.bot.handle("this is terrible, my payslip is wrong again and I'm really angry!!")
        self.assertTrue(reply.parts[0].startswith("I'm really sorry"))
        self.assertIn("Talk to a human", reply.quick_replies)


class AuthTests(BotTestCase):
    def test_personal_request_waits_for_sign_in_then_resumes(self):
        self.assertIn("employee ID", self.say("what's my leave balance?"))
        reply = self.say("E1001")
        self.assertIn("Priya", reply)
        self.assertIn("Your leave balance", reply)       # the original request was fulfilled

    def test_unknown_employee_is_reprompted(self):
        self.say("show my payslip")
        self.assertIn("couldn't find", self.say("E9999"))
        self.assertIn("Payslip", self.say("priya.sharma@acme.com"))

    def test_public_info_needs_no_sign_in(self):
        self.assertIn("Company Wellbeing Day", self.say("public holidays"))
        self.assertIsNone(self.bot.employee_id)


class LeaveFlowTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_slot_filling_one_slot_per_turn(self):
        self.assertIn("type of leave", self.say("I want to apply for leave"))
        self.assertIn("first day", self.say("sick"))
        self.assertIn("last day", self.say("next monday"))
        reply = self.say("2 days")
        self.assertIn("Confirm leave request", reply)
        self.assertIn("Tue 06 Oct 2026", reply)
        reply = self.say("yes")
        self.assertIn("Approved", reply)                  # sick leave <= 2 days is auto-approved
        self.assertIn("Get well soon", reply)

    def test_all_slots_in_one_utterance(self):
        reply = self.say("book annual leave from 12 October to 14 October")
        self.assertIn("Confirm leave request", reply)
        self.assertIn("Working days: 3", reply)

    def test_holidays_are_excluded_from_working_days(self):
        reply = self.say("book annual leave from 14 October to 19 October")
        self.assertIn("Working days: 3", reply)           # Wed, Thu, Mon: Fri 16 Oct is Company Wellbeing Day
        self.assertIn("Excludes public holiday", reply)

    def test_non_working_days_are_trimmed_from_the_ends(self):
        reply = self.say("sick leave from tomorrow for 2 days")   # tomorrow is a Saturday
        self.assertIn("From: Mon 05 Oct 2026", reply)
        self.assertIn("To: Tue 06 Oct 2026", reply)

    def test_correction_at_confirmation(self):
        self.say("book annual leave from 12 October to 13 October")
        reply = self.say("actually make it sick leave")
        self.assertIn("Type: Sick leave", reply)
        self.assertIn("Confirm", reply)

    def test_deny_then_change(self):
        self.say("book annual leave from 12 October to 13 October")
        self.assertIn("what to change", self.say("no"))
        self.assertIn("To: Wed 14 Oct 2026", self.say("end on 14 October"))

    def test_digression_pauses_and_resumes(self):
        self.say("I need some annual leave")
        reply = self.say("when is payday?")
        self.assertIn("next payday", reply)
        self.assertIn("back to your leave request", reply)
        self.assertIsInstance(self.bot.ctx.flow, LeaveFlow)
        self.assertIn("last day", self.say("next monday"))       # the form picks up where it left off

    def test_insufficient_balance_is_reprompted(self):
        self.say("annual leave from 12 October")
        reply = self.say("2 weeks")
        self.assertIn("only have 5 annual days", reply)
        self.assertIn("last day", reply)

    def test_past_dates_and_reversed_ranges_are_rejected(self):
        self.assertIn("in the past", self.say("annual leave from 1 September 2026"))
        self.say("12 October")
        self.assertIn("before the first day", self.say("until 9 October"))

    def test_cancel(self):
        self.say("apply for leave")
        self.assertIn("cancelled the leave request", self.say("cancel"))
        self.assertIsNone(self.bot.ctx.flow)

    def test_overlap_reported_by_api(self):
        # Priya already has a pending request on the first Monday 4 weeks out (2 Nov 2026).
        self.say("book annual leave from 2 November to 3 November")
        self.assertIn("overlaps", self.say("yes"))

    def test_repeated_nonsense_ends_the_flow(self):
        self.say("apply for leave")
        for _ in range(3):
            reply = self.say("hmm")
        self.assertIn("stopped the leave request", reply)
        self.assertIsNone(self.bot.ctx.flow)


class ContextTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.sign_in()

    def test_payroll_follow_ups_use_context(self):
        self.assertIn("September 2026", self.say("show my payslip"))
        self.assertIn("income tax", self.say("how much tax did I pay?"))
        self.assertIn("Payslip: August 2026", self.say("what about August?"))
        self.assertTrue(self.bot.last_turn.followup)

    def test_context_expires(self):
        self.say("show my payslip")
        for text in ("hello", "thanks", "tell me a joke", "hello"):
            self.say(text)
        self.say("what about August?")
        self.assertFalse(self.bot.last_turn.followup)

    def test_benefit_follow_up_and_enrollment_offer(self):
        self.say("tell me about dental")
        self.assertIn("Dental", self.say("how much does it cost?"))
        self.assertIn("not enrolled", self.say("am I enrolled in dental?"))
        self.assertIn("Confirm enrollment", self.say("yes"))
        self.assertIn("enrolled in the standard Dental", self.say("yes"))
        self.assertIn("Dental", self.say("what am I enrolled in?"))

    def test_enrollment_asks_for_tier_when_there_is_a_choice(self):
        reply = self.say("I want to enroll in health insurance")
        self.assertIn("Premium", reply)
        self.assertIn("Confirm enrollment", self.say("premium"))
        self.assertIn("changed from basic", self.say("yes"))


class OnboardingTests(BotTestCase):
    def test_linear_onboarding(self):
        self.sign_in("E1002")
        self.assertIn("Step 2 of 6", self.say("start onboarding"))
        self.assertIn("Step 3 of 6", self.say("done"))
        self.assertIn("goes in order", self.say("blah"))           # can't skip ahead
        reply = self.say("what's the dress code?")                  # digression
        self.assertIn("Dress code", reply)
        self.assertIn("Step 3 of 6", reply)
        for _ in range(4):
            reply = self.say("done")
        self.assertIn("completed all 6", reply)
        self.assertNotIsInstance(self.bot.ctx.flow, OnboardingFlow)

    def test_pause_and_resume(self):
        self.sign_in("E1002")
        self.say("start onboarding")
        self.say("done")
        self.assertIn("saved your progress (2/6)", self.say("pause"))
        self.assertIn("Step 3 of 6", self.say("continue onboarding"))


class IntegrationErrorTests(BotTestCase):
    def test_api_outage_is_handled_gracefully(self):
        self.sign_in()
        self.server.stop()
        self.assertIn("can't reach the HR system", self.say("show my payslip"))

    def test_missing_payslip(self):
        self.sign_in("E1002")                                      # joined 3 days ago
        self.assertIn("don't have any payslips", self.say("show my payslip"))


class EnhancedFeatureDialogueTests(BotTestCase):
    def setUp(self):
        super().setUp()
        self.sign_in("E1001")

    def test_cancel_leave_flow(self):
        reply = self.say("cancel my leave request")
        self.assertIn("Which leave request would you like to cancel", reply)
        reply2 = self.say("LR-0002")
        self.assertIn("Confirm leave cancellation", reply2)
        self.assertIn("LR-0002", reply2)
        confirm_reply = self.say("yes")
        self.assertIn("Leave request cancelled", confirm_reply)
        self.assertIn("LR-0002", confirm_reply)

    def test_ticket_status_dialogue(self):
        self.bot.client.create_ticket("E1001", "Benefits query", "Transcript")
        reply = self.say("show my tickets")
        self.assertIn("Your HR support tickets", reply)
        self.assertIn("Benefits query", reply)

    def test_team_directory_dialogue(self):
        reply = self.say("who is on my team?")
        self.assertIn("Engineering Team Directory", reply)
        self.assertIn("Maria Lopez", reply)

    def test_employment_letter_dialogue(self):
        reply = self.say("i need an employment verification letter")
        self.assertIn("Employment Verification Certificate", reply)
        self.assertIn("Priya Sharma", reply)

    def test_policy_search_dialogue(self):
        reply = self.say("what are the rules for sick leave and doctor note?")
        self.assertIn("Sick leave & medical certs", reply)

    def test_typo_tolerance_dialogue(self):
        reply = self.say("show my paysilp")
        self.assertIn("Payslip", reply)


if __name__ == "__main__":
    unittest.main()
