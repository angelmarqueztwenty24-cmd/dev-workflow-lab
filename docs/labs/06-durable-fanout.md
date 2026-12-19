# Lab 06: a durable log in the middle (Kafka on Kubernetes)

**Goal.** Take events that must not be lost (sensor heartbeats and alarms are the use case) and put a durable log between the thing that sends them and everything that reacts to them. Then prove it: stop the database, keep sending, start it again, and the counts match with no duplicates.

**The use case: sensors.** A gateway sends a heartbeat for each tag ("this sensor is alive") and raises an alarm when something is wrong. Three things must happen, independently: store every heartbeat, tell a person about every alarm (once, on the right channel), and notice when a heartbeat _stops_. The same shape fits any stream of events. Sensors are the example, not the limit.

**The metaphor, extended: a coat check.** In Lab 05 the BFF was the counter. Now there is a **cloakroom behind the counter** (Kafka). A coat (an event) goes on a **hook** (its key: tenant + tag), on a **rack** (a topic). It has a **numbered ticket** (`event_id`). Several clerks work the same racks (consumer groups), each with their own **bookmark** (offset). A clerk moves the bookmark only after the coat is safely stored. Coats nobody can handle go to **lost and found** (the dead-letter topic), so one odd coat never blocks the rack.

```
 gateway ──▶ Publisher ──▶ Kafka (KRaft, on kind "dwl", inside Colima)
 (simulator)  acks=all      ├─ heartbeats  ──▶ storage group   ──▶ Postgres (ON CONFLICT DO NOTHING)
              idempotent    ├─ alarms      ──▶ notifier group  ──▶ delivery table ──▶ channel workers
                            ├─ *-dlq       ◀── anything that cannot be processed
                            └─ monitor group: silence for N seconds becomes an alarm
```

Short answers to remember: _commit the offset after the write_, _the ticket number makes a retry harmless_, _same hook, same order_, _one bad coat goes to lost and found_.

## Where this stands

Decision record: `docs/adr/0010-local-kubernetes-and-the-durable-log.md`. The branch is red/green pairs. Walk them with `git switch --detach <sha>` and come back with `git switch feat/lab-06-durable-fanout`. Green totals are the Python tests that `just ci` ran at that commit.

| Step | What                                                                                           | Red       | Green     | Python tests |
| ---- | ---------------------------------------------------------------------------------------------- | --------- | --------- | ------------ |
| 1    | kind config in the repo, cluster `dwl`, every command pins its cluster                         | `3e66394` | `2382754` |              |
| 2    | the repo's own kubeconfig, so `~/.kube/config` is never rewritten                              | `4c5221d` | `a530b2d` |              |
| 3    | VM guard: `fs.inotify.max_user_instances` (a real failure, see ADR 0010)                       | `1c214d3` | `85d711a` | 225          |
| 4    | Strimzi operator (Helm, pinned 1.4.0) and a one-node KRaft Kafka with four topics              | `161c3a6` | `beacf0b` | 235          |
| 5    | event model (`event_id`, `trace_id`, tenant+tag key) and a publisher that never fails silently | `ded4d8b` | `b92592c` | 256          |
| 6    | Kafka on `127.0.0.1:47181` for the host, and a gateway simulator                               | `2a96a35` | `187f094` | 268          |

**Why step 6 exists.** A Kafka client connects to a bootstrap address, then reconnects to whatever address the broker _advertises_. `kubectl port-forward` cannot help, because the broker advertises a name only the cluster can resolve. So three files name the same door and a test fails if they drift: `infra/ports.env` (`LAB_PORT_KAFKA=47181`), `infra/k8s/kind-config.yaml` (host 47181 to NodePort 30081) and `infra/k8s/kafka/kafka.yaml` (the broker advertises `127.0.0.1:47181`). Changing a port mapping needs a new cluster: `just kube-down` then `just kube-up`.

Your other kind cluster (`lab`) and your global kubeconfig are never touched: every command here says `--context kind-dwl` or `--name dwl`, and `just` exports its own `KUBECONFIG=.kube/config`.

