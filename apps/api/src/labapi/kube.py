"""Guard for the Kubernetes prerequisites of Lab 06 (ADR 0010).

kind runs every Kubernetes node as a container in the Colima VM. Each node uses inotify
instances, and the VM's default limit (128) is used up once a second cluster starts next to an
existing one. The failure is slow and unclear: the control plane starts, then the next node's
kubelet never becomes healthy and `kind` gives up after four minutes. This guard reads the
limit first and says exactly what to run.

Same shape as `labapi.engine`: the logic is pure, the machine is reached through an injected
`run` function, so tests need no VM.
"""

import argparse
import os
import sys
from collections.abc import Callable, Sequence

from .engine import DEFAULT_CONTEXT, Result, run_command

Runner = Callable[[Sequence[str]], tuple[int, str]]

KEY = "fs.inotify.max_user_instances"
MINIMUM = 512
RECOMMENDED = 1024


def check_vm(run: Runner, *, context: str) -> Result:
    if context != "colima":
        return Result(True, f"VM limit check skipped: engine is '{context}', not Colima.")

    code, raw = run(["colima", "ssh", "--", "sysctl", "-n", KEY])
    if code != 0:
        return Result(
            True,
            f"could not read {KEY} from the Colima VM (colima ssh failed). Continuing. "
            "If `kind` stalls while joining the worker, see ADR 0010.",
        )
    try:
        limit = int(raw.strip())
    except ValueError:
        return Result(
            True,
            f"could not read {KEY} (got '{raw.strip()}'). Continuing. If `kind` stalls "
            "while joining the worker, see ADR 0010.",
        )

    if limit < MINIMUM:
        return Result(
            False,
            f"the Colima VM allows only {limit} inotify instances ({KEY}) and Kubernetes nodes "
            f"need more when another cluster is running (at least {MINIMUM}). Raise it now: "
            f"`colima ssh -- sudo sysctl -w {KEY}={RECOMMENDED}`. To keep it after a VM restart, "
            f"add a `provision` entry that runs `sysctl -w {KEY}={RECOMMENDED}` with "
            "`colima start --edit` (ADR 0010).",
        )
    return Result(True, f"VM limit ok: {KEY} = {limit}")


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="labapi.kube", description="kubernetes prerequisite guard"
    ).parse_args(argv)
    context = os.environ.get("LAB_DOCKER_CONTEXT", DEFAULT_CONTEXT)
    result = check_vm(run_command, context=context)
    print(result.message, file=sys.stdout if result.ok else sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
