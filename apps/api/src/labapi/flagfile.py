"""Read and flip the flag file the workers watch (`just flag-list`, `just flag-set`).

The file is OpenFeature's flagd JSON format. Only the known kill switches can be set: a typo in
a kill switch would silently do nothing, so unknown keys are refused. Writes replace the file in
one step, because the workers re-read it every few seconds and must never see half a file.
"""

import argparse
import json
import os
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

# Kept next to the notifier's channel list by a test: add a channel and that test fails here.
KNOWN_FLAGS = (
    "channel.email.enabled",
    "channel.push.enabled",
    "channel.sms.enabled",
    "monitor.enabled",
)
DEFAULT_FILE = ".lab/flags.json"


def read(path: Path) -> dict[str, bool]:
    """The state of every known flag. A missing file, or a flag missing from it, is on."""
    state = dict.fromkeys(KNOWN_FLAGS, True)
    try:
        flags = json.loads(Path(path).read_text()).get("flags", {})
    except (FileNotFoundError, ValueError):
        return state
    for key in KNOWN_FLAGS:
        variant = flags.get(key, {}).get("defaultVariant")
        if variant == "off":
            state[key] = False
    return state


def _render(state: dict[str, bool]) -> str:
    flags = {
        key: {
            "state": "ENABLED",
            "variants": {"on": True, "off": False},
            "defaultVariant": "on" if state[key] else "off",
        }
        for key in KNOWN_FLAGS
    }
    return json.dumps({"flags": flags}, indent=2) + "\n"


def _write(path: Path, state: dict[str, bool]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".flags-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(_render(state))
        os.replace(tmp, path)  # one step: a reader sees the old file or the new one
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def set_flag(path: Path, key: str, on: bool) -> None:
    if key not in KNOWN_FLAGS:
        raise ValueError(f"unknown flag '{key}'. Known flags: {', '.join(KNOWN_FLAGS)}")
    state = read(path)
    state[key] = on
    _write(path, state)


def init(path: Path) -> bool:
    """Create the file with everything on, unless it exists. Returns whether it was created."""
    if Path(path).exists():
        return False
    _write(path, dict.fromkeys(KNOWN_FLAGS, True))
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show or flip the kill switches.")
    parser.add_argument("--file", default=os.environ.get("LAB_FLAGS_FILE", DEFAULT_FILE))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show every flag")
    commands.add_parser("init", help="create the file, everything on, if it is missing")
    setter = commands.add_parser("set", help="switch one flag on or off")
    setter.add_argument("key")
    setter.add_argument("state", choices=("on", "off"))
    args = parser.parse_args(argv)
    path = Path(args.file)

    if args.command == "init":
        init(path)
    elif args.command == "set":
        try:
            set_flag(path, args.key, args.state == "on")
        except ValueError as error:
            print(error, file=sys.stderr)
            return 2
        print(f"{args.key} -> {args.state} (workers notice within about 5 seconds)")
    for key, value in read(path).items():
        print(f"{key:<24} {'on' if value else 'off'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
