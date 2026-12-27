> **Moved.** This extension is now bundled with
> [oh-my-tau](https://github.com/tkoyama010/oh-my-tau): `uv tool install oh-my-tau`
> brings it along, and there is nothing left to install by URL. This repository is
> archived and kept for the history.

# tau-rtk

RTK extension for [Tau](https://github.com/huggingface/tau) coding agent — rewrites bash commands to use [rtk](https://github.com/rtk-ai/rtk) for token savings.

## Features

- **Hooks every `bash` tool call** and asks `rtk rewrite` for a cheaper equivalent
- **Thin delegating extension** — all rewrite rules live in rtk's Rust registry, so this file never needs to know them
- **Fails open** — anything unexpected passes the command through unchanged
- **Self-disabling** — no-op when `rtk` is missing from PATH or older than 0.23.0
- **`RTK_DISABLED=1`** turns the rewrite off for a session

## Requirements

- `rtk` >= 0.23.0 in PATH (0.23.0 is when `rtk rewrite` was introduced)
- [Tau](https://github.com/huggingface/tau) (Python 3.12+)

## Installation

```bash
tau install git:github.com/tkoyama010/tau-rtk
```

Or copy the file manually:

```bash
mkdir -p ~/.tau/extensions
cp extension.py ~/.tau/extensions/tau_rtk.py
```

## How it works

The extension subscribes to Tau's `tool_call` hook. For every `bash` call it runs
`rtk rewrite <command>` and rewrites the arguments when rtk reports a cheaper form:

| `rtk rewrite` exit code | Meaning | What the extension does |
| --- | --- | --- |
| `0` + stdout | Rewrite found | Mutate `command` to stdout |
| `1` | No rtk equivalent | Pass through unchanged |
| `3` + stdout | Advisory rewrite | Mutate `command` to stdout |
| anything else | Unexpected | Pass through unchanged |

Commands that already start with `rtk ` are never rewritten, and the subprocess
gets a 2 second timeout.

Because the rewrite happens before execution, the agent sees the rewritten command
in its transcript — the tool result matches what actually ran.

## Configuration

| Variable | Effect |
| --- | --- |
| `RTK_DISABLED=1` | Skip rewriting for this session |

## Development

The check in `test_extension.py` uses plain asserts and a fake `rtk` on PATH, so no
test framework is needed. It does need a Python that can import `tau_coding` — the
same interpreter Tau runs under.

With a nix-installed Tau, reuse the site-packages list from the wrapper:

```bash
PP=$(python3 -c "
import re
s = open('/nix/store/<tau-store-path>/bin/.tau-wrapped').read()
print(':'.join(dict.fromkeys(re.findall(r\"'(/nix/store/[^']*site-packages)'\", s))))
")
PYTHONPATH="$PP" /nix/store/<python-store-path>/bin/python3.14 test_extension.py
```

With a `uv`-installed Tau, run it inside the tool environment:

```bash
uv run --with tau-ai python test_extension.py
```

## License

MIT
