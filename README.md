# socwarm

Local MCP server for social account warm-up: AI reads feeds, scrolls, likes, comments and follows across **Instagram, Threads, Facebook, X and TikTok**, through a real Chromium profile with human pacing and daily quotas.

No passwords stored. Manual login once per platform in a persistent Playwright profile. `dry_run` is **on by default**: write actions are logged and never sent until switched off.

## Setup

```bash
cd /home/uchita/socwarm
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/playwright install chromium
```

Register the server in your MCP client (stdio):

```json
{
  "mcpServers": {
    "socwarm": {
      "command": "/home/uchita/socwarm/.venv/bin/python",
      "args": ["-m", "socwarm.server"],
      "cwd": "/home/uchita/socwarm"
    }
  }
}
```

Run standalone: `.venv/bin/python -m socwarm.server`

## Login (once per platform)

This host has no local display. Headed Chromium is launched against the Selkies desktop (`selkies-browser2`, Wayland socket), so the window shows up there. The `browser` block in `config.json` carries that socket path and args; on a machine with a normal desktop leave it out and Chromium opens locally.

1. Call `login(platform="instagram", account="main")`. A Chromium window opens at the home page.
2. Log in by hand in that window (email/password, 2FA, captcha — all manual).
3. Call `status(platform="instagram")` — expect `logged_in: true`.
4. **Threads reuses the Instagram profile dir**, so after the Instagram login also open `https://www.threads.net/` in that same window and confirm it is logged in (Meta sometimes asks one extra click).
5. Repeat `login()` for `facebook`, `x`, `tiktok`.

Accounts live in `data/profiles/<platform>-<account>/`, one isolated profile each.

Alternative to manual login: export cookies with the Cookie-Editor extension while logged in in your normal browser and call `import_cookies(platform, "<path to data/cookies/<platform>.json>")`, or paste the JSON array text. Threads cookies go into the shared `instagram-main` profile (`.threads.com` cookies do not collide with `.instagram.com`).

## Tools

| Tool | Purpose |
|---|---|
| `login(platform, account)` | Open headed browser, manual login |
| `status(platform?, account?)` | Session state, blocked flag, today's quota, recent actions |
| `import_cookies(platform, cookies)` | Load a Cookie-Editor JSON export (array text or .json path) into the profile |
| `feed_read(platform, n)` | List feed posts `{url, author, caption}` |
| `act_like(platform, post_url)` | Like a post |
| `act_comment(platform, post_url, text)` | Comment verbatim |
| `act_follow(platform, handle)` | Follow a profile |
| `act_scroll(platform, n)` | Scroll feed with human waits |
| `warmup_run(platform, minutes, like_ratio)` | Timed loop: read feed, like share, scroll |
| `set_dry_run(enabled)` | Toggle dry-run |
| `reset_account(platform, account)` | Clear `blocked` after manually solving a challenge |

## Warm-up behaviour (engine)

- **Pacing**: everything is serialized through one lock. Minimum gap 2.5 s + up to 3 s jitter between actions; write actions also dwell 2–8 s before firing.
- **Daily quota** per platform (see `config.json`): Instagram 80 likes / 15 comments / 20 follows, Threads 100/20/20, Facebook 100/20/20, X 150/20/20, TikTok 100/10/20.
- **Cooldown**: every 25 actions the engine sleeps 30–120 s.
- **Challenge stop**: captcha/login redirect detected → account marked `blocked`, action refused until solved manually and `reset_account` called.
- **Log**: every action and result goes to `data/socwarm.db` (`actions` table). Dry-run rows are marked and do not consume quota.

## Config (`config.json`, created on first run)

```json
{
  "dry_run": true,
  "headless": false,
  "pacing": {"min_gap": 2.5, "jitter": 3.0, "dwell": [2, 8], "cooldown_every": 25, "cooldown": [30, 120]},
  "limits": { "...": "per platform, per action" },
  "accounts": {"instagram": "main", "threads": "main", "facebook": "main", "x": "main", "tiktok": "main"},
  "browser": {"args": ["--ozone-platform=wayland", "--no-sandbox"], "env": {"XDG_RUNTIME_DIR": "...", "WAYLAND_DISPLAY": "wayland-0"}}
}
```

`browser.args` / `browser.env` are only used for headed (not headless) launches.

## Tests

```bash
.venv/bin/python tests/check_engine.py   # dry-run, quota, challenge, blocked logic
.venv/bin/python tests/check_tools.py    # MCP tools in a temp SOCWARM_HOME, no browser
```

`headless` must stay `false` for manual login. Different `account` names get different profiles and quota buckets.

## Known limits (read before going live)

- **Selectors are unverified against live logged-in pages.** Written against current public DOM patterns (aria-labels, `data-testid`, `data-e2e`, `role=article`). Each adapter returns `ok: false` with a reason when a selector misses instead of crashing. First live run per platform will likely need one selector fix (check `status` recent log, then the specific adapter file).
- **AI comments go out verbatim** on the live account when `dry_run=false`. Nothing rewrites or moderates them.
- **TikTok** is the most fragile DOM and reports `liked` as unverified when `aria-pressed` is absent.
- **Quota counting** is local (this DB only). Actions done by hand elsewhere are not counted.
- **No proxy / fingerprint rotation.** One real browser profile per account, which is the intent here.
