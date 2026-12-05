"""RTK extension for Tau — rewrite bash commands to use rtk for token savings.

Requires: rtk >= 0.23.0 in PATH.

This is a thin delegating extension: all rewrite logic lives in `rtk rewrite`,
which is the single source of truth. To add or change rewrite rules, edit the
Rust registry — not this file.

Exit code contract for `rtk rewrite`:
    0 + stdout  Rewrite found -> mutate command
    1           No RTK equivalent -> pass through unchanged
    3 + stdout  Rewrite (advisory) -> mutate command

Install:
    tau install git:github.com/tkoyama010/tau-rtk

Or copy to ~/.tau/extensions/:
    cp extension.py ~/.tau/extensions/tau_rtk.py

Set RTK_DISABLED=1 to turn the rewrite off for a session.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess

from tau_coding.extensions import ExtensionAPI, ToolCallHookEvent, ToolCallHookResult

REWRITE_TIMEOUT_SECONDS = 2.0
MIN_SUPPORTED_RTK_MINOR = 23

_SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_semver(raw: str) -> tuple[int, int, int] | None:
    """Return the first X.Y.Z found in `raw`, or None."""
    match = _SEMVER.search(raw)
    if match is None:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def rtk_is_supported() -> bool:
    """True when `rtk` is on PATH and new enough to have `rtk rewrite`."""
    if shutil.which("rtk") is None:
        return False
    try:
        result = subprocess.run(
            ["rtk", "--version"],
            capture_output=True,
            timeout=REWRITE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode != 0:
        return False
    parsed = parse_semver(result.stdout.decode("utf-8", "replace"))
    if parsed is None:
        return True
    major, minor, _ = parsed
    return not (major == 0 and minor < MIN_SUPPORTED_RTK_MINOR)


async def rewrite_command(command: str) -> str | None:
    """Ask rtk to rewrite `command`. None means pass it through unchanged."""
    try:
        process = await asyncio.create_subprocess_exec(
            "rtk",
            "rewrite",
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return None
    try:
        stdout, _ = await asyncio.wait_for(
            process.communicate(), REWRITE_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        return None
    if process.returncode not in (0, 3):
        return None
    return stdout.decode("utf-8", "replace").strip() or None


def setup(tau: ExtensionAPI) -> None:
    """Subscribe the bash rewrite hook. No-op when rtk is missing or too old."""
    if not rtk_is_supported():
        return

    async def rewrite_bash(
        event: ToolCallHookEvent, context: object
    ) -> ToolCallHookResult | None:
        del context
        if event.tool_name != "bash":
            return None
        command = event.arguments.get("command")
        if not isinstance(command, str) or not command.strip():
            return None
        if command.startswith("rtk ") or os.environ.get("RTK_DISABLED") == "1":
            return None
        rewritten = await rewrite_command(command)
        if rewritten is None or rewritten == command:
            return None
        arguments = dict(event.arguments)
        arguments["command"] = rewritten
        return ToolCallHookResult(arguments=arguments)

    tau.on("tool_call", rewrite_bash)
