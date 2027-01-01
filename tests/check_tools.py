"""Smoke test of the MCP tool layer in a temp SOCWARM_HOME (no browser needed)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CODE = """
import asyncio
from fastmcp import Client
from fastmcp.exceptions import ToolError
from socwarm.server import mcp

async def main():
    async with Client(mcp) as c:
        r = await c.call_tool("reset_account", {"platform": "instagram"})
        assert r.data["blocked"] is False, r.data

        r = await c.call_tool("set_dry_run", {"enabled": True})
        assert r.data["dry_run"] is True, r.data

        r = await c.call_tool("act_like", {"platform": "instagram",
                                           "post_url": "https://www.instagram.com/p/x/"})
        assert r.data.get("dry_run") is True, r.data

        r = await c.call_tool("status", {"platform": "instagram"})
        assert "quota" in r.data["instagram"], r.data

        r = await c.call_tool("feed_read", {"platform": "instagram", "n": 0})
        assert r.data == [], r.data

        try:
            await c.call_tool("act_like", {"platform": "instagram",
                                           "post_url": "https://evil.example/p/x/"})
            foreign_rejected = False
        except ToolError:
            foreign_rejected = True
        assert foreign_rejected, "foreign url accepted"

        try:
            await c.call_tool("reset_account", {"platform": "instagram", "account": "../x"})
            account_rejected = False
        except ToolError:
            account_rejected = True
        assert account_rejected, "path traversal account accepted"

asyncio.run(main())
print("tool self-check passed")
"""


def main() -> None:
    home = Path(tempfile.mkdtemp(prefix="socwarm-tools-"))
    env = {**os.environ, "SOCWARM_HOME": str(home), "PYTHONPATH": str(ROOT)}
    proc = subprocess.run(
        [sys.executable, "-c", CODE], env=env, cwd=str(home), capture_output=True, text=True
    )
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        raise SystemExit(1)
    print(proc.stdout.strip())


if __name__ == "__main__":
    main()
