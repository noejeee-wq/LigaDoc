"""Exercise the local OAuth boundary with simulated provider profiles."""
import asyncio
import os
from pathlib import Path
import sys
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiohttp.test_utils import TestClient, TestServer
import app
import db


async def run():
    await db.init(":memory:")
    try:
        async with TestClient(TestServer(app.build_app(with_background=False))) as client:
            assert (await client.post("/api/auth/social/yandex", json={"agree": True})).status == 503
            settings = {"YANDEX_OAUTH_CLIENT_ID": "test", "YANDEX_OAUTH_CLIENT_SECRET": "test",
                        "VK_ID_CLIENT_ID": "1", "VK_ID_MAIL_ENABLED": "1"}
            with patch.dict(os.environ, settings), patch("api.send_confirm", new_callable=AsyncMock):
                assert (await client.post("/api/auth/social/yandex", json={})).status == 400
                for provider in ("yandex", "mail", "vk"):
                    result = await client.post("/api/auth/social/" + provider, json={"agree": True})
                    assert result.status == 200
                    params = parse_qs(urlsplit((await result.json())["url"]).query)
                    assert params["code_challenge_method"] == ["S256"]
                    if provider == "mail":
                        assert params["provider"] == ["mail_ru"]
                    callback = f"/auth/social/{provider}/callback?"
                    details = {"code": "test", "state": params["state"][0], "device_id": "test"}
                    with patch("social_auth.profile", new_callable=AsyncMock,
                               return_value=(provider, provider + "@example.test", "Test User")) as profile:
                        bad = await client.get(callback + urlencode(dict(details, state="invalid")), allow_redirects=False)
                        assert "social=retry" in bad.headers["Location"]
                        profile.assert_not_called()
                        # A failed return clears the cookie. Begin a fresh authorization.
                        result = await client.post("/api/auth/social/" + provider, json={"agree": True})
                        details["state"] = parse_qs(urlsplit((await result.json())["url"]).query)["state"][0]
                        good = await client.get(callback + urlencode(details), allow_redirects=False)
                        assert good.headers["Location"] == "/me"
                        me = (await (await client.get("/api/meta")).json())["me"]
                        assert me["email"] == provider + "@example.test" and not me["confirmed"]
                        replay = await client.get(callback + urlencode(details), allow_redirects=False)
                        assert "social=retry" in replay.headers["Location"]
                        profile.assert_awaited_once()
                import social_auth
                assert await social_auth.account("yandex", "other-id", "yandex@example.test", "Other User") == (None, "password")
        print("OK OAuth starts, consent, PKCE, profile sessions, invalid state, replay and existing email")
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(run())