### Commands so far

```sh
just kube-prereqs        # the Colima VM limit is high enough
just kube-up             # cluster dwl: one control plane, one worker
just kube-kafka-up       # operator, Kafka, topics (a few minutes the first time)
just kube-kafka-status
just gateway-sim         # 3 tags x 5 beats = 15 heartbeats into Kafka
just kube-kafka-down     # remove Kafka, keep the cluster
just kube-down           # delete the cluster dwl (only dwl)
```

To run `kubectl` by hand against this cluster: `KUBECONFIG=.kube/config kubectl --context kind-dwl ...`.

## Tomorrow: the clerk who stores (steps 7 and 8)

The core of the lab, and the part worth the most time. Lean on purpose: one consumer, one table, one drill.

**Step 7: the storage consumer.**

- Migration `0005_heartbeats.sql`: `heartbeat_events` with `event_id uuid PRIMARY KEY`, so storing the same event twice is a no-op (`INSERT ... ON CONFLICT (event_id) DO NOTHING`). Written by the admin role like the warehouse worker; `app_user` gets no privilege, same reasoning as `outbox_events`.
- `labapi.consumer`: poll a batch, decode, write the whole batch in one transaction, **then** commit the offsets. A message that fails to decode goes to `heartbeats-dlq` and is committed, so the rack keeps moving.
- Tested with a fake consumer first (same style as `FakeProducer`), including: crash between write and commit means the batch is processed again and the table still has one row per `event_id`.

**Step 8: the drill.** Stop Postgres, keep running `just gateway-sim`, start Postgres, watch the consumer catch up. Then compare counts and prove there are no duplicates with one query. This is the proof the whole lab is for.

**Before you start tomorrow**

```sh
git switch feat/lab-06-durable-fanout
git pull
just kube-prereqs
just kube-kafka-status   # Kafka should be Ready (if the Mac slept, give it a minute)
just db-up
just migrate
```

If `kube-kafka-status` says the cluster is gone (Colima was restarted), run `just kube-up` then `just kube-kafka-up`.

**What to read first (10 minutes, optional).** Why the offset is committed after the write, and what "at-least-once" means: the consumer-group and delivery-semantics pages in the Kafka documentation. Nothing to install.

## After that, in this order (unchanged from the plan)

| Step | What                                                                                                         |
| ---- | ------------------------------------------------------------------------------------------------------------ |
| 9    | alarms: a delivery table keyed by `alarm_id + channel`, so a retry never sends twice                         |
| 10   | per-channel workers: `aiolimiter`, a timeout and a circuit breaker, so one slow channel never blocks another |
| 11   | heartbeat monitor: silence longer than N seconds becomes an alarm                                            |
| 12   | KEDA scaling on consumer lag (never more replicas than partitions), and a Testcontainers Kafka test          |

Capacity rule used for sizing (Little's law): in-flight work = arrival rate x time per item. It tells you how many partitions and workers a given load needs before you pay for them.

Stretch, only if it earns its place: MQTT between the sensors and the gateway (QoS 0/1/2 are MQTT delivery levels), and Redpanda as a lighter Kafka-compatible broker. Neither is on the main path.

## Troubleshooting

- **`kind create cluster` fails with "kubelet is not healthy" after 4 minutes.** The Colima VM's `fs.inotify.max_user_instances` is too low for two clusters. `just kube-prereqs` checks it; ADR 0010 has the permanent fix (a `provision:` entry in `colima start --edit`).
- **`just kube-kafka-status` says the server has no resource type `kafka`.** The operator is not installed yet. Run `just kube-kafka-up`.
- **`kubectl --context kind-dwl ...` says the context does not exist.** You ran it outside `just`, so it read `~/.kube/config`. Prefix it with `KUBECONFIG=.kube/config`.
- **`gateway-sim` hangs or reports a delivery error.** The advertised address and the kind port mapping disagree. Run `just ports` and compare with `infra/k8s/kind-config.yaml` and `infra/k8s/kafka/kafka.yaml`. The tests in `test_kafka_external.py` exist to catch this.
