"""The heartbeat monitor: silence becomes an alarm, once per outage.

A heartbeat that never arrives triggers nothing by itself, because there is no event to react to.
So the monitor asks, every few seconds, "which tags have not been heard from since the cutoff?"
and publishes an Alarm for each onto the alarms topic. The pipeline from step 9 on does the rest
(pending deliveries, channel workers).

The alarm's id is derived from the tag and the time of its LAST heartbeat: checking again during
the same outage gives the same id, and a later outage (after the tag spoke again) gives a new
one. Downstream, the delivery table's key (alarm_id, channel) makes a repeat harmless anyway;
the monitor also remembers what it raised so it does not spam Kafka every interval.

Cost per check: one query over the latest beat of each tag, O(T log N) with the
(tenant_id, tag_id, sent_at DESC) index for T tags and N stored heartbeats, plus one alarm per
newly silent tag. Limit: a tag that has never sent a heartbeat is unknown to the monitor; to
catch that you need a registry of expected tags.
"""

import argparse
import signal
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

import psycopg

from labapi.config import Settings
from labapi.consumer import StoreUnavailable
from labapi.db_admin import admin_url
from labapi.events import Alarm
from labapi.stream import DeliveryError

Severity = Literal["info", "warning", "critical"]


@dataclass(frozen=True)
class SilentTag:
    tenant_id: str
    tag_id: str
    last_seen: datetime


@dataclass(frozen=True)
class MonitorResult:
    silent: int
    raised: int
    suppressed: int
    paused: bool = False  # the monitor.enabled kill switch is off: nothing was checked


class FlagReader(Protocol):
    def enabled(self, key: str) -> bool: ...


class SilenceReader(Protocol):
    def silent_since(self, cutoff: datetime) -> list[SilentTag]: ...


class AlarmPublisher(Protocol):
    def publish(self, event: Alarm) -> None: ...

    def flush(self, timeout: float) -> int: ...


def silence_alarm(tag: SilentTag, now: datetime, severity: Severity = "warning") -> Alarm:
    event_id = uuid5(
        NAMESPACE_URL, f"silence/{tag.tenant_id}/{tag.tag_id}/{tag.last_seen.isoformat()}"
    )
    quiet_for = int((now - tag.last_seen).total_seconds())
    return Alarm(
        event_id=event_id,
        trace_id=f"trc_{event_id.hex[:16]}",
        tenant_id=tag.tenant_id,
        tag_id=tag.tag_id,
        severity=severity,
        message=(
            f"No heartbeat from {tag.tag_id} for {quiet_for}s "
            f"(last seen {tag.last_seen.isoformat()})"
        ),
        raised_at=now,
    )


class HeartbeatReader:
    """Reads each tag's newest heartbeat. Uses the (tenant_id, tag_id, sent_at DESC) index."""

    _SQL = (
        "SELECT tenant_id, tag_id, last_seen FROM ("
        "  SELECT DISTINCT ON (tenant_id, tag_id) tenant_id, tag_id, sent_at AS last_seen "
        "  FROM heartbeat_events ORDER BY tenant_id, tag_id, sent_at DESC"
        ") latest WHERE last_seen < %s ORDER BY tenant_id, tag_id"
    )

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def silent_since(self, cutoff: datetime) -> list[SilentTag]:
        try:
            with psycopg.connect(self._conninfo) as conn:
                rows = conn.execute(self._SQL, (cutoff,)).fetchall()
        except psycopg.OperationalError as error:
            raise StoreUnavailable(str(error).strip().splitlines()[0]) from error
        return [SilentTag(tenant_id=r[0], tag_id=r[1], last_seen=r[2]) for r in rows]


class HeartbeatMonitor:
    def __init__(
        self,
        reader: SilenceReader,
        publisher: AlarmPublisher,
        *,
        silence_s: float,
        severity: Severity = "warning",
        flags: FlagReader | None = None,
    ) -> None:
        self._flags = flags
        self._reader = reader
        self._publisher = publisher
        self._silence = timedelta(seconds=silence_s)
        self._severity: Severity = severity
        self._raised: set[UUID] = set()

    @property
    def remembered_outages(self) -> int:
        """How many outages are remembered: never more than the tags silent right now."""
        return len(self._raised)

    def run_once(self, now: datetime) -> MonitorResult:
        if self._flags is not None and not self._flags.enabled("monitor.enabled"):
            # Switched off: look at nothing, raise nothing, remember nothing. An outage that
            # is still going on when it is switched back on is raised then.
            return MonitorResult(silent=0, raised=0, suppressed=0, paused=True)
        silent = self._reader.silent_since(now - self._silence)
        alarms = [silence_alarm(tag, now, self._severity) for tag in silent]
        new = [alarm for alarm in alarms if alarm.event_id not in self._raised]
        for alarm in new:
            self._publisher.publish(alarm)
        if new:
            self._publisher.flush(30)  # raises DeliveryError: nothing is remembered, so retried
        # Remember only what is still silent, so the set cannot grow beyond the silent tags.
        self._raised = {alarm.event_id for alarm in alarms}
        return MonitorResult(silent=len(silent), raised=len(new), suppressed=len(alarms) - len(new))


def main(argv: Sequence[str] | None = None) -> int:
    from labapi.stream import make_publisher

    parser = argparse.ArgumentParser(description="Raise an alarm for each tag that went quiet.")
    parser.add_argument("--bootstrap", default=Settings().kafka_bootstrap)
    parser.add_argument("--silence", type=float, default=30.0, help="seconds without a heartbeat")
    parser.add_argument("--interval", type=float, default=10.0, help="seconds between checks")
    parser.add_argument("--severity", choices=("info", "warning", "critical"), default="warning")
    parser.add_argument("--once", action="store_true", help="check once and exit")
    args = parser.parse_args(argv)

    from labapi.flags import configure_flags

    monitor = HeartbeatMonitor(
        HeartbeatReader(admin_url()),
        make_publisher(args.bootstrap),
        silence_s=args.silence,
        severity=args.severity,
        flags=configure_flags(),
    )
    stopping = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    print(f"monitor: silence>{args.silence}s every {args.interval}s", flush=True)
    was_paused = False
    while not stopping.is_set():
        try:
            result = monitor.run_once(datetime.now(UTC))
        except StoreUnavailable as error:
            print(f"database unavailable: {error}", file=sys.stderr)
            return 1
        except DeliveryError as error:
            print(f"alarm not confirmed by the broker, will retry: {error}", file=sys.stderr)
        else:
            if result.paused != was_paused:
                was_paused = result.paused
                print(
                    "monitor: PAUSED by flag monitor.enabled" if was_paused else "monitor: resumed",
                    flush=True,
                )
            if result.silent:
                print(
                    f"{result.silent} silent, {result.raised} new alarms, "
                    f"{result.suppressed} already raised",
                    flush=True,
                )
        if args.once:
            break
        stopping.wait(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
