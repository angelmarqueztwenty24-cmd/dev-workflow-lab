"""The storage consumer runs in the cluster as a locked-down Deployment.

Read from the manifest, no cluster needed. The rules: the worker namespace is its own, the image
is the one `just kube-load-image` loads (never pulled), the pod cannot write to its own disk or
gain privileges, memory is capped for the 8 GiB VM, and Kafka is reached by its in-cluster name
(not the host door, which only works from your Mac).
"""

import re

from labapi.testing import ROOT
from test_k8s_wiring import recipe_lines

WORKERS = ROOT / "infra" / "k8s" / "workers"
DEPLOYMENT = WORKERS / "storage-consumer.yaml"


def text() -> str:
    return DEPLOYMENT.read_text()


def test_the_workers_folder_holds_a_namespace_and_the_storage_consumer() -> None:
    assert sorted(f.name for f in WORKERS.glob("*.yaml")) == [
        "namespace.yaml",
        "storage-consumer.yaml",
    ]
    assert "name: workers" in (WORKERS / "namespace.yaml").read_text()


def test_one_replica_in_the_workers_namespace() -> None:
    assert "namespace: workers" in text()
    assert re.search(r"^\s*replicas: 1$", text(), re.M)


def test_the_image_comes_from_kind_load_and_is_never_pulled() -> None:
    assert "image: dwl-labapi:dev" in text()
    assert "imagePullPolicy: Never" in text()


def test_kafka_is_reached_by_its_in_cluster_name() -> None:
    assert "lab-kafka-bootstrap.kafka.svc:9092" in text()
    assert "47181" not in text()


def test_postgres_is_reached_over_the_kind_network_alias() -> None:
    assert "@lab-postgres:5432/labdb" in text()


def test_the_pod_is_locked_down() -> None:
    body = text()
    assert "runAsNonRoot: true" in body
    assert "readOnlyRootFilesystem: true" in body
    assert "allowPrivilegeEscalation: false" in body
    assert "drop: [ALL]" in body


def test_memory_is_requested_and_capped() -> None:
    body = text()
    assert re.search(r"requests:\s*\n\s+cpu: \S+\s*\n\s+memory: \d+Mi", body)
    assert re.search(r"limits:\s*\n\s+memory: \d+Mi", body)


def test_the_worker_recipes_pin_the_cluster_and_the_namespace() -> None:
    up = "\n".join(recipe_lines("kube-workers-up"))
    assert "kubectl --context kind-dwl apply -f infra/k8s/workers/" in up
    assert "rollout status" in up
    for name in ("kube-workers-status", "kube-workers-down"):
        assert "--context kind-dwl" in "\n".join(recipe_lines(name))
