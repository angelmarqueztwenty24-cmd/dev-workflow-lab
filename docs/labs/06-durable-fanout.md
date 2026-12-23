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
| 7    | the storage consumer: store, then commit; retry a down database; dead-letter bad messages      | `c60a5d8` | `d105768` | 292          |
| 8    | the drill, run live: replay and stop-Postgres (results below)                                  |           | `760fb1b` | 292          |
| 9    | alarms: one pending delivery per channel, keyed by alarm and channel                           | `892672d` | `c35d636` | 307          |
| 10   | channel workers: rate limit, timeout, circuit breaker, leased claims                           | `da56618` | `f1e5a74` | 338          |
| 11   | heartbeat monitor: silence becomes one alarm per outage                                        | `044572e` | `0555121` | 358          |
| 12a  | real-broker tests (`just test-integration`), skipped in `just ci`                              | `82e08d3` | `82e08d3` | 358          |
| 12b  | worker image, pods reach Postgres, storage consumer Deployment, KEDA on consumer lag           | `801eece` | `28fd621` | 386          |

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

## Step 7: the clerk who stores

**Why this order matters.** The bookmark (Kafka offset) says "everything before this is done". Move it before the coat is stored and a crash loses the coat. Move it after and a crash only means the coat is stored twice, which the ticket number (`event_id`, the primary key) turns into a no-op. That is at-least-once delivery plus an idempotent write.

**The batch, in the only safe order** (`apps/api/src/labapi/consumer.py`, `StorageConsumer.run_once`):

1. `consume` up to 100 messages. A broker error is raised, never skipped.
2. Decode each one. A message that is not a valid event, or is an alarm on the heartbeat rack, goes to **lost and found** (`heartbeats-dlq`) as a JSON envelope: reason, original topic, partition, offset and the original bytes in base64. The broker must confirm those before step 4.
3. Store the valid ones with one statement: `INSERT ... SELECT unnest(...) ON CONFLICT (event_id) DO NOTHING`. While Postgres is unreachable, retry with doubling waits (0.5 s, 1 s, 2 s, ... capped at 30 s; eight retries is about 90 seconds). After the limit it raises, the command exits, and nothing is committed: restarting it picks up from the old bookmark.
4. Commit the bookmark, waiting for the broker's answer: one past the highest offset of each partition.

| Piece                                            | What it is                                                                        |
| ------------------------------------------------ | --------------------------------------------------------------------------------- |
| `StorageConsumer`                                | the batch loop; takes its Kafka client, store and dead-letter sender as arguments |
| `KafkaConsumerLike`, `StoreLike`, `RawPublisher` | small interfaces (Protocols), so tests use fakes and no broker                    |
| `HeartbeatStore`                                 | the only code that knows SQL                                                      |
| `_next_offsets`                                  | a dict of `(topic, partition)` to the highest offset seen: O(B) for B messages    |
| `BatchResult`                                    | a frozen dataclass: stored, duplicates, dead-lettered, messages                   |

**Cost.** Per batch of B messages: O(B) time and space to decode and group, one SQL statement, one commit. The `event_id` primary key makes the duplicate check O(log N) per row. Retrying holds the batch in memory and stops polling, so it must stay under Kafka's `max.poll.interval.ms` (5 minutes by default) or the group removes the consumer. Fine for this drill, and a real deployment would pause the partitions instead.

**The tests** (`test_consumer.py`, `test_heartbeat_store_sql.py`): fakes write into one shared call log, so the tests assert _order_: `["store", "commit"]`, and `dlq-flush` before `commit`. Twelve mutations were tried (commit before store, retry forever, no dead-letter confirmation, bookmark off by one, ignored broker errors, asynchronous commit, auto-commit, dead letters to the same rack, no duplicate count, no `ON CONFLICT`, no primary key, no `REVOKE`). Eleven were caught. The `REVOKE` survived because Postgres already denies a table nobody was granted. It stays as a written statement of intent, and the test proves the outcome (`app_user` cannot read the table).

