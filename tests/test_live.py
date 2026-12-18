import asyncio

import pytest

from bird.config import Settings
from bird.live import LiveView


def test_live_requires_login_and_enforces_session_interval(tmp_path):
    async def scenario():
        settings = Settings(tmp_path)
        live = LiveView(settings)
        with pytest.raises(ValueError, match='login'):
            live.start()
        settings.resolve(settings.config.blink_auth_path).write_text('{}')
        cancelled = asyncio.Event()
        async def fake_session(camera):
            assert camera == ""
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        live.run = fake_session
        live.start()
        await asyncio.sleep(0)
        original = live.task
        live.start()
        assert live.task is original  # Multiple viewers share one session.
        await live.stop()
        assert cancelled.is_set()
        assert live.status()['state'] == 'idle'
        with pytest.raises(ValueError, match='minute'):
            live.start()
    asyncio.run(scenario())
