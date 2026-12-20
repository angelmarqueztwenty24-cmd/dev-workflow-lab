"""Kafka runs on the local cluster as code: a pinned operator, one broker, named topics.

The operator (Strimzi) is installed with Helm at an exact chart version, never "latest", so a
fresh clone gets the same thing today and in a year. The broker is KRaft (no ZooKeeper) and
sized for the 8 GiB Colima VM: one node that is both controller and broker.
"""

import re
import shutil
from pathlib import Path

import pytest
from labapi.testing import ROOT
from test_k8s_wiring import justfile, recipe_lines

KAFKA_DIR = ROOT / "infra" / "k8s" / "kafka"
VALUES = ROOT / "infra" / "k8s" / "strimzi-values.yaml"
CHART = "oci://quay.io/strimzi-helm/strimzi-kafka-operator"

needs_just = pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")


def docs(path: Path) -> list[str]:
    return [d for d in re.split(r"^---\s*$", path.read_text(), flags=re.MULTILINE) if d.strip()]


def kinds(path: Path) -> list[str]:
    return [m.group(1) for d in docs(path) if (m := re.search(r"^kind:\s*(\w+)", d, re.M))]


def test_every_manifest_uses_the_v1_strimzi_api() -> None:
    files = sorted(KAFKA_DIR.glob("*.yaml"))
    assert [f.name for f in files] == ["kafka.yaml", "topics.yaml"]
    for f in files:
        for d in docs(f):
            assert re.search(r"^apiVersion:\s*kafka\.strimzi\.io/v1\s*$", d, re.M), f.name


def test_the_cluster_is_one_kraft_node_that_is_controller_and_broker() -> None:
    kafka = (KAFKA_DIR / "kafka.yaml").read_text()
    assert kinds(KAFKA_DIR / "kafka.yaml") == ["KafkaNodePool", "Kafka"]
    code = "\n".join(line for line in kafka.splitlines() if not line.lstrip().startswith("#"))
    assert "zookeeper" not in code.lower()
    assert re.search(r"^  replicas:\s*1\s*$", kafka, re.M)
    assert re.search(r"-\s*controller", kafka) and re.search(r"-\s*broker", kafka)


def test_the_broker_has_a_memory_ceiling_that_fits_the_vm() -> None:
    kafka = (KAFKA_DIR / "kafka.yaml").read_text()
    limits = re.findall(r"limits:\s*\n\s+memory:\s*(\d+)Mi", kafka)
    assert limits, "the broker needs a memory limit"
    assert all(int(m) <= 1536 for m in limits)


def test_single_node_settings_do_not_wait_for_replicas_that_do_not_exist() -> None:
    kafka = (KAFKA_DIR / "kafka.yaml").read_text()
    for key in (
        "offsets.topic.replication.factor",
        "transaction.state.log.replication.factor",
        "default.replication.factor",
    ):
        assert re.search(rf"{re.escape(key)}:\s*1\b", kafka), key
    assert re.search(r"min\.insync\.replicas:\s*1\b", kafka)


def test_the_topics_exist_with_dead_letter_twins() -> None:
    path = KAFKA_DIR / "topics.yaml"
    text = path.read_text()
    names = re.findall(r"^  name:\s*(\S+)", text, re.M)
    assert names == ["heartbeats", "alarms", "heartbeats-dlq", "alarms-dlq"]
    assert set(kinds(path)) == {"KafkaTopic"}
    clusters = re.findall(r"strimzi\.io/cluster:\s*(\S+)", text)
    assert clusters == ["lab"] * 4
    assert re.search(r"^  name:\s*lab\s*$", (KAFKA_DIR / "kafka.yaml").read_text(), re.M)


def test_keys_that_must_stay_ordered_have_more_than_one_partition_and_dead_letters_one() -> None:
    text = (KAFKA_DIR / "topics.yaml").read_text()
    parts = [int(p) for p in re.findall(r"partitions:\s*(\d+)", text)]
    assert parts == [3, 3, 1, 1]
    assert re.findall(r"replicas:\s*(\d+)", text) == ["1"] * 4


@needs_just
def test_the_operator_install_is_pinned_and_context_pinned() -> None:
    line = " ".join(recipe_lines("kube-kafka-up")[0:1])
    assert "helm upgrade --install" in line
    assert CHART in line
    assert re.search(r"--version\s+1\.4\.0\b", line)
    assert "--kube-context kind-dwl" in line
    assert "--namespace kafka" in line
    assert "latest" not in line
    assert VALUES.exists()


@needs_just
def test_every_kafka_recipe_stays_in_the_kafka_namespace_and_cluster() -> None:
    for name in ("kube-kafka-up", "kube-kafka-status", "kube-kafka-down"):
        for line in recipe_lines(name):
            if "kubectl" in line:
                assert "--context kind-dwl" in line, line
                assert re.search(r"(-n|--namespace)\s+kafka\b", line), line
            if "helm" in line:
                assert "--kube-context kind-dwl" in line, line


@needs_just
def test_kafka_up_waits_for_the_cluster_to_be_ready() -> None:
    lines = recipe_lines("kube-kafka-up")
    assert any("wait" in line and "kafka/lab" in line and "Ready" in line for line in lines)


@needs_just
def test_kafka_up_needs_the_cluster_to_exist_first() -> None:
    assert "kube-status" in [
        d["recipe"] for d in justfile()["recipes"]["kube-kafka-up"]["dependencies"]
    ]


def test_real_broker_tests_run_on_request_and_never_in_ci() -> None:
    """`just test-integration` opts in. `just test` (and so `just ci`) must not need a broker."""
    lines = recipe_lines("test-integration")
    assert any(
        "LAB_INTEGRATION=1" in line and "test_kafka_integration.py" in line for line in lines
    )
    assert not any("LAB_INTEGRATION" in line for line in recipe_lines("test"))
    tests = (ROOT / "apps" / "api" / "tests" / "test_kafka_integration.py").read_text()
    assert 'os.environ.get("LAB_INTEGRATION") != "1"' in tests