## Step 8: the drill (on your machine)

Needs three terminal tabs in the repo, plus the cluster running (`just kube-kafka-status`).

```sh
git pull
just db-up
just migrate            # applies 0005_heartbeats.sql
```

**Tab A.** Start the clerk and leave it running:

```sh
just storage-consumer
```

It reads the 15 heartbeats already on the rack (a new group starts from the beginning) and prints `stored 15, duplicates 0, dead-lettered 0 (of 15)`.

**Tab B.** Check the count and that every ticket is distinct:

```sh
just heartbeat-count
```

**Replay the same run.** The simulator derives its ticket numbers from the trace id, so the same trace sends the same tickets. Use the trace id the first run printed:

```sh
uv run python -m labapi.gateway --trace trc_bf55f43e4a2e4215 --tags 3 --beats 5
```

Tab A should print `stored 0, duplicates 15`, and `just heartbeat-count` still says 15.

**The outage.** Stop the database, keep sending, bring it back:

```sh
just db-down
just gateway-sim
just db-up
just heartbeat-count
```

While Postgres is down, Tab A stays quiet, because it is retrying and has not moved the bookmark. After `just db-up` it should print `stored 15` and the count should be 30 with 30 distinct ids. Nothing lost, nothing doubled.

### What the drill showed on a real run

| Action                                        | Consumer printed                  | `just heartbeat-count` |
| --------------------------------------------- | --------------------------------- | ---------------------- |
| first start (15 messages already on the rack) | `stored 15, duplicates 0`         | 15 rows, 15 distinct   |
| same trace sent again                         | `stored 0, duplicates 15`         | 15 rows, 15 distinct   |
| `just db-down`, send a new run, `just db-up`  | silent while down, then 15 stored | 30 rows, 30 distinct   |

The consumer prints nothing while it retries, so a stuck database looks like a frozen process. A retry log line is a good small follow-up.

## Step 9: alarms become pending deliveries

**The idea.** An alarm must reach a person on up to three channels, and the slow, unreliable part (calling an SMS or email provider) must never run inside the consumer. So the consumer only **writes one row per channel** into `alarm_deliveries` and commits. A worker (step 10) claims pending rows later. This is the Lab 03 outbox idea, applied to notifications.

- Routing (`labapi/alarms.py`, `channels_for`): `info` goes to email, `warning` to email and push, `critical` to sms, email and push.
- The key is `(alarm_id, channel)`. Writing the list again for the same alarm adds nothing, so a replay can never create a second text message.
- The alarm's text is copied into each row, so a worker needs no second lookup.
- The same clerk class works the alarm rack: `StorageConsumer(..., event_type=Alarm)`. A heartbeat on the alarm rack goes to `alarms-dlq`, an alarm on the heartbeat rack goes to `heartbeats-dlq`.
- `just alarm-consumer` runs it (group `notifier`), `just delivery-count` shows rows per channel and status, and `just gateway-sim` gains `--alarms N`.

**Cost.** Per batch of B alarms and C channels each: O(B x C) rows, one statement, one commit. The partial index on `status = 'pending'` keeps a worker's lookup small however many delivered rows pile up.

**Mutations.** Ten tried, nine caught. The survivor (`ON CONFLICT DO NOTHING` without naming the key) behaves identically, so no test can tell them apart. It stays explicit for the reader.

**On your machine:**

```sh
git pull
just migrate            # applies 0006_alarm_deliveries.sql
```

Tab A:

```sh
just alarm-consumer
```

Tab B:

```sh
uv run python -m labapi.gateway --tags 1 --beats 1 --alarms 2 --trace trc_alarm_demo_one
just delivery-count
```

Expect `stored 2, duplicates 0` in Tab A, and three rows in `delivery-count`: email, push and sms, each `pending` with `n = 2` and `alarms = 2`. Send the exact same command again and Tab A should print `stored 0, duplicates 2` with the table unchanged.

