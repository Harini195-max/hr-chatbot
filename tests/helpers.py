import tempfile
import unittest
from datetime import date
from pathlib import Path

from hr_chatbot import create_bot

TODAY = date(2026, 10, 2)        # a Friday; all expectations below are relative to it


class BotTestCase(unittest.TestCase):
    """Fresh database, API server and bot for every test."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.bot, self.server = create_bot(Path(self._tmp.name) / "hr.db", today=TODAY, seed=1)

    def tearDown(self):
        self.server.stop()
        self._tmp.cleanup()

    def say(self, text: str) -> str:
        return self.bot.handle(text).plain_text()

    def sign_in(self, emp_id="E1001"):
        self.say(f"my employee id is {emp_id}")
        self.assertEqual(self.bot.employee_id, emp_id)
