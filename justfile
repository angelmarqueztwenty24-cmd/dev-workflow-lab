# Show available recipes when you run bare `just`
default:
    @just --list

# Pin the container engine for every recipe (ADR 0006). Without this, `docker` goes wherever
# `docker context use` last pointed, and Colima changes that on its own when it starts.
# Override with LAB_DOCKER_CONTEXT=desktop-linux just db-up
export DOCKER_CONTEXT := env("LAB_DOCKER_CONTEXT", "colima")

compose := "docker compose -f infra/docker/compose.yaml"

# Install dependencies and git hooks
setup:
    pnpm install
    uv sync --all-packages
    lefthook install

# --- Lab 00: the JS demo ----------------------------------------------------

# Run the app, e.g. `just run Ada`
run name="world":
    node src/index.js {{name}}

# Format all files in place
fmt:
    pnpm exec biome check --write .
    pnpm exec prettier --write .
    uv run ruff format .

# Check formatting without changing files
fmt-check:
    pnpm exec biome check .
    pnpm exec prettier --check .
    uv run ruff format --check .

# --- Lab 01: database, API, contract, CLI -----------------------------------

# Check the container engine before starting anything (ADR 0006)
engine:
    uv run python -m labapi.engine before

# Start local Postgres (needs the pinned engine: colima start)
db-up: engine
    {{compose}} up -d --wait
    uv run python -m labapi.engine after

# psql inside the Postgres container, on the pinned engine: just psql -c "select count(*) from outbox_events"
# Positional arguments keep each argument whole (parentheses, quotes and spaces survive).
[positional-arguments]
psql *args:
    {{compose}} exec -T postgres psql -U postgres -d labdb "$@"

# Stop local Postgres (data is kept; add -v to wipe it)
db-down:
    {{compose}} down

# Apply SQL migrations as the admin role
migrate:
    uv run python -m labapi.db_admin migrate db/migrations

# Load the users matrix (alice, bob, carol, dave)
seed:
    uv run python -m labapi.db_admin seed db/seed/matrix.sql

# The users matrix plus one demo trace (trc_demo_one) so the Activity page has a timeline
seed-demo: seed
    uv run python -m labapi.db_admin apply db/seed/demo-trace.sql

# Show the ports this repo owns and whether anything is listening on them
ports:
    @grep -v '^#' infra/ports.env
    @echo "listening in 47100-47199:"
    @lsof -nP -iTCP:47100-47199 -sTCP:LISTEN || echo "  (nothing)"

# --- Lab 06: local Kubernetes (kind inside Colima) ------------------------------
#
# The cluster is called `dwl` and every command names it. Do not use bare `kubectl` for this
# repo: your current context may point at another project's cluster (ADR 0010).

# This repo's own kubeconfig. `kind create cluster` would otherwise rewrite ~/.kube/config and
# make `dwl` the current context for every other project on the machine.
export KUBECONFIG := justfile_directory() / ".kube" / "config"

# Check the Colima VM can run two Kubernetes clusters side by side (inotify limit)
kube-prereqs:
    uv run python -m labapi.kube

# Create the local cluster (one control plane, one worker) and wait until it is ready
kube-up: engine kube-prereqs
    mkdir -p .kube
    kind create cluster --name dwl --config infra/k8s/kind-config.yaml
    kubectl --context kind-dwl wait --for=condition=Ready nodes --all --timeout=180s

# Build the worker image (one image, the command picks the worker)
image-build: engine
    docker build -t dwl-labapi:dev .

# Copy the worker image into this repo's cluster `dwl` (kind has no registry to pull from)
kube-load-image: image-build
    kind load docker-image dwl-labapi:dev --name dwl

# Let pods reach Postgres as lab-postgres:5432 (Postgres stays loopback-only on the host)
kube-db-link:
    scripts/kube-db-link.sh

# Prove a pod in the cluster can log in to Postgres (a throwaway pod, deleted afterwards)
kube-db-check: kube-load-image
    kubectl --context kind-dwl run db-check --rm -i --restart=Never --image=dwl-labapi:dev --image-pull-policy=Never --env=LAB_DATABASE_ADMIN_URL=postgresql://postgres:postgres@lab-postgres:5432/labdb --command -- python -c "print(__import__('psycopg').connect(__import__('os').environ['LAB_DATABASE_ADMIN_URL']).execute('select count(*) from heartbeat_events').fetchone())"

