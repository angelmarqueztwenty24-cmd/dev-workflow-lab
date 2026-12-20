"""KEDA scales the storage consumer on Kafka lag, and never past the number of partitions.

The ceiling matters: in one consumer group a partition is read by one member at a time, so a
fourth replica on a three-partition topic would sit idle and cost memory. The test reads the
topic's partition count from topics.yaml, so changing one without the other fails here.
"""

import re

from labapi.testing import ROOT
from test_k8s_wiring import recipe_lines

DIR = ROOT / "infra" / "k8s" / "autoscaling"
SCALER = DIR / "storage-consumer.yaml"
VALUES = ROOT / "infra" / "k8s" / "keda-values.yaml"
TOPICS = (ROOT / "infra" / "k8s" / "kafka" / "topics.yaml").read_text()


def scaler() -> str:
    return SCALER.read_text()


def partitions_of(topic: str) -> int:
    for doc in re.split(r"^---\s*$", TOPICS, flags=re.M):
        if re.search(rf"^  name: {topic}$", doc, re.M):
            match = re.search(r"^  partitions: (\d+)$", doc, re.M)
            assert match
            return int(match.group(1))
    raise AssertionError(f"topic {topic} not found")


def test_the_ceiling_equals_the_partition_count() -> None:
    match = re.search(r"^  maxReplicaCount: (\d+)$", scaler(), re.M)
    assert match
    assert int(match.group(1)) == partitions_of("heartbeats")


def test_one_replica_always_stays_up() -> None:
    assert re.search(r"^  minReplicaCount: 1$", scaler(), re.M)


def test_it_scales_the_storage_deployment_in_the_workers_namespace() -> None:
    body = scaler()
    assert "namespace: workers" in body
    assert re.search(r"scaleTargetRef:\s*\n\s+name: storage-consumer\b", body)


def test_the_trigger_reads_the_lag_of_the_consumers_own_group() -> None:
    body = scaler()
    assert "type: kafka" in body
    assert "topic: heartbeats" in body
    assert "consumerGroup: storage" in body  # the group `labapi.consumer` uses by default
    assert "bootstrapServers: lab-kafka-bootstrap.kafka.svc:9092" in body
    assert re.search(r'lagThreshold: "\d+"', body)


def test_scaling_down_waits_so_replicas_do_not_flap() -> None:
    assert re.search(r"scaleDown:\s*\n(\s+#.*\n)*\s+stabilizationWindowSeconds: \d+", scaler())


def test_keda_itself_is_small_enough_for_the_vm() -> None:
    body = VALUES.read_text()
    assert len(re.findall(r"^\s+memory: \d+Mi$", body, re.M)) >= 6  # 3 components x req + limit


def test_keda_is_installed_from_a_pinned_chart_then_the_scaler_is_applied() -> None:
    lines = recipe_lines("kube-keda-up")
    helm = next(i for i, line in enumerate(lines) if "helm upgrade --install keda" in line)
    apply = next(i for i, line in enumerate(lines) if "apply -f infra/k8s/autoscaling/" in line)
    assert helm < apply, "the CRDs come with the chart, so it must be installed first"
    assert re.search(r"--version \d+\.\d+\.\d+", lines[helm])
    # The chart repo, not ghcr.io: an old `docker login ghcr.io` token makes ghcr answer 403.
    assert "--repo https://kedacore.github.io/charts" in lines[helm]
    assert "--kube-context kind-dwl" in lines[helm]
    assert "--values infra/k8s/keda-values.yaml" in lines[helm]


def test_pause_resume_and_lag_recipes_exist_for_the_drill() -> None:
    assert "paused-replicas=0" in "\n".join(recipe_lines("kube-scaler-pause"))
    assert "paused-replicas-" in "\n".join(recipe_lines("kube-scaler-resume"))
    lag = "\n".join(recipe_lines("kube-lag"))
    assert "kafka-consumer-groups.sh" in lag and "--group storage" in lag


def test_the_burst_spreads_over_every_partition() -> None:
    """Keys are tenant:tag. Three tags hash onto two partitions, so the burst uses 12."""
    burst = "\n".join(recipe_lines("gateway-burst"))
    assert "--tags 12" in burst
    assert "--interval 0" in burst  # otherwise later beats are stamped minutes in the future
