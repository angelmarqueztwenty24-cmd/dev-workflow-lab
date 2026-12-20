# 0010: a small kind cluster named `dwl`, and Kafka as the durable log

Status: Accepted (Lab 06, first part)

## Context

Lab 06 builds a durable fan-out pipeline: events enter a log, and independent consumer groups store them, raise alarms and watch for silence. It needs a Kafka-compatible log and somewhere to run it that behaves like a real cluster. The author's machine runs Colima with 4 CPUs and 8 GiB, shared with this repo's Postgres and Keycloak, and it already has a kind cluster named `lab` from another project, with `kubectl`'s current context pointing at it.

## Decisions

**1. The cluster is named `dwl`, and every command names it.** A bare `kubectl apply` goes to whatever context is current, which today is the other project's cluster. All `kind`, `kubectl` and (later) `helm` lines in the `justfile` pass `--name dwl`, `--context kind-dwl` or `--kube-context kind-dwl`, and a test fails when one does not. `kube-up` runs the container-engine guard from ADR 0006 first. This is the same idea as the engine pin: do not trust ambient state.

**2. One control plane, one worker.** Each kind node is a container with its own overhead. Three nodes plus Kafka plus Postgres and Keycloak would not fit comfortably in 8 GiB, and a second worker teaches nothing the first does not. The config says how to grow (raise the VM first). Pod anti-affinity and node failure drills can wait for a bigger machine.

**3. The config lives in this repo.** `infra/k8s/kind-config.yaml` is the source of truth, and its one published port (NodePort 30080 to `127.0.0.1:47180`) is registered in `infra/ports.env` like every other port.

**4. Kafka in KRaft mode, run by the Strimzi operator, is the main path.** KRaft removes ZooKeeper, one fewer thing to run. Strimzi is the common Kubernetes-native way to run Kafka and works with plain Helm and custom resources. Redpanda is a single-binary, Kafka-compatible broker that is lighter on a laptop; because both speak the Kafka protocol, client code does not change, so Redpanda stays a named, tested-in-your-head alternative and not a second path to maintain.

**5. The Python client is `confluent-kafka`.** It exposes the settings the lab is about: an idempotent producer, `acks=all`, manual offset commits after the database commit. The `aiokafka` client in the reference project hides some of them.

## Consequences

- Nothing in this repo may call `kubectl` without a context. The test makes that mechanical.
- The old `lab` cluster is untouched, and so is `~/.kube/config`: this repo uses its own kubeconfig at `.kube/config` (git-ignored), because `kind create cluster` would otherwise make `dwl` the current context for every other project. Both clusters can run side by side (about 1.2 GiB for `lab`, 3 to 3.5 GiB expected for `dwl` with Kafka).
- A cluster plus Kafka is the heaviest thing this repo runs. `just kube-down` removes only `dwl`.

## Alternatives considered

- **minikube, k3d, MicroK8s:** all fine. kind matches how most CI systems run Kubernetes and the author already uses it.
- **Kafka in Compose, no Kubernetes:** simpler, and a good fit for a pure Kafka lesson. It would skip what Lab 06 is also for: operators, autoscaling on lag (KEDA) and manifests that move to a cloud cluster unchanged.
- **Redpanda as the main path:** easier on memory; Strimzi was chosen because it teaches the operator pattern and the Kafka configuration names the rest of the world uses.

## A failure seen in the first live run

With the old `lab` cluster already running, `just kube-up` created the control plane and then waited four minutes for the worker's kubelet, which never became healthy, and `kind` deleted both nodes. The cause was the Colima VM's `fs.inotify.max_user_instances`, 128 by default, which two clusters exhaust. Raising it to 1024 fixed it, and the second attempt took 37 seconds.

`just kube-up` now runs `just kube-prereqs` first (`labapi.kube`), which reads the limit from the VM and, below 512, stops with the exact command to run. To keep the setting across VM restarts, add to the Colima configuration (`colima start --edit`) a `provision` entry that runs `sysctl -w fs.inotify.max_user_instances=1024` in system mode. Editing that global file also protects other projects on the same VM, so it is the author's choice, not something this repo does for them.

## Addendum: reaching Kafka from the host

Python on the host needs a listener that advertises an address the host can reach. A client
connects to the bootstrap address, then to the address the broker advertises, so
`kubectl port-forward` does not work (the broker advertises an in-cluster name). Decision: a
second `nodeport` listener on the broker, advertising `127.0.0.1:47181`, with kind mapping
host 47181 to NodePort 30081 on loopback only. The port is registered in `infra/ports.env`
(`LAB_PORT_KAFKA`) and three tests fail if the registry, the kind config and the listener
disagree. The listener has no TLS and no authentication: it exists only on the loopback
interface of a development laptop. Anything shared would need TLS and SASL first.

Alternative not taken: run the gateway and consumers as pods. It needs no extra port, but
every code change would need an image build and a load into the cluster, which slows a
hands-on lab. It becomes the right choice when the services are deployed rather than developed.
