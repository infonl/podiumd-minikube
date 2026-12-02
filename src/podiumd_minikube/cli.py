"""Sets up, deploys and inspects the minikube cluster; `podiumd-minikube <command> --help` per command."""

import argparse
import sys

from collections.abc import Callable

from podiumd_minikube import chart
from podiumd_minikube import deploy as deployment
from podiumd_minikube import lock
from podiumd_minikube import manifests
from podiumd_minikube import openbao
from podiumd_minikube import ports
from podiumd_minikube import process
from podiumd_minikube import provision
from podiumd_minikube import replicas as multi_pod
from podiumd_minikube import restart
from podiumd_minikube import services
from podiumd_minikube import status
from podiumd_minikube import teardown
from podiumd_minikube import tunnel
from podiumd_minikube import versions

PROG = "podiumd-minikube"
EXTENDED = [
    "--full",
    *chart.NO_METRICS_SETS,
    "--set", "podiumd.openzaak.worker.replicaCount=1",
    "--set", "podiumd.openklant.worker.replicaCount=1",
]  # fmt: skip

Command = Callable[[list[str]], int | None]


def _parser(command: Command) -> argparse.ArgumentParser:
    """Return the argument parser of a command, described by its docstring."""
    return argparse.ArgumentParser(
        prog=f"{PROG} {_name(command)}",
        description=command.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )


def _name(command: Command) -> str:
    return command.__name__.replace("_", "-")


def _has_yes(command: Command, argv: list[str]) -> bool:
    """Parse a command whose only option is --yes."""
    parser = _parser(command)
    parser.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
    return parser.parse_args(argv).yes


def cluster_lock(argv: list[str]) -> int:
    """Show, take or release the lock on the shared cluster (also taken by deploy and the other changing commands).

    status: who holds it and since when. take/release: around manual changes.
    run: holds it while a command runs. break: removes a stale lock.
    """
    parser = _lock_parser()
    args = parser.parse_args(argv)
    if args.action == "run":
        command = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        if not command:
            parser.error("run needs a command after --")
        return lock.run(args.what, command, who=args.who)
    LOCK_ACTIONS[args.action](args)
    return 0


def _lock_parser() -> argparse.ArgumentParser:
    parser = _parser(cluster_lock)
    parser.add_argument("--who", default=lock.person(), help="holder name for take/release/run (default: your user)")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("status", help="show the holder")
    take = actions.add_parser("take", help="take it for a manual change")
    take.add_argument("what", help="what you are changing")
    actions.add_parser("release", help="release a lock you took")
    running = actions.add_parser("run", help="hold it while COMMAND runs")
    running.add_argument("what", help="what the command changes")
    running.add_argument("argv", nargs=argparse.REMAINDER, help="-- COMMAND [ARGS...]")
    breaking = actions.add_parser("break", help="remove a stale lock")
    breaking.add_argument("-y", "--yes", action="store_true", help="skip the confirmation prompt")
    breaking.add_argument("--force", action="store_true", help="also remove a hold of a running process")
    return parser


def _lock_status(_args: argparse.Namespace) -> None:
    hold = lock.current()
    print(f"held by {lock.describe(hold)}" if hold else f"free ({lock.LOCK_FILE})")


def _lock_take(args: argparse.Namespace) -> None:
    lock.take(args.what, who=args.who)
    who = "" if args.who == lock.person() else f" --who {args.who}"
    print(f"taken; release with: {PROG} cluster-lock{who} release")


def _lock_release(args: argparse.Namespace) -> None:
    found = lock.release_held_by(args.who)
    if found is not None and found.who == args.who:
        print("released")
    else:
        print(f"not held by {args.who}: {lock.describe(found) if found else 'free'}")


def _lock_break(args: argparse.Namespace) -> None:
    hold = lock.current()
    if hold is None:
        print("free")
    elif teardown.confirmed(f"Remove the lock held by {lock.describe(hold)}?", yes=args.yes):
        print("removed" if lock.break_lock(hold, force=args.force) else "changed meanwhile; nothing removed")


LOCK_ACTIONS: dict[str, Callable[[argparse.Namespace], None]] = {
    "status": _lock_status,
    "take": _lock_take,
    "release": _lock_release,
    "break": _lock_break,
}


