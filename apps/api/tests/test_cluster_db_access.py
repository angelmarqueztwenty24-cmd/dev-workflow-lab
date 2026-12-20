"""Pods reach Postgres without opening it to the network.

Postgres stays bound to 127.0.0.1 on the host. For the cluster, the Postgres container is also
attached to kind's own Docker network under the name `lab-postgres`, so a pod connects to
`lab-postgres:5432` and nothing else changes. Only containers on that private network can see it.
"""

import os
import re

from labapi.testing import ROOT
from test_k8s_wiring import recipe_lines

SCRIPT = ROOT / "scripts" / "kube-db-link.sh"


def test_the_link_script_attaches_postgres_to_kinds_network_under_a_fixed_name() -> None:
    text = SCRIPT.read_text()
    assert text.startswith("#!/usr/bin/env bash")
    assert "set -euo pipefail" in text
    assert re.search(r"docker network connect --alias lab-postgres kind\b", text)
    assert os.access(SCRIPT, os.X_OK)


def test_linking_twice_is_safe() -> None:
    assert "already" in SCRIPT.read_text()


def test_the_compose_file_still_binds_postgres_to_loopback_only() -> None:
    compose = (ROOT / "infra" / "docker" / "compose.yaml").read_text()
    assert '"127.0.0.1:${LAB_PG_PORT:-47102}:5432"' in compose


def test_the_recipes_link_and_check_from_inside_the_cluster() -> None:
    assert any("scripts/kube-db-link.sh" in line for line in recipe_lines("kube-db-link"))
    check = recipe_lines("kube-db-check")
    joined = "\n".join(check)
    assert "--context kind-dwl" in joined
    assert "--image=dwl-labapi:dev" in joined
    assert "--image-pull-policy=Never" in joined
    assert "lab-postgres:5432" in joined
    assert "--rm" in joined and "--restart=Never" in joined
