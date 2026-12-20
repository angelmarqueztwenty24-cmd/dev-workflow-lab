"""Kill switches. One question, `enabled(key)`, answered from a flag file through OpenFeature.

OpenFeature is the vendor-neutral flag API: worker code asks "is sms enabled?" and does not know
where the answer lives. Here it lives in a JSON file (`flagd` format). In the cluster the file is
a ConfigMap, so flipping a flag is a `kubectl apply`, not a deploy.

The rule that matters: ANY problem means "enabled". A missing flag, a missing or broken file, a
broken provider. A flag system that fails must never stop alarms by accident. Only an explicit
"off" in a readable file turns something off.
"""

import logging
import os
import time
from pathlib import Path
from typing import Any

from openfeature import api
from openfeature.provider import ProviderStatus

FLAG_FILE_ENV = "LAB_FLAGS_FILE"

log = logging.getLogger(__name__)

# The file provider loads in the background. Reading before it is ready returns the default, so a
# worker that starts with SMS switched off could send once. Wait briefly, then carry on enabled.
READY_TIMEOUT_S = 3.0


class Flags:
    def __init__(self, client: Any) -> None:
        self._client = client

    def enabled(self, key: str) -> bool:
        try:
            return bool(self._client.get_boolean_value(key, True))
        except Exception:  # noqa: BLE001  by design: whatever went wrong, stay enabled
            log.warning("flag %s could not be read, treating it as enabled", key, exc_info=True)
            return True


def configure_flags(path: str | None = None) -> Flags:
    """Use the flag file at `path` (or $LAB_FLAGS_FILE). No file means every flag is enabled."""
    path = path or os.environ.get(FLAG_FILE_ENV)
    if path and Path(path).is_file():
        from openfeature.contrib.provider.flagd import FlagdProvider
        from openfeature.contrib.provider.flagd.config import ResolverType

        try:
            api.set_provider(
                FlagdProvider(resolver_type=ResolverType.FILE, offline_flag_source_path=path)
            )
        except Exception:  # noqa: BLE001  a provider that cannot start leaves the safe default
            log.warning("flag file %s could not be loaded, all flags enabled", path, exc_info=True)
    elif path:
        log.warning("flag file %s does not exist, all flags enabled", path)
    client = api.get_client()
    if path and Path(path).is_file():
        _wait_until_ready(client)
    return Flags(client)


def _wait_until_ready(client: Any) -> None:
    deadline = time.monotonic() + READY_TIMEOUT_S
    while client.get_provider_status() != ProviderStatus.READY:
        if time.monotonic() >= deadline:
            log.warning("flag provider not ready after %s s, all flags enabled", READY_TIMEOUT_S)
            return
        time.sleep(0.02)