def deploy(argv: list[str]) -> None:
    """Installs this chart, podiumd and monitoring-logging as Helm releases; extra arguments (--set x=y) go to helm."""
    _deploy(deploy, argv)


def deploy_extended(argv: list[str]) -> None:
    """deploy --full without metrics, with openzaak's and openklant's Celery workers.

    opennotificaties needs openzaak's worker to publish notifications. Re-running deploy
    with other flags removes the difference, so this combination is kept here.
    """
    _deploy(deploy_extended, [*EXTENDED, *argv])


def _deploy(command: Command, argv: list[str]) -> None:
    args, extra = deployment.add_arguments(_parser(command)).parse_known_args(argv)
    options = [*(chart.SKIP_ROLES_SETS if args.skip_roles else []), *(chart.OTEL_SETS if args.otel else [])]
    deployment.deploy(
        full=args.full,
        extra=[*options, *extra],
        command=" ".join([_name(command), *argv]),
        every=args.every_release,
    )


def expose_postgres(argv: list[str]) -> None:
    """Port-forwards the shared Postgres (user postgres, password postgres) to localhost for GUI tools."""
    parser = _parser(expose_postgres)
    parser.add_argument("port", nargs="?", type=int, default=services.POSTGRES_PORT, help="local port (default 5432)")
    services.expose_postgres(parser.parse_args(argv).port)


def flush_redis(argv: list[str]) -> None:
    """Flushes the shared Redis: every DB (FLUSHALL), or one with --db. DBs mix caches and Celery queues."""
    parser = _parser(flush_redis)
    parser.add_argument("--db", type=int, help="flush only this DB number")
    services.flush_redis(parser.parse_args(argv).db)


def openbao_consumers(argv: list[str]) -> None:
    """Add, replace or remove the Frank!Gateway inway's consumers in OpenBao (profile frankgateway)."""
    parser = _parser(openbao_consumers)
    parser.add_argument("consumers", nargs="*", metavar="NAME=SHA1", help="consumer and its certificate's fingerprint")
    parser.add_argument("--remove", nargs="+", default=[], metavar="NAME", help="consumers to remove")
    args = parser.parse_args(argv)
    pairs = [str(pair).partition("=") for pair in args.consumers]
    malformed = [name for name, sign, fingerprint in pairs if not (sign and name and fingerprint)]
    if malformed or not (pairs or args.remove):
        parser.error("give NAME=SHA1 pairs or --remove NAME")
    openbao.write_consumers({name: fingerprint for name, _, fingerprint in pairs}, args.remove)


def provision_cluster(argv: list[str]) -> None:
    """Create the minikube cluster: minikube, NGINX Gateway Fabric, dependencies and every image the chart uses.

    Sizes from MINIKUBE_CPUS (default: at most 8, a quarter of the host's left free) and MINIKUBE_MEMORY
    in MB (default: half the memory Docker sees).
    """
    _parser(provision_cluster).parse_args(argv)
    provision.provision()


def replicas(argv: list[str]) -> None:
    """Run Redis (3) and Keycloak (2) with the chart's pod counts (on) or one pod each (off), without a deploy."""
    parser = _parser(replicas)
    parser.add_argument("action", choices=["on", "off"])
    one_pod_profile = deployment.options(full=False, extra=[])
    multi_pod.switch(on=parser.parse_args(argv).action == "on", selected=one_pod_profile)


def reset_namespace(argv: list[str]) -> int:
    """Empty the releases' namespaces and their cluster-wide leftovers, after confirmation."""
    return teardown.reset_namespace(yes=_has_yes(reset_namespace, argv))


def set_podiumd_version(argv: list[str]) -> None:
    """Select podiumd and monitoring-logging, each a published version or a local chart checkout, and fetch them.

    The selection lives in .podiumd-versions.yaml (gitignored); Chart.yaml keeps placeholders.
    After a podiumd change, re-check the image.tag pins in values.yaml (openzaak, objecten,
    opennotificaties, openformulieren). Published versions: helm search repo dimpact/podiumd -l
    """
    parser = _parser(set_podiumd_version)
    parser.add_argument("podiumd", help="published podiumd version, or a local chart checkout directory")
    parser.add_argument(
        "monitoring_logging",
        nargs="?",
        help="monitoring-logging version or checkout; default: the podiumd checkout's sibling, else unchanged",
    )
    args = parser.parse_args(argv)
    versions.select(args.podiumd, args.monitoring_logging)


