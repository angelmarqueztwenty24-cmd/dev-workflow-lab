"""A pretend gateway: sends heartbeats for a few tags into Kafka.

`simulate` is pure (same inputs, same events), so a rerun can be compared and tests need no
broker. `main` publishes them with `labapi.stream.Publisher` and reports how many were
confirmed. Run it with `just gateway-sim`.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from uuid import NAMESPACE_URL, uuid5

from labapi.config import Settings
from labapi.events import Alarm, Heartbeat, new_trace_id
from labapi.stream import DeliveryError, Publisher, make_publisher

MAX_TAGS = 100
MAX_BEATS = 10_000


def simulate(
    *,
    tenant_id: str,
    tags: int,
    beats: int,
    start: datetime,
    interval_s: float,
    trace_id: str,
) -> list[Heartbeat]:
    if not 1 <= tags <= MAX_TAGS:
        raise ValueError(f"tags must be 1..{MAX_TAGS}")
    if not 1 <= beats <= MAX_BEATS:
        raise ValueError(f"beats must be 1..{MAX_BEATS}")
    events: list[Heartbeat] = []
    for seq in range(beats):
        for number in range(1, tags + 1):
            tag_id = f"tag-{number}"
            events.append(
                Heartbeat(
                    # Derived, not random: the same run gives the same ids, so a rerun is a
                    # duplicate a consumer must recognise, which is what the lab tests.
                    event_id=uuid5(NAMESPACE_URL, f"{trace_id}/{tenant_id}/{tag_id}/{seq}"),
                    trace_id=trace_id,
                    tenant_id=tenant_id,
                    tag_id=tag_id,
                    gateway_id="gw-sim",
                    sent_at=start + timedelta(seconds=seq * interval_s),
                    seq=seq,
                )
            )
    return events


def simulate_alarms(*, tenant_id: str, count: int, start: datetime, trace_id: str) -> list[Alarm]:
    """`count` critical alarms, all about tag-1. Same inputs give the same ids (see simulate)."""
    if not 1 <= count <= MAX_BEATS:
        raise ValueError(f"count must be 1..{MAX_BEATS}")
    return [
        Alarm(
            event_id=uuid5(NAMESPACE_URL, f"{trace_id}/{tenant_id}/alarm/{number}"),
            trace_id=trace_id,
            tenant_id=tenant_id,
            tag_id="tag-1",
            severity="critical",
            message=f"simulated alarm {number}",
            raised_at=start + timedelta(seconds=number),
        )
        for number in range(count)
    ]


def main(
    argv: Sequence[str] | None = None,
    make: Callable[[str], Publisher] = make_publisher,
) -> int:
    parser = argparse.ArgumentParser(description="Send simulated heartbeats into Kafka.")
    parser.add_argument("--tenant", default="acme")
    parser.add_argument("--tags", type=int, default=3)
    parser.add_argument("--beats", type=int, default=5)
    parser.add_argument("--interval", type=float, default=10.0, help="seconds between beats")
    parser.add_argument("--alarms", type=int, default=0, help="also raise this many alarms")
    parser.add_argument("--trace", default=None, help="trace id (default: a new one)")
    parser.add_argument("--bootstrap", default=Settings().kafka_bootstrap)
    args = parser.parse_args(argv)

    trace_id = args.trace or new_trace_id()
    try:
        events = simulate(
            tenant_id=args.tenant,
            tags=args.tags,
            beats=args.beats,
            start=datetime.now(UTC),
            interval_s=args.interval,
            trace_id=trace_id,
        )
        alarms = (
            simulate_alarms(
                tenant_id=args.tenant, count=args.alarms, start=datetime.now(UTC), trace_id=trace_id
            )
            if args.alarms
            else []
        )
        publisher = make(args.bootstrap)
        for event in events:
            publisher.publish(event)
        for alarm in alarms:
            publisher.publish(alarm)
        publisher.flush(timeout=30)
    except (ValueError, DeliveryError) as error:
        print(f"gateway-sim failed: {error}", file=sys.stderr)
        return 1
    extra = f" and {len(alarms)} alarms" if alarms else ""
    print(f"published {len(events)} heartbeats{extra} to {args.bootstrap} (trace {trace_id})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
