#!/usr/bin/env bash
# Let pods in the `dwl` cluster reach this repo's Postgres, by name: lab-postgres:5432.
#
# Postgres stays on 127.0.0.1 for your host. This also attaches the same container to kind's
# private Docker network, under the alias `lab-postgres`. Nothing outside that network, and
# nothing on your LAN, gains access. Safe to run again. Run it after `just kube-up` and
# `just db-up`, and again if the Postgres container is ever recreated.
set -euo pipefail

compose=(docker compose -f infra/docker/compose.yaml)
container="$("${compose[@]}" ps -q postgres)"
if [[ -z "$container" ]]; then
  echo "Postgres is not running. Start it with: just db-up" >&2
  exit 1
fi
if ! docker network inspect kind >/dev/null 2>&1; then
  echo "kind's Docker network does not exist yet. Create the cluster with: just kube-up" >&2
  exit 1
fi

if docker inspect -f '{{json .NetworkSettings.Networks}}' "$container" | grep -q '"kind"'; then
  echo "already linked: lab-postgres:5432 on the kind network"
  exit 0
fi
docker network connect --alias lab-postgres kind "$container"
echo "linked: pods can now reach lab-postgres:5432"