def setup_tunnel(argv: list[str]) -> None:
    """Start minikube tunnel in the background and wait for the edge's external IP; `stop` stops it.

    sudo asks for your password in the foreground (for the route), unless `setup-tunnel sudoers` installed
    a rule for it. Do not run with sudo.
    """
    parser = _parser(setup_tunnel)
    parser.add_argument(
        "action", nargs="?", choices=["start", "stop", "sudoers"], default="start",
        help="default: start; sudoers: install a sudoers.d rule for the route without a password",
    )  # fmt: skip
    action = parser.parse_args(argv).action
    if action == "stop":
        tunnel.stop_tunnel()
    elif action == "sudoers":
        tunnel.install_sudoers()
    else:
        tunnel.setup_tunnel()


def show_cluster_status(argv: list[str]) -> None:
    """Show memory, CPU, disk, the last deploy, containers per chart, profiles, problems, access and lock.

    Reads only; containers are compared with tests/memory-baseline.json.
    """
    parser = _parser(show_cluster_status)
    parser.add_argument("--top", type=int, default=20, help="containers to list, largest first (default 20)")
    parser.add_argument("--all", action="store_true", help="list every container")
    args = parser.parse_args(argv)
    status.report(0 if args.all else args.top)


def show_podiumd_version(argv: list[str]) -> None:
    """Show the selected podiumd and monitoring-logging versions and whether they are fetched."""
    _parser(show_podiumd_version).parse_args(argv)
    versions.show()


def show_port_mappings(argv: list[str]) -> None:
    """Show the edge's entry point and each live Ingress host's backend Service and port."""
    _parser(show_port_mappings).parse_args(argv)
    ports.show_port_mappings()


def start_cluster(argv: list[str]) -> None:
    """Start the stopped cluster after a reboot: minikube, the apps (ZAC restarted if its boot failed), the tunnel."""
    _parser(start_cluster).parse_args(argv)
    restart.start()


def teardown_cluster(argv: list[str]) -> int:
    """Delete the whole minikube cluster and stop minikube tunnel, after confirmation."""
    return teardown.teardown_cluster(yes=_has_yes(teardown_cluster, argv))


def update_hosts(argv: list[str]) -> None:
    """Write the *.local -> edge IP line to /etc/hosts, replacing earlier ones (uses sudo)."""
    _parser(update_hosts).parse_args(argv)
    tunnel.update_hosts()


def post_render(argv: list[str]) -> None:
    """Helm post-renderer: stdin's rendered manifest to stdout, with the fixups each object needs at its creation."""
    parser = _parser(post_render)
    parser.add_argument("--objecten-merged", action="store_true", help="objecten's merged shape (default: classic)")
    parser.add_argument("--ca-trust", action="store_true", help="trust the local CA, Postgres over TLS (default: off)")
    parser.add_argument("--hold-zac", action="store_true", help="ZAC at 0 replicas, for a fresh install (default: off)")
    args = parser.parse_args(argv)
    text = manifests.post_render_text(
        sys.stdin.read(), objecten_merged=args.objecten_merged, ca_trust=args.ca_trust, hold_zac=args.hold_zac
    )
    sys.stdout.write(text)


COMMANDS: dict[str, Command] = {
    _name(command): command
    for command in (
        cluster_lock,
        deploy,
        deploy_extended,
        expose_postgres,
        flush_redis,
        openbao_consumers,
        post_render,
        provision_cluster,
        replicas,
        reset_namespace,
        set_podiumd_version,
        setup_tunnel,
        show_cluster_status,
        show_podiumd_version,
        show_port_mappings,
        start_cluster,
        teardown_cluster,
        update_hosts,
    )
}


def run(argv: list[str]) -> int | None:
    """Run the command argv names."""
    summaries = {name: (command.__doc__ or "").splitlines()[0] for name, command in COMMANDS.items()}
    listing = "\n".join(f"  {name:22} {summary}" for name, summary in summaries.items())
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=__doc__,
        epilog=f"commands:\n{listing}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", choices=COMMANDS, metavar="command", help="one of the commands below")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="its arguments")
    args = parser.parse_args(argv)
    return COMMANDS[args.command](args.args)


def main() -> None:
    """Entry point of the podiumd-minikube command."""
    process.main(lambda: run(sys.argv[1:]))
