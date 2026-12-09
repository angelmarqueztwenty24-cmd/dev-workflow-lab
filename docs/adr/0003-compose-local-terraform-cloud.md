# 0003: Compose for local infrastructure, Terraform for cloud

Status: Proposed

## Context

The earlier plan listed Terraform for infrastructure. Locally, a single Postgres container does not need it.

## Decision (proposed)

Use Docker Compose for local services. Reserve Terraform for cloud resources in Lab 06.

## Consequences

- Local setup is `just db-up`, with no state files.
- Two tools to learn, each used where it fits.
- Alternative: Terraform's Docker provider locally. It works but adds state management for little benefit. Say if you prefer it.
