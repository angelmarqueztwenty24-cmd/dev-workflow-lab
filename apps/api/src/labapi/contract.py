"""Export the API contract.

The committed file packages/contracts/openapi.json is what clients are generated from, and
a test fails if it drifts from what the code actually serves. Regenerate with: just contract
"""

import json
import sys

from .main import create_app


def render() -> str:
    # sort_keys + trailing newline make the output stable, so diffs show real changes only.
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    sys.stdout.write(render())


if __name__ == "__main__":
    main()