## Step 10: one counter per channel

**The idea.** Pending rows are promises. A worker per channel (`sms`, `email`, `push`) claims due rows, calls the provider, and records the outcome. Each counter is independent, so a hung SMS provider never delays email.

- **Rate limiter** (`aiolimiter.AsyncLimiter`): a steady pace per channel, so a provider's limit is never exceeded.
- **Timeout** (`asyncio.timeout`): a send that takes too long is cut off and counts as a failure.
- **Circuit breaker** (`CircuitBreaker`): after N failures in a row the counter closes (no claims at all) for a cooldown. Then it allows one trial send: success closes it, failure closes it again for a full cooldown. Rows left in a half-processed batch are handed back without using up an attempt.
- **Retry with backoff** (`backoff_s`): 2, 4, 8, 16 seconds and so on, capped at 300. After `max_attempts` the delivery is marked `failed` for good.
- **The claim is a lease** (migration `0007_delivery_lease.sql`): `next_attempt_at` is moved into the future when a worker claims a row, so no other worker can take it. A crash mid-send lets the lease run out and the row becomes due again. The same column is the retry timer. The query is `FOR UPDATE SKIP LOCKED`, so two workers claiming at once get different rows.
- **Why the send is outside the transaction:** a slow provider must not hold a row lock or a connection. The price is that a crash between "provider accepted it" and "row marked sent" sends twice. The provider call carries the key `alarm_id:channel` (`Delivery.idempotency_key`) so a provider that supports idempotency keys drops the repeat.
- **Guards on every outcome update** (`AND status = 'pending'`): a late report can never undo a finished delivery.

**Cost.** Per batch of B deliveries: B sends, one claim statement, B small updates. The partial index on `(channel, next_attempt_at) WHERE status = 'pending'` keeps the claim small however many delivered rows exist. Concurrency inside one channel is 1, so the rate limit is exact. Go wider with more processes.

**Mutations.** Thirteen tried on the first pass, three survived and exposed real gaps: a breaker whose half-open rule was redundant, a lock race test that did not actually overlap, and a guard that only one of three outcome updates tested. All three were closed, with two sibling mutations added. Every mutation is now caught.

**On your machine** (the providers are simulated; real ones plug in as a `Sender`):

```sh
git pull
just migrate            # applies 0007_delivery_lease.sql
just notifier --fail sms=1.0
```

Leave `just alarm-consumer` running in another tab. The first round shows `[email] sent 2` and `[push] sent 2` (the two alarms from step 9) and `[sms] sent 0, retried 2`. In a third tab send six more alarms:

```sh
uv run python -m labapi.gateway --tags 1 --beats 1 --alarms 6 --trace trc_alarm_demo_two
```

Email and push send all six. SMS fails three times in a row, so you should see `[sms] breaker OPEN, skipping` and the rest handed back untouched. Then:

```sh
just delivery-count
```

shows `email sent 8`, `push sent 8` and SMS rows held back. The breaker opens, tries one trial every 20 seconds, and opens again. Stop the notifier with Ctrl-C and start it again **without** `--fail`: after the cooldown and backoff the pending SMS rows go out.

### What the live run showed

On a real run, a few minutes of SMS outage left **4 of the 8 SMS deliveries** marked `failed` for good (four attempts each), although the alarms themselves were fine. Each half-open trial picks the oldest rows, so a long outage burns their attempts. Real systems expire deliveries by **age** ("too old to be useful"), not by attempt count. For the lab the remedy is an operator command, once the provider is fixed:

```sh
just delivery-requeue sms
```

It puts that channel's `failed` rows back in the queue with a fresh attempt count and prints how many (`requeued 4 failed sms deliveries` on the live run). Then `just delivery-count` shows all 24 rows `sent`: 8 each for email, push and sms. Step 10's commits: red `da56618`, green `f1e5a74`, requeue red `9f1533e`.

