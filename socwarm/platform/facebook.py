"""Facebook adapter. Manual login in persistent profile (c_user cookie)."""
from __future__ import annotations

from .base import BrowserAdapter, read_cookie

FEED_JS = """
(n) => {
  const seen = new Set(); const out = [];
  for (const card of document.querySelectorAll('[aria-posinset]')) {
    const link = card.querySelector('a[href*="/posts/"], a[href*="/permalink/"], a[href*="/videos/"], a[href*="/reel/"], a[href*="photo/?fbid="]');
    if (!link) continue;
    const u = new URL(link.href);
    for (const k of [...u.searchParams.keys()]) if (k.startsWith('__cft__')) u.searchParams.delete(k);
    const href = u.toString();
    if (seen.has(href)) continue;
    seen.add(href);
    const text = (card.innerText || '').replace(/Facebook/g, ' ').replace(/\\s+/g, ' ').trim().slice(0, 300);
    out.push({url: href, author: '', caption: text});
    if (out.length >= n) break;
  }
  return out;
}
"""


class FacebookAdapter(BrowserAdapter):
    platform = "facebook"
    home = "https://www.facebook.com/"
    feed_js = FEED_JS
    feed_selector = '[aria-posinset]'

    async def logged_in(self) -> bool:
        return await read_cookie(self, "https://www.facebook.com", ("c_user",))

    async def like(self, url: str) -> tuple[bool, str]:
        p = await self.goto(url)
        unlike = p.locator(
            'div[role="button"][aria-label^="Batal Suka"], div[role="button"][aria-label^="Hapus Suka"], '
            'div[role="button"][aria-label^="Unlike"], div[role="button"][aria-label^="Remove Like"]'
        )
        if await unlike.count():
            return True, "already liked"
        btn = p.locator(
            'div[role="button"][aria-label*="Tanggapi dengan Suka"], div[role="button"][aria-label*="React with Like"], '
            'div[role="button"][aria-label^="Like"]'
        )
        if await btn.count() == 0:
            return False, "like button not found (selectors changed?)"
        # A notifications dialog overlaps the react row; a DOM click skips hit-testing.
        await btn.first.evaluate("e => e.click()")
        await p.wait_for_timeout(1500)
        if await unlike.count():
            return True, "liked"
        return False, "click did not register"

    async def comment(self, url: str, text: str) -> tuple[bool, str]:
        p = await self.goto(url)
        box = p.locator('div[contenteditable="true"][role="textbox"]').last
        if await box.count() == 0:
            trigger = p.locator(
                'div[role="button"][aria-label^="Komentar di postingan"], '
                'div[role="button"][aria-label^="Comment on post"], div[role="button"][aria-label^="Comment"]'
            )
            if await trigger.count() == 0:
                return False, "comment box not found (selectors changed?)"
            await trigger.first.click(timeout=8000, force=True)
            box = p.locator('div[contenteditable="true"][role="textbox"]').last
        await box.wait_for(timeout=8000)
        await box.click()
        await box.type(text, delay=40)
        await box.press("Enter")
        await p.wait_for_timeout(2000)
        if await p.get_by_text(text[:40]).count():
            return True, "commented"
        return False, "comment submitted but not visible"

    async def follow(self, handle: str) -> tuple[bool, str]:
        user = handle.lstrip("@")
        p = await self.goto(f"https://www.facebook.com/{user}")
        btn = p.locator('div[role="button"]:text-is("Follow"), div[role="button"]:text-is("Ikuti")')
        if await btn.count() == 0:
            if await p.locator(
                'div[role="button"]:text-is("Following"), div[role="button"]:text-is("Mengikuti")'
            ).count():
                return True, "already following"
            return False, "follow button not found (selectors changed?)"
        await btn.first.click(timeout=8000, force=True)
        await p.wait_for_timeout(1200)
        return True, "followed"
