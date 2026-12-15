# 0005: Transactional outbox in Postgres, DuckDB as the warehouse

Status: Accepted (Lab 03)

## Context

Postgres (OLTP) answers "what may this user see and change right now?". Questions like "how many documents does each group have, and how many were created per day?" scan everything. Running them on the transactional database competes with the API for I/O and cannot use a column layout. We want an analytics store (OLAP) that is fed from the OLTP database without losing, duplicating or leaking data.

Two decisions: **how changes travel** and **where they land**.

## Part 1: how changes travel

| Option                           | What it is                                                                                               | Pros                                                                         | Cons                                                                                  |
| -------------------------------- | -------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Dual write                       | API writes the row, then publishes an event                                                              | trivial                                                                      | the two writes can disagree after a crash; never acceptable                           |
| **Transactional outbox, polled** | A trigger writes an event row in the **same transaction** as the change; a worker reads unpublished rows | atomic by construction; no new infrastructure; easy to test and reason about | polling latency; the worker is code we own; one table grows until pruned              |
| Outbox + CDC (Debezium)          | Same outbox table, but Debezium reads the WAL and publishes to Kafka                                     | low latency (tens to hundreds of ms); no polling load                        | needs logical replication, Kafka Connect, Kafka, monitoring and someone who runs them |
| Table-level CDC (no outbox)      | Debezium streams the `documents` table itself                                                            | no trigger, no outbox table                                                  | consumers see table shape (a schema leak) and every column, including sensitive ones  |
| `LISTEN/NOTIFY`                  | Postgres pushes a notification on commit                                                                 | instant wake-up                                                              | not durable; lost if nobody listens; payload limit 8000 bytes. Use only as a wake-up  |

**Decision: transactional outbox, polled.** It teaches the real problem (atomic change plus event) with zero extra services, and it stays valid when we later add Debezium: Debezium reads the same outbox table, so only the transport changes.

Third-party figures (an author's estimates, not benchmarks): polling is fine below roughly 5k events per second and for small teams; CDC pays off when you already run Kafka Connect, need sustained very high throughput, or need end-to-end Kafka guarantees. Source: <https://dev.to/gabrielanhaia/outbox-pattern-when-cdc-beats-polling-when-polling-beats-cdc-4dj4>.

### The ordering trap, and how this design avoids it

A common outbox poller remembers "the last id I processed" and asks for `id > last`. That loses events: a `bigserial` value is handed out **before** the transaction commits, so a transaction holding id 7 can commit after the one holding id 8. A poller that already advanced past 8 never sees 7. Rolled-back transactions also leave gaps, so a gap cannot be told apart from a transaction still in flight (<https://event-driven.io/en/ordering_in_postgres_outbox/>; that article's preferred fix is filtering on transaction id).

We avoid the watermark altogether:

- The worker claims rows with `WHERE published_at IS NULL ORDER BY id FOR UPDATE SKIP LOCKED LIMIT n`. A row that commits late is simply unpublished and gets claimed on a later poll. Nothing is skipped.
- Two workers never take the same row (`SKIP LOCKED`), so the worker can be scaled out.
- The cost is that delivery is **at-least-once and not strictly ordered across transactions**. The consumer must therefore be idempotent and must resolve order itself: each warehouse row stores the id of the last event applied and ignores older ones (last write wins by event id).

## Part 2: where changes land

| Option                        | License                          | Shape                                  | Fit for this lab                                                                          |
| ----------------------------- | -------------------------------- | -------------------------------------- | ----------------------------------------------------------------------------------------- |
| Postgres views / materialized | PostgreSQL                       | same database                          | simplest, but analytics still share the OLTP server; teaches nothing new                  |
| **DuckDB (embedded)**         | MIT (package classifier checked) | in-process, one file, columnar, vector | no server, no port, `pip install`; real columnar SQL; the file can be deleted and rebuilt |
| ClickHouse                    | Apache 2.0 (not re-checked here) | server, distributed, columnar          | the right answer at scale; a server to run, a new port, more than this lab needs          |
| Parquet files + Iceberg/Delta | open formats                     | files on object storage + catalog      | the lakehouse path; needs object storage and a catalog                                    |

**Decision: DuckDB**, version 2.0.x. DuckDB 2.0.0 is an LTS release announced 2026-10-21 and supported until at least October 2027 (<https://duckdb.org/2026/10/21/announcing-duckdb-200>). Its storage format changed: databases created by 2.0 cannot be opened by versions before 2.0. We pin the dependency range and treat the warehouse file as **disposable and rebuildable** from the outbox (see Consequences).

## Decision details

- **Outbox written by a trigger on `documents`**, not by API code. A new code path that forgets to emit an event is then impossible. The trigger function is `SECURITY DEFINER` with a fixed `search_path`, so the API role needs no privilege on the outbox at all. Events cannot be forged or read through the API role.
- **Minimal payload.** Ids, timestamps and sizes only. Never `title` or `body`. Data that is not in the warehouse cannot leak from it.
- **Row-level security does not follow data into the warehouse.** Every report function takes an explicit set of visible group ids and filters on it. Passing nothing returns nothing (fail closed). Who is allowed to ask for which groups stays a Postgres decision (ADR 0001); the warehouse only receives the answer.
- **No new ports.** DuckDB is a file (`.lab/warehouse.duckdb`, git-ignored). The 47100-47199 block is unchanged.

## Consequences

- The warehouse can be rebuilt from scratch only while the outbox still holds the history. Pruning published rows (a later exercise) trades storage for rebuildability; a real system would also snapshot the source tables.
- DuckDB allows one writer process per file. One sync worker is correct for this lab. Several workers would each need their own file or a server-based store (ClickHouse).
- `just seed` truncates the outbox together with the other tables, so the warehouse and the source can drift after a re-seed. The guide shows the rebuild (`just warehouse-rebuild`).

## Revisit when

- More than one consumer needs the events, or latency must drop below a second: add Debezium and Kafka (or Redpanda, source-available under the BSL, which bars offering it as a streaming service) behind the same outbox table. Apache Kafka itself is Apache 2.0.
- Data no longer fits one machine, or many users run concurrent dashboards: ClickHouse.