## Step 11: silence becomes an alarm

**The idea.** A heartbeat that never arrives triggers nothing by itself, because there is no event to react to. So the monitor asks every few seconds: _which tags have not been heard from since the cutoff?_ and publishes an `Alarm` for each onto the `alarms` topic. Steps 9 and 10 do the rest, so this step closes the loop from a quiet sensor to a delivered message.

- **Query** (`HeartbeatReader.silent_since`): `SELECT DISTINCT ON (tenant_id, tag_id) ... ORDER BY tenant_id, tag_id, sent_at DESC`, then keep those whose newest beat is older than the cutoff. It uses the `(tenant_id, tag_id, sent_at DESC)` index from migration 0005, which was built for exactly this question. A tag with an old beat and a recent one is not quiet; the same tag name in two tenants is two tags.
- **One alarm per outage.** The alarm's id is a `uuid5` of tenant, tag and the **time of the tag's last heartbeat**. Checking again during the same outage gives the same id, and an outage after the tag spoke again gives a new one. The monitor also remembers what it raised, so it does not publish every interval, and forgets a tag once it recovers so memory cannot grow without limit.
- **If the broker does not confirm,** nothing is remembered, so the next check tries again.
- **Cost per check:** O(T log N) for T tags and N stored heartbeats, plus one alarm per newly silent tag.
- **Known limits.** It uses the gateway's `sent_at`, so a gateway with a wrong clock looks quiet or alive wrongly (receive time would be more robust, and needs its own index). And a tag that has never sent a heartbeat is unknown to the monitor: to catch that you need a registry of expected tags.

**Mutations.** Ten tried, nine caught on the first pass. The survivor (remember outages forever) gave the same alarms but leaked memory, so the count of remembered outages is now exposed and tested. All caught.

**On your machine.** Three tabs in the repo, plus the cluster and Postgres running:

```sh
git pull
just alarm-consumer          # tab A: alarms into pending deliveries
just notifier                # tab B: sends them (simulated providers)
just monitor --silence 30 --interval 10   # tab C
```

Your database still holds heartbeats from the earlier drills, all older than 30 seconds, so the monitor finds tag-1, tag-2 and tag-3 quiet at once. Tab C should print `3 silent, 3 new alarms, 0 already raised`, then on the next check `3 silent, 0 new alarms, 3 already raised`. Tab A prints `stored 3`, and tab B sends them: `[email] sent 3` and `[push] sent 3`. Then:

```sh
just delivery-count
```

shows email 11, push 11 and sms 8, all `sent`. The monitor raises `warning` alarms by default, and `warning` is routed to email and push only (`critical` also reaches sms), so the three new alarms add no SMS rows. Start the monitor with `--severity critical` to see SMS carry them too.

For the second outage, run the storage consumer in a fourth tab (`just storage-consumer`) so new heartbeats are stored, then:

```sh
just gateway-sim
```

The tags are alive again. About 70 seconds later (the last beat is stamped 40 seconds ahead, plus the 30-second threshold) tab C raises three **new** alarms, because the last heartbeat is new. The first outage's alarms are not raised again.

What the live run showed: the second outage added three new alarms per channel that carries `warning` (email 11 to 14, push 11 to 14, sms unchanged at 8), and the first outage was not raised twice.

## Step 12a: real-broker tests

The unit tests use a fake consumer, so they prove our logic but not Kafka's behaviour. Four tests now run against a real broker: the bookmark survives a restart (coat check: the ticket stub is kept at the counter, not in the clerk's pocket), an uncommitted batch comes back and is stored once, a new group replays everything with unique rows, and a poison message lands in `<topic>-dlq`.

```sh
just test-integration
```