# Run the storage consumer in the cluster (needs kube-kafka-up and db-up)
kube-workers-up: kube-db-link kube-load-image
    kubectl --context kind-dwl apply -f infra/k8s/workers/
    kubectl --context kind-dwl -n workers rollout restart deployment/storage-consumer
    kubectl --context kind-dwl -n workers rollout status deployment/storage-consumer --timeout=120s

# Show the worker pods
kube-workers-status:
    kubectl --context kind-dwl -n workers get deployments,pods -o wide

# Stop the in-cluster workers
kube-workers-down:
    kubectl --context kind-dwl delete -f infra/k8s/workers/ --ignore-not-found

# Install KEDA (pinned chart) and scale the storage consumer on Kafka lag
kube-keda-up:
    helm upgrade --install keda keda --repo https://kedacore.github.io/charts --version 2.21.0 --kube-context kind-dwl --namespace keda --create-namespace --values infra/k8s/keda-values.yaml --wait --timeout 5m
    kubectl --context kind-dwl apply -f infra/k8s/autoscaling/

# Show the scaler and the worker pods
kube-keda-status:
    kubectl --context kind-dwl -n workers get scaledobject,hpa,pods

# Remove the scaler and KEDA (the worker Deployment stays at its current size)
kube-keda-down:
    kubectl --context kind-dwl delete -f infra/k8s/autoscaling/ --ignore-not-found
    helm uninstall keda --kube-context kind-dwl --namespace keda

# Drill: hold the consumer at 0 replicas so a burst builds up as lag
kube-scaler-pause:
    kubectl --context kind-dwl -n workers annotate scaledobject/storage-consumer autoscaling.keda.sh/paused-replicas=0 --overwrite

# Drill: let KEDA scale again
kube-scaler-resume:
    kubectl --context kind-dwl -n workers annotate scaledobject/storage-consumer autoscaling.keda.sh/paused-replicas-

# How far behind is the storage group? (LAG per partition, asked of the broker itself)
kube-lag:
    kubectl --context kind-dwl -n kafka exec lab-dual-role-0 -- /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group storage

# Delete this repo's cluster (only `dwl`, never anything else)
kube-down:
    kind delete cluster --name dwl

# Show the nodes of this repo's cluster
kube-status:
    kubectl --context kind-dwl get nodes -o wide

# Install the Strimzi operator (pinned chart), then the one-node KRaft Kafka and its topics
kube-kafka-up: kube-status
    helm upgrade --install strimzi oci://quay.io/strimzi-helm/strimzi-kafka-operator --version 1.4.0 --kube-context kind-dwl --namespace kafka --create-namespace --values infra/k8s/strimzi-values.yaml --wait --timeout 5m
    kubectl --context kind-dwl -n kafka apply -f infra/k8s/kafka/
    kubectl --context kind-dwl -n kafka wait kafka/lab --for=condition=Ready --timeout=600s

# Show the operator, Kafka, topics and pods
kube-kafka-status:
    kubectl --context kind-dwl -n kafka get kafka,kafkanodepool,kafkatopic,pods

# Remove Kafka and the operator (the cluster itself stays)
kube-kafka-down:
    kubectl --context kind-dwl -n kafka delete -f infra/k8s/kafka/ --ignore-not-found
    helm uninstall strimzi --kube-context kind-dwl --namespace kafka

# Send simulated gateway heartbeats into Kafka (needs `just kube-kafka-up`)
gateway-sim:
    uv run python -m labapi.gateway --tenant acme --tags 3 --beats 5

# 60000 heartbeats from 12 tags (three tags only reach two partitions, twelve reach all three).
# --interval 0 stamps them all "now", so they do not look like beats from the future.
gateway-burst:
    uv run python -m labapi.gateway --tenant acme --tags 12 --beats 5000 --interval 0

# Run the storage consumer: Kafka heartbeats into Postgres (Ctrl-C stops it after the batch)
storage-consumer:
    uv run python -m labapi.consumer

# Count the stored heartbeats and show duplicates (there must be none)
heartbeat-count:
    {{compose}} exec -T postgres psql -U postgres -d labdb -c "select count(*) as rows, count(distinct event_id) as distinct_ids from heartbeat_events"

# Run the alarm consumer: Kafka alarms into pending deliveries, one per channel
alarm-consumer:
    uv run python -m labapi.consumer --kind alarms

# Show the delivery rows per channel and status
delivery-count:
    {{compose}} exec -T postgres psql -U postgres -d labdb -c "select channel, status, count(*) as n, count(distinct alarm_id) as alarms from alarm_deliveries group by channel, status order by channel"

