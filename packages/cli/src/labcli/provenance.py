"""Pure helpers for provenance: no network, no git, easy to test.

Git already has a trailer concept (`git interpret-trailers`). We parse the same shape here so
the logic can be unit-tested without a repository; git is still the tool that *writes* them.
"""

import re

_TRAILER = re.compile(r"^([A-Za-z][A-Za-z0-9-]*):[ \t]+(\S.*)$")


def parse_trailers(message: str) -> dict[str, str]:
    """Return the trailers of a commit message, keys lower-cased, last value wins.

    A trailer block is the final paragraph, it must not be the subject line, and every line of
    it must look like `Key: value`. A paragraph that mixes prose and trailers is not a block.
    """
    paragraphs = [p for p in re.split(r"\n\s*\n", message.strip()) if p.strip()]
    if len(paragraphs) < 2:
        return {}
    found: dict[str, str] = {}
    for line in paragraphs[-1].splitlines():
        match = _TRAILER.match(line.strip())
        if match is None:
            return {}
        found[match.group(1).lower()] = match.group(2).strip()
    return found