Needs `just kube-kafka-up` and `just db-up`. Each test creates its own topic (auto-create is off on the broker) and consumer group and deletes the topic afterwards, so `heartbeats` and `alarms` are never touched. Rows go to the throwaway `labtest` database, not `labdb`. Plain `just test` and `just ci` skip them, so CI needs no broker. Set `LAB_KAFKA_BOOTSTRAP` to aim them at another broker, which is how a Testcontainers broker can be swapped in later if CI should run them.

Not necessary now: Testcontainers (a ~600 MB image and Docker socket setup) when you already run a real broker locally. Worth it only when CI must run these tests.

## Step 12b: the clerks move into the cluster, and KEDA hires more of them

Coat check: until now one clerk worked at your desk. Now the clerks live in the cloakroom (the cluster), and a supervisor (KEDA) watches the queue at the counter. When the line (the lag) grows past 50 coats per clerk, the supervisor calls in another clerk, up to one per rack section (partition). Never more, because two clerks cannot share one section.

Five small steps, each checked alone:

| Sub-step | What                                                                                    | Command                                       |
| -------- | --------------------------------------------------------------------------------------- | --------------------------------------------- |
| 12b.1    | one non-root image for every labapi worker                                              | `just image-build`, `just kube-load-image`    |
| 12b.2    | pods reach Postgres as `lab-postgres:5432` over kind's private network (loopback stays) | `just kube-db-link`, `just kube-db-check`     |
| 12b.3    | the storage consumer as a locked-down Deployment, 1 replica                             | `just kube-workers-up`, `kube-workers-status` |
| 12b.4    | KEDA (chart 2.21.0 from its own repo) and a ScaledObject on lag, 1 to 3 replicas        | `just kube-keda-up`, `kube-keda-status`       |
| 12b.5    | the drill                                                                               | see below                                     |

Rules the tests pin: pinned base images, non-root, read-only root filesystem, memory caps, in-cluster Kafka name (not the host door), and **max replicas equal to the partition count** (a test reads `topics.yaml`, so the two cannot drift).

### The drill

Stop any `just storage-consumer` on your Mac first. It shares the `storage` group, so it reads the burst before the cluster does and the drill shows nothing.

```sh
just kube-scaler-pause     # hold the consumer at 0 so the line builds up
just gateway-burst         # 60000 heartbeats from 12 tags, so all three partitions get work
just gateway-burst         # again: one clerk empties 60000 in under 15 s, faster than KEDA checks
just kube-lag              # about 120000 in total, no consumer-id
just kube-scaler-resume
```

Watch with `KUBECONFIG=.kube/config kubectl --context kind-dwl -n workers get hpa -w` in a second tab.

What the live run showed:

- A single burst of 60000 never scaled anything. One replica emptied it before the autoscaler's first check, and the HPA had no rescale events. That is the consumer being fast, not a scaling fault.
- With 120000 queued the HPA read `150/50` (150 messages of lag per replica against a target of 50) and went from 1 to 3 replicas in about 30 seconds. The lag was gone by the next look, and scale-down waits 60 seconds (`stabilizationWindowSeconds`) so replicas do not flap.
- Three tags hash onto only two partitions, which is why the burst uses 12.
- KEDA deletes and recreates its HPA on every pause and resume, so the HPA's age resets.

### Recovery path (apply changes as you go, and know how to undo them)

| Problem                            | Recovery                                                                                                 |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------- |
| a bad worker deploy                | `KUBECONFIG=.kube/config kubectl --context kind-dwl -n workers rollout undo deployment/storage-consumer` |
| a crash loop or a poison message   | the bookmark only moves after the write, and bad messages go to `<topic>-dlq`                            |
| lost or duplicated writes          | replay from the Kafka log, `ON CONFLICT (event_id)` keeps rows unique                                    |
| a provider outage burned retries   | `just delivery-requeue <channel>`                                                                        |
| the scaler misbehaves              | `just kube-scaler-pause`, or `just kube-keda-down` (the Deployment keeps its size)                       |
| the whole worker layer is in doubt | `just kube-workers-down`, then run `just storage-consumer` on your Mac                                   |

