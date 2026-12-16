# 0006: Colima as this repo's container engine, pinned per repo

Status: Accepted (Lab 04)

## Context

Everything under `infra/` assumes "a Docker engine". On a Mac that engine is a Linux VM, and Angel's machine has two of them: Docker Desktop and Colima. The first live run of Lab 03 failed because of it:

- `docker context` pointed at Colima, because **Colima makes itself the default context when it starts** ([Colima FAQ](https://raw.githubusercontent.com/abiosoft/colima/main/docs/FAQ.md)).
- The repo's Postgres, with all its data, was a container in Docker Desktop. Its host port 47102 was still being served by Docker Desktop.
- `docker compose` talked to Colima, created a second, empty Postgres there, and reported it healthy. `just migrate` and `just seed` connected through the host port and reached the first one. Two databases, one port, no error.

The defect is not either product. It is **global, implicit state** (the current context) deciding where a project's containers go.

The plan ahead also leans on the engine: Kafka, a Kubernetes cluster (kind or k3d), Keycloak and Postgres together, then Terraform for the sandbox and later cloud. The engine should be scriptable and free to use wherever the repo is cloned.

## Options

| Option                            | Licence and cost                                                                                                                                                                                         | Fit                                                                                                                           |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| Docker Desktop                    | Free for personal use, education, non-commercial open source and companies under 250 employees and $10M revenue; paid otherwise ([terms](https://docs.docker.com/subscription-billing/desktop-license/)) | GUI, extensions, built-in Kubernetes; the licence depends on who you work for, and the repo is cloned on several machines     |
| **Colima**                        | MIT ([README](https://raw.githubusercontent.com/abiosoft/colima/main/README.md))                                                                                                                         | Headless, configured by flags and `colima.yaml`, profiles, optional k3s via `--kubernetes`, works with kind, k3d and minikube |
| OrbStack, Rancher Desktop, Podman | not evaluated here                                                                                                                                                                                       | Same idea, different trade-offs; swapping is possible because of the pin below                                                |

## Decision

1. **Colima** is the engine for this repo. Suggested VM: `colima start --cpu 4 --memory 8 --disk 60`. The default is 2 CPUs and 2 GiB, too small for Postgres, Keycloak, Kafka and a cluster together. On Apple Silicon with macOS 13 or later add `--vm-type vz --vz-rosetta` to run x86 images.
2. **Pin the context per repo, not globally.** The `justfile` exports `DOCKER_CONTEXT` (default `colima`, override with `LAB_DOCKER_CONTEXT`) so every recipe, including `docker compose`, goes to the pinned engine whatever `docker context use` says. `mise.toml` sets the same variable for people who activate mise.
3. **A guard (`just engine`) runs before anything starts a container.** It checks that `docker` exists, that the engine answers, that the pinned context is the active one, and that nothing else already owns the Postgres port. After `just db-up` it compares the database inside the container with the one reachable on the host port; if they differ it stops with the exact command to fix it.

## Consequences

- Other projects on the machine stay on whatever engine they use. Nothing here forces them to move, and the host-port block (47100-47199) keeps this repo clear of them.
- Moving this repo from Docker Desktop to Colima loses nothing: the data is disposable (`just migrate && just seed && just warehouse-rebuild`). The old engine's container must be stopped first or it keeps serving the port.
- Tools that hardcode `/var/run/docker.sock` need `DOCKER_HOST` set. For Colima that is `unix://$HOME/.colima/default/docker.sock`.
- **Terraform** (Lab 06): the Docker provider talks to a daemon address, not to a product. Treat the address as a variable that defaults to `DOCKER_HOST`, and do not rely on CLI contexts, which I have not verified the provider honours. Cloud and Kubernetes Terraform does not touch the local engine at all.
- Swapping engines later is a one-line change to the pin plus a Colima-style `start` note in the guide.

## Revisit when

- Someone on the team cannot run Colima (Windows without WSL, an employer that mandates Docker Desktop). Then use `LAB_DOCKER_CONTEXT`.
- CI needs the same engine as laptops (for example Kafka tests in GitHub Actions). A runner is plain Docker Engine, so nothing changes.
