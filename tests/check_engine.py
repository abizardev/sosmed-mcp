"""Self-check for engine logic without a browser: dry_run, quota, challenge stop, pacing log."""
import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from socwarm.config import Config
from socwarm.engine import Engine, QuotaExceeded
from socwarm.platform.base import BrowserAdapter, ChallengeDetected, to_playwright_cookie
from socwarm.store import Store


async def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="socwarm-test-"))
    cfg = Config(tmp / "config.json")
    cfg.min_gap = 0.01
    cfg.jitter = 0.0
    cfg.dwell = [0, 0]
    cfg.cooldown_every = 0
    cfg.limits["instagram"]["like"] = 2
    store = Store(tmp / "db.sqlite")
    eng = Engine(cfg, store)

    called = []

    async def fake_ok():
        called.append(1)
        return True, "liked"

    # 1. dry_run: write action logged, fn not called
    cfg.dry_run = True
    r = await eng.run("instagram", "a", "like", "u1", fake_ok)
    assert r["dry_run"] is True and not called, r
    assert store.today_count("instagram", "a", "like") == 0

    # 2. live: fn called, counter increments
    cfg.dry_run = False
    r = await eng.run("instagram", "a", "like", "u1", fake_ok)
    assert r["ok"] and called == [1], (r, called)
    r = await eng.run("instagram", "a", "like", "u1", fake_ok)
    assert r["ok"]

    # 3. quota: third like blocked
    try:
        await eng.run("instagram", "a", "like", "u1", fake_ok)
        raise AssertionError("quota not enforced")
    except QuotaExceeded:
        pass
    assert store.today_count("instagram", "a", "like") == 2

    # 4. challenge raises, sets blocked, refuses further actions
    async def fake_challenge():
        raise ChallengeDetected("captcha")

    try:
        await eng.run("x", "a", "like", "u2", fake_challenge)
        raise AssertionError("challenge not raised")
    except ChallengeDetected:
        pass
    assert store.status("x", "a") == "blocked"
    try:
        await eng.run("x", "a", "like", "u2", fake_ok)
        raise AssertionError("blocked account still ran")
    except ChallengeDetected:
        pass

    # 5. failed action returns ok False and is logged
    async def fake_fail():
        return False, "button not found"

    r = await eng.run("facebook", "a", "like", "u3", fake_fail)
    assert r == {"ok": False, "detail": "button not found"}, r
    assert store.recent(1)[0]["ok"] is False

    # 6. failed live attempts do not consume quota
    assert store.today_count("facebook", "a", "like") == 0

    # 7. limit 0 disables the action
    cfg.limits["tiktok"]["follow"] = 0
    try:
        await eng.run("tiktok", "a", "follow", "h", fake_ok)
        raise AssertionError("limit 0 did not block")
    except QuotaExceeded:
        pass

    # 8. dry_run on a blocked account still refuses
    cfg.dry_run = True
    try:
        await eng.run("x", "a", "like", "u2", fake_ok)
        raise AssertionError("blocked account allowed in dry_run")
    except ChallengeDetected:
        pass
    cfg.dry_run = False

    # 9. a no-op "already liked" like does not consume quota
    store.log("instagram", "a", "like", "u1", ok=True, detail="already liked")
    assert store.today_count("instagram", "a", "like") == 2

    # 10. feed_read with n < 1 returns no posts and does not touch the browser
    class Dummy(BrowserAdapter):
        platform = "dummy"

        async def logged_in(self):
            return False

        async def like(self, url):
            return True, "x"

        async def comment(self, url, text):
            return True, "x"

        async def follow(self, handle):
            return True, "x"

    assert await Dummy("a", tmp).feed_read(0) == []

    # 11. Cookie-Editor rows map to Playwright cookie shape
    c = to_playwright_cookie({
        "name": "sessionid", "value": "v", "domain": ".instagram.com", "path": "/",
        "sameSite": "no_restriction", "secure": True, "httpOnly": True, "expirationDate": 123.5,
    })
    assert c == {
        "name": "sessionid", "value": "v", "domain": ".instagram.com", "path": "/",
        "httpOnly": True, "secure": True, "sameSite": "None", "expires": 123.5,
    }, c
    assert to_playwright_cookie({"name": "", "value": "v", "domain": ".x.com"}) is None

    store.close()
    print("engine self-check passed")


if __name__ == "__main__":
    asyncio.run(main())