Not done, on purpose: environment-variable kill switches (feature flags) per worker, and an age-based expiry for deliveries. Both are small follow-ups, not part of this lab.

## Follow-up A: kill switches (OpenFeature, a flag file)

Coat check: a sign on a counter's door that says "closed". The people already in line stay in line, the other counters keep serving, and taking the sign down lets the counter work through the line. Nothing is failed or dropped while it is closed.

OpenFeature is the vendor-neutral flag API. Worker code asks `enabled("channel.sms.enabled")` and does not know where the answer lives. Here it lives in a JSON file (`.lab/flags.json`, git-ignored, created by `just flag-init`) read by the `flagd` file provider, which re-reads it about every 5 seconds. In a cluster the same file would be a ConfigMap, so a flip is a `kubectl apply`, not a deploy. The notifier and monitor still run on your Mac, so the file is local for now.

Rules the tests pin:

- **Any problem means enabled.** A missing flag, a missing or broken file, a failing provider: all mean "on". A flag system that fails must never stop alarms by accident. Only an explicit `off` in a readable file turns something off.
- **Only known flags can be set.** `channel.sms.enable` (a typo) is refused with the list of real names, because a kill switch that silently does nothing is the worst failure.
- **Writes are atomic** (temporary file, then replace), so a worker never reads half a file.
- **Off means stop taking new work.** The channel claims nothing, so its rows stay `pending` and due. The monitor, when off, checks nothing and remembers nothing, so an outage still going on when it is switched back on is raised then.
- The provider loads in the background. Reading before it is ready returned the default, so a worker started with SMS off could send once. The code waits up to 3 seconds for it.

| Flag                                                                   | What off does                                             |
| ---------------------------------------------------------------------- | --------------------------------------------------------- |
| `channel.sms.enabled`, `channel.email.enabled`, `channel.push.enabled` | that channel's worker claims nothing, its deliveries wait |
| `monitor.enabled`                                                      | the heartbeat monitor skips its check                     |

```sh
just flag-list
just flag-set channel.sms.enabled off
just flag-set channel.sms.enabled on
```

The storage and alarm consumers have no switch on purpose: stopping ingestion is what a Kubernetes scale-to-zero or `just kube-scaler-pause` is for, and events wait safely in Kafka.

### The drill

Tab A: `just alarm-consumer`. Tab B: `just notifier`. Tab C:

```sh
just flag-set channel.sms.enabled off
```

Tab B prints `[sms] PAUSED by flag channel.sms.enabled` within a few seconds. Then raise four alarms:

```sh
uv run python -m labapi.gateway --tags 1 --beats 1 --alarms 4
```

```sh
just delivery-count
```

SMS stays `pending` for these four while email and push are `sent`. Switch it back on:

```sh
just flag-set channel.sms.enabled on
```

Tab B prints `[sms] resumed` and sends the waiting rows. `just delivery-count` then shows no pending SMS.

What the live run showed: with `channel.sms.enabled` off, the notifier printed `[sms] PAUSED by flag channel.sms.enabled` within seconds, four new alarms were sent by email and push and stayed `pending` for SMS (`just delivery-count`), and switching the flag back on sent the four waiting rows. Run the drill only after the alarm consumer has written the rows (wait about 15 seconds after publishing). A count taken straight after publishing shows nothing new and looks like a failed pause.

## Follow-up B: expiry by age

Coat check: a coat left for a week is not handed to the next person, it goes to the back room. An SMS about a problem from three hours ago is noise. During the SMS outage in step 10, the old rule (give up after 4 attempts) burned rows in a few minutes and left an operator to requeue them by hand. Now the age decides.

