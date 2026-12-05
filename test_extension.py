"""Runnable check for extension.py — no test framework needed.

Needs a Python that can import `tau_coding`, i.e. the interpreter Tau runs under.
With a nix-installed Tau, reuse the site-packages list from the wrapper:

    PP=$(python3 -c "
    import re
    s = open('/nix/store/<tau>/bin/.tau-wrapped').read()
    print(':'.join(dict.fromkeys(re.findall(r\\\"'(/nix/store/[^']*site-packages)'\\\", s))))
    ")
    PYTHONPATH="$PP" <tau-python> test_extension.py

Or, if Tau's environment is already active:  python test_extension.py
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import os
import pathlib
import stat
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent

_spec = importlib.util.spec_from_file_location("tau_rtk", HERE / "extension.py")
assert _spec is not None and _spec.loader is not None
tau_rtk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tau_rtk)

from tau_coding.extensions import ToolCallHookEvent  # noqa: E402


class FakeAPI:
    """Captures what setup() registers."""

    def __init__(self) -> None:
        self.hooks: dict[str, object] = {}

    def on(self, event: str, handler: object = None):  # noqa: ANN001, ANN201
        if handler is None:  # decorator form
            def decorator(fn):  # noqa: ANN001, ANN202
                self.hooks[event] = fn
                return fn

            return decorator
        self.hooks[event] = handler
        return handler


def make_fake_rtk(directory: pathlib.Path, *, version: str, rewrite_exit: int) -> None:
    path = directory / "rtk"
    path.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "--version" ]; then echo "rtk %s"; exit 0; fi\n'
        'if [ "$1" = "rewrite" ]; then echo "REWRITTEN"; exit %d; fi\n'
        "exit 1\n" % (version, rewrite_exit)
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)


@contextlib.contextmanager
def fake_rtk_path(path_entry: pathlib.Path):
    """Put `path_entry` first on PATH for the whole block.

    The hook resolves `rtk` through PATH at call time, so PATH has to stay
    patched while the hook runs — not only while setup() probes the version.
    """
    original = os.environ["PATH"]
    os.environ["PATH"] = f"{path_entry}{os.pathsep}{original}"
    try:
        yield
    finally:
        os.environ["PATH"] = original


@contextlib.contextmanager
def path_only(path_entry: pathlib.Path):
    """Replace PATH entirely, so a real rtk elsewhere cannot be found."""
    original = os.environ["PATH"]
    os.environ["PATH"] = str(path_entry)
    try:
        yield
    finally:
        os.environ["PATH"] = original


def hook_for(path_entry: pathlib.Path):
    """Run setup() with `path_entry` first on PATH and return the hook."""
    with fake_rtk_path(path_entry):
        api = FakeAPI()
        tau_rtk.setup(api)
        return api.hooks.get("tool_call")


def bash_event(command: str) -> ToolCallHookEvent:
    return ToolCallHookEvent(tool_name="bash", arguments={"command": command})


def check_parse_semver() -> None:
    assert tau_rtk.parse_semver("rtk 0.47.0") == (0, 47, 0)
    assert tau_rtk.parse_semver("1.2.3-rc4") == (1, 2, 3)
    assert tau_rtk.parse_semver("no version here") is None


def check_rewrite_cases() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)
        make_fake_rtk(tmpdir, version="0.47.0", rewrite_exit=0)
        with fake_rtk_path(tmpdir):
            hook = hook_for(tmpdir)
            assert hook is not None, "setup() should register the hook"

            # exit 0 -> mutate
            result = asyncio.run(hook(bash_event("rg pattern"), None))
            assert result is not None and result.arguments is not None
            assert result.arguments["command"] == "REWRITTEN"

            # unrelated tool -> untouched
            other = ToolCallHookEvent(tool_name="read", arguments={"path": "x"})
            assert asyncio.run(hook(other, None)) is None

            # already rtk -> untouched
            assert asyncio.run(hook(bash_event("rtk rg pattern"), None)) is None

            # empty command -> untouched
            assert asyncio.run(hook(bash_event("   "), None)) is None

            # RTK_DISABLED=1 -> untouched
            os.environ["RTK_DISABLED"] = "1"
            try:
                assert asyncio.run(hook(bash_event("rg pattern"), None)) is None
            finally:
                del os.environ["RTK_DISABLED"]

            # advisory rewrite (exit 3) -> mutate
            make_fake_rtk(tmpdir, version="0.47.0", rewrite_exit=3)
            result = asyncio.run(hook(bash_event("rg pattern"), None))
            assert result is not None and result.arguments["command"] == "REWRITTEN"

            # no equivalent (exit 1) -> untouched
            make_fake_rtk(tmpdir, version="0.47.0", rewrite_exit=1)
            assert asyncio.run(hook(bash_event("rg pattern"), None)) is None

            # unexpected exit (2) -> untouched
            make_fake_rtk(tmpdir, version="0.47.0", rewrite_exit=2)
            assert asyncio.run(hook(bash_event("rg pattern"), None)) is None


def check_disabled_cases() -> None:
    # too old -> setup() registers nothing
    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = pathlib.Path(tmp)
        make_fake_rtk(tmpdir, version="0.22.0", rewrite_exit=0)
        assert hook_for(tmpdir) is None

    # missing rtk -> setup() registers nothing
    with tempfile.TemporaryDirectory() as empty:
        with path_only(pathlib.Path(empty)):
            assert hook_for(pathlib.Path(empty)) is None


def main() -> int:
    check_parse_semver()
    check_rewrite_cases()
    check_disabled_cases()
    print("ok: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
