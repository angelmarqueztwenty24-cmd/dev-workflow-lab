"""Alarms: which channels hear about them, and the table that remembers who still must be told.

The consumer never sends anything. It writes one pending row per channel and commits; a worker
sends later. A crash after the write and before the commit replays the alarm, and the primary
key (alarm_id, channel) turns the replay into a no-op.
"""

from typing import Literal

import psycopg

from labapi.consumer import StoreUnavailable
from labapi.events import Alarm

Channel = Literal["sms", "email", "push"]
CHANNELS: tuple[Channel, ...] = ("sms", "email", "push")

_ROUTES: dict[str, tuple[Channel, ...]] = {
    "info": ("email",),
    "warning": ("email", "push"),
    "critical": ("sms", "email", "push"),
}


def channels_for(severity: str) -> tuple[Channel, ...]:
    """The louder the alarm, the more ways it reaches a person."""
    return _ROUTES[severity]


class AlarmDeliveryStore:
    """Writes pending deliveries with one statement per batch."""

    _SQL = (
        "INSERT INTO alarm_deliveries "
        "(alarm_id, channel, tenant_id, tag_id, severity, message, trace_id, raised_at) "
        "SELECT * FROM unnest(%s::uuid[], %s::text[], %s::text[], %s::text[], %s::text[], "
        "%s::text[], %s::text[], %s::timestamptz[]) "
        "ON CONFLICT (alarm_id, channel) DO NOTHING "
        "RETURNING alarm_id"
    )

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def insert(self, alarms: list[Alarm]) -> int:
        """Returns how many alarms were new. Raises StoreUnavailable if Postgres is unreachable."""
        pairs = [(a, channel) for a in alarms for channel in channels_for(a.severity)]
        if not pairs:
            return 0
        params = (
            [a.event_id for a, _ in pairs],
            [channel for _, channel in pairs],
            [a.tenant_id for a, _ in pairs],
            [a.tag_id for a, _ in pairs],
            [a.severity for a, _ in pairs],
            [a.message for a, _ in pairs],
            [a.trace_id for a, _ in pairs],
            [a.raised_at for a, _ in pairs],
        )
        try:
            with psycopg.connect(self._conninfo) as conn:
                inserted = conn.execute(self._SQL, params).fetchall()
        except psycopg.OperationalError as error:
            raise StoreUnavailable(str(error).strip().splitlines()[0]) from error
        return len({row[0] for row in inserted})
