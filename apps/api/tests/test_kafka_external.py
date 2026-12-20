"""Kafka is reachable from the host on one loopback port, and the pieces agree about it.

A Kafka client connects to a bootstrap address, then reconnects to whatever address the broker
*advertises*. So three files must name the same door: the port registry, the kind config that
opens it, and the broker listener that advertises it. These tests fail when one drifts.
"""

import re
import shutil
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from labapi.config import Settings
from labapi.events import Heartbeat
from labapi.gateway import main, simulate
from labapi.stream import Publisher
from labapi.testing import ROOT
from test_k8s_wiring import recipe_lines
from test_stream import FakeProducer

KAFKA_YAML = (ROOT / "infra" / "k8s" / "kafka" / "kafka.yaml").read_text()
KIND = (ROOT / "infra" / "k8s" / "kind-config.yaml").read_text()
REGISTRY = (ROOT / "infra" / "ports.env").read_text()
START = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

needs_just = pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")


def registered() -> int:
    match = re.search(r"^LAB_PORT_KAFKA=(\d+)$", REGISTRY, re.M)
    assert match, "LAB_PORT_KAFKA is not in infra/ports.env"
    return int(match.group(1))


def test_the_kafka_port_is_registered_inside_the_block() -> None:
    assert registered() == 47181


def test_kind_opens_the_door_on_loopback_to_the_brokers_node_port() -> None:
    assert re.search(
        rf'containerPort:\s*30081\s*\n\s*hostPort:\s*{registered()}\s*\n\s*listenAddress:\s*"127\.0\.0\.1"',
        KIND,
    )


def test_the_broker_advertises_the_same_door_kind_opens() -> None:
    assert re.search(r"type:\s*nodeport", KAFKA_YAML)
    assert re.search(r"nodePort:\s*30081\b", KAFKA_YAML)
    assert re.search(r'advertisedHost:\s*"?127\.0\.0\.1"?', KAFKA_YAML)
    assert re.search(rf"advertisedPort:\s*{registered()}\b", KAFKA_YAML)


def test_the_internal_listener_is_still_there_for_pods() -> None:
    assert re.search(r"name:\s*plain\b[\s\S]*?port:\s*9092", KAFKA_YAML)


def test_the_client_default_points_at_the_registered_door() -> None:
    default = Settings.model_fields["kafka_bootstrap"].default
    assert default == f"127.0.0.1:{registered()}"


def test_the_simulator_makes_every_tag_beat_in_order() -> None:
    events = simulate(
        tenant_id="acme", tags=3, beats=4, start=START, interval_s=10, trace_id="trc_sim_one"
    )
    assert len(events) == 12
    assert {e.trace_id for e in events} == {"trc_sim_one"}
    assert len({e.event_id for e in events}) == 12
    assert {e.tag_id for e in events} == {"tag-1", "tag-2", "tag-3"}
    for tag in ("tag-1", "tag-2", "tag-3"):
        mine = [e for e in events if e.tag_id == tag]
        assert [e.seq for e in mine] == [0, 1, 2, 3]
        assert [
            (b.sent_at - a.sent_at).total_seconds() for a, b in zip(mine, mine[1:], strict=False)
        ] == [10] * 3


def test_the_simulator_is_repeatable_so_a_rerun_can_be_compared() -> None:
    args: dict[str, Any] = {
        "tenant_id": "acme", "tags": 2, "beats": 2, "start": START,
        "interval_s": 5, "trace_id": "trc_sim_two",
    }  # fmt: skip
    first = [(e.tag_id, e.seq, e.event_id) for e in simulate(**args)]
    second = [(e.tag_id, e.seq, e.event_id) for e in simulate(**args)]
    assert first == second
    assert all(isinstance(event_id, UUID) for _, _, event_id in first)


def test_the_simulator_refuses_nonsense_sizes() -> None:
    for tags, beats in ((0, 1), (1, 0), (-1, 1), (1000, 1)):
        with pytest.raises(ValueError):
            simulate(
                tenant_id="acme", tags=tags, beats=beats, start=START, interval_s=1,
                trace_id="trc_x_bad",
            )  # fmt: skip


def test_the_command_publishes_every_event_and_reports_the_count(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeProducer()
    code = main(
        ["--tenant", "acme", "--tags", "2", "--beats", "3"], make=lambda _b: Publisher(fake)
    )
    assert code == 0
    assert len(fake.sent) == 6
    assert {m["topic"] for m in fake.sent} == {"heartbeats"}
    assert "6 heartbeats" in capsys.readouterr().out


def test_the_command_exits_nonzero_when_delivery_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeProducer(fail=RuntimeError("broker gone"))
    code = main(["--tags", "1", "--beats", "1"], make=lambda _b: Publisher(fake))
    assert code == 1
    assert "broker gone" in capsys.readouterr().err


@needs_just
def test_there_is_a_recipe_to_run_the_simulator() -> None:
    lines = recipe_lines("gateway-sim")
    assert any("labapi.gateway" in line for line in lines)
    assert not any(";" in line for line in lines)


def test_events_are_heartbeats() -> None:
    assert Heartbeat.model_fields["kind"].default == "heartbeat"


def test_the_simulator_can_raise_alarms_with_repeatable_ids() -> None:
    from labapi.events import Alarm
    from labapi.gateway import simulate_alarms

    args: dict[str, Any] = {
        "tenant_id": "acme", "count": 3, "start": START, "trace_id": "trc_sim_alarm",
    }  # fmt: skip
    first, second = simulate_alarms(**args), simulate_alarms(**args)
    assert len(first) == 3 and all(isinstance(a, Alarm) for a in first)
    assert [a.event_id for a in first] == [a.event_id for a in second]
    assert len({a.event_id for a in first}) == 3
    assert {a.severity for a in first} == {"critical"}
    with pytest.raises(ValueError):
        simulate_alarms(**(args | {"count": 0}))


def test_the_command_can_publish_alarms_to_their_own_topic() -> None:
    fake = FakeProducer()
    code = main(["--tags", "1", "--beats", "1", "--alarms", "2"], make=lambda _b: Publisher(fake))
    assert code == 0
    topics = sorted(m["topic"] for m in fake.sent)
    assert topics == ["alarms", "alarms", "heartbeats"]


@needs_just
def test_there_is_a_recipe_for_the_alarm_consumer_and_the_delivery_count() -> None:
    assert any(
        "labapi.consumer" in line and "--kind alarms" in line
        for line in recipe_lines("alarm-consumer")
    )
    count = " ".join(recipe_lines("delivery-count"))
    assert "alarm_deliveries" in count and ";" not in count


@needs_just
def test_there_is_a_recipe_for_the_notifier() -> None:
    assert any("labapi.notifier" in line for line in recipe_lines("notifier"))