# Run the channel workers (sms, email, push) against simulated providers
# Try: just notifier --fail sms=1.0   (sms breaker opens, email and push carry on)
notifier *args: flag-init
    LAB_FLAGS_FILE=.lab/flags.json uv run python -m labapi.notifier {{args}}

# Put one channel's failed deliveries back in the queue (after its provider is fixed)
# Example: just delivery-requeue sms
delivery-requeue channel:
    uv run python -m labapi.notifier --requeue {{channel}}

# Create the kill-switch file (everything on) if it is missing. State lives in .lab/, not in git.
flag-init:
    uv run python -m labapi.flagfile init > /dev/null

# Show the kill switches: channel.sms.enabled, channel.email.enabled, channel.push.enabled, monitor.enabled
flag-list: flag-init
    uv run python -m labapi.flagfile list

# Flip one: just flag-set channel.sms.enabled off   (running workers notice within about 5 s)
flag-set key state: flag-init
    uv run python -m labapi.flagfile set {{key}} {{state}}

# Raise an alarm for each tag that stopped sending heartbeats (needs Kafka and Postgres up)
# Example: just monitor --silence 30 --interval 10
monitor *args: flag-init
    LAB_FLAGS_FILE=.lab/flags.json uv run python -m labapi.monitor {{args}}

# --- Lab 02: identity provider ------------------------------------------------

# Start Keycloak with the lab realm (heavy: a JVM; first start downloads the image)
idp-up: engine
    {{compose}} --profile idp up -d idp
    bash scripts/wait-for-idp.sh

# Note: the fix for "network ... not found" (a container made before the compose network was
# recreated still points at the old one). It touches nothing but the `idp` container.

# Recreate the identity provider container (fixes a stale network, keeps Postgres untouched)
idp-reset: idp-down idp-up

# Stop and remove the identity provider container
idp-down:
    {{compose}} --profile idp rm -sf idp

# Print an access token for a lab user: export LAB_TOKEN=$(just token alice)
token user:
    @bash scripts/get-token.sh {{user}}

# Run the API with auto-reload
api-dev:
    uv run uvicorn labapi.main:app --reload --port 47101

# Regenerate packages/contracts/openapi.json from the code
contract:
    uv run python -m labapi.contract > packages/contracts/openapi.json.tmp
    mv packages/contracts/openapi.json.tmp packages/contracts/openapi.json

# Regenerate the CLI's API client from the contract
gen-client:
    uv run openapi-python-client generate --path packages/contracts/openapi.json --config packages/contracts/client-gen.yaml --output-path packages/cli/src/labcli/_client --overwrite --meta none

# Auto-fix Python lint problems
py-fix:
    uv run ruff format .
    uv run ruff check --fix .

# Lint and type-check Python
py-check:
    uv run ruff check .
    uv run mypy

# --- Lab 03: events and warehouse ---------------------------------------------

# Deliver pending outbox events to the local DuckDB warehouse (.lab/warehouse.duckdb)
warehouse-sync:
    uv run python -m labwh sync

# What may this user see in the warehouse? e.g. `just warehouse-report alice`
warehouse-report user:
    uv run python -m labwh report --user {{user}}

# Delete the warehouse file and rebuild it by replaying every event from the outbox
warehouse-rebuild:
    rm -f .lab/warehouse.duckdb .lab/warehouse.duckdb.wal
    uv run python -m labwh sync --replay

# --- Everything --------------------------------------------------------------

# Run all tests (Python tests need Postgres: just db-up)
test:
    node --test src
    pnpm -r --if-present test
    uv run pytest

# Real-broker tests against the local Kafka (needs `just kube-kafka-up` and `just db-up`)
test-integration:
    LAB_INTEGRATION=1 uv run pytest apps/api/tests/test_kafka_integration.py -v

# Type-check the TypeScript packages
ts-check:
    pnpm -r --if-present typecheck

# Regenerate the TypeScript types from the OpenAPI contract
gen-ts:
    pnpm --filter @lab/contracts generate

# Everything CI runs
ci: fmt-check py-check ts-check test

# Run the backend for frontend on 127.0.0.1:47104 (needs `just idp-up` and `just api-dev`)
bff-dev:
    pnpm --filter @lab/bff dev

# The browser app on http://127.0.0.1:47105 (needs `just bff-dev`; see docs/labs/05-web-ui.md)
ui-dev:
    pnpm --filter @lab/web dev

# Type-check and build the browser app into apps/web/dist
ui-build:
    pnpm --filter @lab/web build

# Browser tests against a fake BFF, no Docker needed (once: pnpm --filter @lab/web exec playwright install chromium)
ui-e2e:
    pnpm --filter @lab/web e2e