- `--max-age` (default 900 seconds): a delivery still `pending` when it is that old becomes `expired`, with the reason in `last_error`, instead of being sent late. Age counts from when the delivery row was created, not from the last attempt.
- `--max-attempts` now defaults to 12 and is only a guard against a delivery that can never work. Age ends an outage, attempts do not.
- A channel switched off by its kill switch expires nothing while it is closed. When it reopens, the rows that went stale in the meantime are expired, not sent.
- `expired` is a visible end state like `failed`: the row stays. It is not requeued by `just delivery-requeue`, which only touches `failed` rows, because resending stale alarms is what expiry exists to prevent.

Trade-off to know about: one age for every severity. A critical alarm 20 minutes late may matter more than an info one. Per-severity ages are a small follow-up if you want them.

Migration `0008_delivery_expiry.sql` allows the new status. Apply it with `just migrate`.

### The drill

```sh
just migrate
```

Stop the notifier, then raise alarms while only the alarm consumer runs, so the rows are created and nothing sends them:

```sh
uv run python -m labapi.gateway --tags 1 --beats 1 --alarms 3
```

Age them on purpose, then start the notifier with a short limit:

```sh
just psql -c "update alarm_deliveries set created_at = now() - interval '2 hours' where status = 'pending'"
```

```sh
just notifier --max-age 60
```

The notifier prints `[email] expired 3`, `[push] expired 3` and `[sms] expired 3`. `just delivery-count` then shows an `expired` row per channel and no pending rows.

What the live run showed: with nine pending rows backdated by 2 hours, the notifier printed `[sms] expired 3`, `[email] expired 3` and `[push] expired 3` (older than 60 s, not sent late), and `just delivery-count` showed `expired` 3 per channel with the `sent` counts unchanged. Restart the notifier without `--max-age 60` afterwards, so it goes back to the 15-minute default.

Capacity rule used for sizing (Little's law): in-flight work = arrival rate x time per item. It tells you how many partitions and workers a given load needs before you pay for them.

Stretch, only if it earns its place: MQTT between the sensors and the gateway (QoS 0/1/2 are MQTT delivery levels), and Redpanda as a lighter Kafka-compatible broker. Neither is on the main path.

## Troubleshooting

- **`kind create cluster` fails with "kubelet is not healthy" after 4 minutes.** The Colima VM's `fs.inotify.max_user_instances` is too low for two clusters. `just kube-prereqs` checks it; ADR 0010 has the permanent fix (a `provision:` entry in `colima start --edit`).
- **`just kube-kafka-status` says the server has no resource type `kafka`.** The operator is not installed yet. Run `just kube-kafka-up`.
- **`kubectl --context kind-dwl ...` says the context does not exist.** You ran it outside `just`, so it read `~/.kube/config`. Prefix it with `KUBECONFIG=.kube/config`.
- **`gateway-sim` hangs or reports a delivery error.** The advertised address and the kind port mapping disagree. Run `just ports` and compare with `infra/k8s/kind-config.yaml` and `infra/k8s/kafka/kafka.yaml`. The tests in `test_kafka_external.py` exist to catch this.
- **`just idp-up` says `failed to set up container networking: network ... not found`.** The identity provider container was created before the compose network was recreated, so it points at a network that is gone. `just idp-reset` removes and recreates only that container. Postgres and its data are untouched. (Do not use `docker compose down` for this: it removes every container of the project.)
- **`git pull` printed `* [new branch]` and `Already up to date`, but a new recipe is missing.** `git pull` only fetched the new branch. Switch to it: `git switch <branch>`, then check with `git log --oneline -1`.
- **A pause, a flag or a new limit seems to do nothing.** A worker started before the change is still running the old code. List them with `pgrep -fl "labapi.notifier|labapi.monitor"` and stop one with `pkill -f "labapi.notifier"`. Also give a drill time: the alarm consumer needs a few seconds to write rows after you publish, so a count taken straight away shows nothing new.
- **A drill shows nothing because a consumer on your Mac read the data first.** A consumer started with `just storage-consumer` shares the `storage` group with the one in the cluster. Stop local consumers before the KEDA drill.
