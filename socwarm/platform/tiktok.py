"""TikTok adapter. Most fragile DOM of the five; selectors keyed on data-e2e."""
from __future__ import annotations

from .base import BrowserAdapter, read_cookie

FEED_JS = """
(n) => {
  const seen = new Set(); const out = [];
  for (const a of document.querySelectorAll('a[href*="/video/"]')) {
    const href = a.href.split('?')[0];
    if (seen.has(href)) continue;
    seen.add(href);
    const box = a.closest('div[data-e2e="recommend-list-item-container"]') || a.closest('div');
    const text = (box?.innerText || '').replace(/\\s+/g, ' ').slice(0, 400);
    const m = href.match(/tiktok\\.com\\/@([^/]+)/);
    out.push({url: href, author: m ? m[1] : '', caption: text});
    if (out.length >= n) break;
  }
  return out;
}
"""


class TikTokAdapter(BrowserAdapter):
    platform = "tiktok"
    home = "https://www.tiktok.com/foryou"
    feed_js = FEED_JS
    feed_selector = 'a[href*="/video/"]'

    async def logged_in(self) -> bool:
        return await read_cookie(self, "https://www.tiktok.com", ("sessionid_ss", "sid_tt"))

    async def like(self, url: str) -> tuple[bool, str]:
        p = await self.goto(url)
        btn = p.locator('button:has([data-e2e="like-icon"])')
        if await btn.count() == 0:
            return False, "like button not found (selectors changed?)"
        await btn.first.click(timeout=8000)
        await p.wait_for_timeout(800)
        # TikTok toggles aria-pressed on the like button
        pressed = await btn.first.get_attribute("aria-pressed")
        if pressed == "true":
            return True, "liked"
        return True, "clicked (liked state unverified: aria-pressed absent)"

    async def comment(self, url: str, text: str) -> tuple[bool, str]:
        p = await self.goto(url)
        icon = p.locator('[data-e2e="comment-icon"]')
        if await icon.count() == 0:
            return False, "comment button not found (selectors changed?)"
        await icon.first.click(timeout=8000)
        box = p.locator('[data-e2e="comment-input"]')
        await box.wait_for(timeout=8000)
        await box.click()
        await p.keyboard.type(text, delay=40)
        post = p.locator('[data-e2e="comment-post"]')
        if await post.count() == 0:
            return False, "comment submit not found"
        await post.first.click(timeout=8000)
        await p.wait_for_timeout(2000)
        if await p.get_by_text(text[:40]).count():
            return True, "commented"
        return False, "comment submitted but not visible"

    async def follow(self, handle: str) -> tuple[bool, str]:
        user = handle.lstrip("@")
        p = await self.goto(f"https://www.tiktok.com/@{user}")
        btn = p.locator('button:has-text("Follow")')
        if await btn.count() == 0:
            if await p.locator('button:has-text("Following")').count():
                return True, "already following"
            return False, "follow button not found (selectors changed?)"
        await btn.first.click(timeout=8000)
        await p.wait_for_timeout(1200)
        return True, "followed"
