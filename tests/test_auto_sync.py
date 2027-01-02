import asyncio
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from card_deck_tester import collection, db, main


@pytest.fixture
def sync(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init()
    monkeypatch.setenv("CARDHUB_URL", "https://example.invalid")
    monkeypatch.setenv("CARDHUB_TOKEN", "test")
    mock = AsyncMock(return_value={"added": 1})
    monkeypatch.setattr(collection, "sync_cardhub", mock)
    monkeypatch.setattr(main, "_sync_task", None)
    return mock


def test_opt_in(sync, monkeypatch):
    assert main.get_settings()["cardhub_auto_sync"] == "open"
    asyncio.run(main.auto_sync_if_due())
    main.put_settings(main.Settings(cardhub_auto_sync="off"))
    asyncio.run(main.auto_sync_if_due())
    with pytest.raises(ValidationError):
        main.Settings(cardhub_auto_sync="0")
    main.put_settings(main.Settings(cardhub_auto_sync="15"))
    assert main.put_settings(main.Settings(cardhub_url="https://example.invalid"))["cardhub_auto_sync"] == "15"
    monkeypatch.delenv("CARDHUB_TOKEN")
    asyncio.run(main.auto_sync_if_due())
    sync.assert_not_called()


def test_schedule(sync):
    async def exercise():
        main.put_settings(main.Settings(cardhub_auto_sync="5"))
        await main.auto_sync_if_due()
        await main.auto_sync_if_due()
        await main._sync_task
        await main.auto_sync_if_due()
        sync.assert_awaited_once()
        assert sync.await_args.kwargs == {"cards": True, "decks": False}
        db.set_setting("cardhub_last_attempt", "1")
        await main.start_sync("decks")
        await main._sync_task
        sync.side_effect = PermissionError("Rejected")
        await main.auto_sync_if_due()
        await main._sync_task
        assert main.sync_status()["last"]["error"] == "Rejected"
        await main.auto_sync_if_due()
        assert sync.await_count == 3
        main.put_settings(main.Settings(cardhub_auto_sync="off"))
        db.set_setting("cardhub_last_attempt", "1")
        await main.auto_sync_if_due()
        assert sync.await_count == 3

    asyncio.run(exercise())
