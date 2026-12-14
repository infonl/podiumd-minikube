"""Memory of the minikube node: the docker-driver container's cap, sized from the host.

The node reports the host's memory as allocatable whatever the cap, so the
scheduler overcommits a too small cap; the node then swaps until the API
server stops answering (see plan.md).
"""

import os
import sys

from podiumd_minikube import process
from podiumd_minikube.paths import PROFILE

MIB = 1024**2
# Share of the memory Docker sees (the host, or Docker Desktop's VM).
HOST_FRACTION = 0.5
# .claude/memory/laptop-resources.md: the default profile within 9 GiB, --full within 16 GiB,
# both without reclaimable caches; tests/test_memory.py holds usage to them.
DEFAULT_BUDGET_MB = 9 * 1024
FULL_BUDGET_MB = 16 * 1024
# A --full node's cap: the budget plus its caches (1.5-2.5 GiB); a 16 GiB cap thrashed until etcd restarted.
FULL_NODE_MB = 17 * 1024 + 512
# The host kernel's transparent huge pages ("always") keep heap memory the Go runtime
# has released charged until memory runs short: containers, control plane, node services.
GO_NO_HUGE_PAGES = {"GODEBUG": "disablethp=1"}


def wanted_mb(host_total_mb: int, override: str | None) -> int:
    """Return the node's memory: MINIKUBE_MEMORY (MB) when set, else HOST_FRACTION of host_total_mb."""
    return int(override) if override else int(host_total_mb * HOST_FRACTION)


def host_mb() -> int:
    """Memory Docker sees, in MB."""
    return int(process.output(["docker", "info", "--format", "{{.MemTotal}}"]).strip()) // MIB


def host_cpus() -> int:
    """CPUs Docker sees: on Docker Desktop its VM's, not the host's."""
    return int(process.output(["docker", "info", "--format", "{{.NCPU}}"]).strip())


def node_mb() -> int:
    """Return the running profile's memory cap in MB; 0 when it has none or is not running."""
    result = process.run(["docker", "inspect", PROFILE, "--format", "{{.HostConfig.Memory}}"], check=False)
    return int(result.stdout.strip() or 0) // MIB if result.returncode == 0 else 0


def wanted() -> int:
    """wanted_mb for this host."""
    return wanted_mb(host_mb(), os.environ.get("MINIKUBE_MEMORY"))


def check(*, full: bool) -> None:
    """Warns when the running node's cap is below what a deploy --full needs; never changes it.

    Only --full has a measured need; wanted() sizes a new node, a running
    one may have been sized on purpose.
    """
    cap = node_mb()
    if not full or not cap or cap >= FULL_NODE_MB:
        return
    raise_to = -(-max(wanted(), FULL_NODE_MB) // 1024)
    print(
        f"WARNING: minikube profile {PROFILE!r} has {cap // 1024} GiB, below the ~{FULL_NODE_MB / 1024:g} GiB "
        f"a deploy --full needs. Raise it live: docker update --memory={raise_to}g --memory-swap=-1 {PROFILE} "
        "(lost on `minikube delete`).",
        file=sys.stderr,
    )
