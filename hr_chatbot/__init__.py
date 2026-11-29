
from __future__ import annotations

from datetime import date
from pathlib import Path

from .api import HRClient, MockHRServer
from .bot import HRBot
from .database import HRDatabase

DEFAULT_DB = Path(__file__).parent / "data" / "hr.db"


def create_bot(db_path: str | Path = DEFAULT_DB, today: date | None = None, seed: int | None = None,
               api_url: str | None = None) -> tuple[HRBot, MockHRServer | None]:
    """Start the mock HR API on a background thread (unless `api_url` is given) and build a bot."""
    server = None
    if api_url is None:
        server = MockHRServer(HRDatabase(db_path, today=today)).start()
        api_url = server.url
    return HRBot(HRClient(api_url), today=today, seed=seed), server


__all__ = ["HRBot", "HRClient", "HRDatabase", "MockHRServer", "create_bot"]
