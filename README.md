# podiumd-minikube

PodiumD (ZAC and its ZGW components) on a laptop's minikube, configured as
close to ExternalsPodiumD and podiumd-infra as a single node allows.

## Prerequisites

- Docker, [minikube](https://minikube.sigs.k8s.io/), `kubectl`, `helm` 3.8+
- At least 9 GiB free for the node (`--full`: 17.5 GiB)
- Python 3.12+ with this project in `.venv`:

  ```bash
  python3 -m venv .venv
  .venv/bin/pip install -e '.[dev]'
  source .venv/bin/activate
  git config core.hooksPath .githooks
  ```

- Apple Silicon without Docker Desktop: [`mac.md`](mac.md)

## Quick start

```bash
podiumd-minikube set-podiumd-version <podiumd> <monitoring-logging>  # version or chart checkout
podiumd-minikube provision-cluster   # minikube, Cilium, edge, images
podiumd-minikube deploy --full       # every profile; without --full only the core
podiumd-minikube setup-tunnel        # route and `minikube tunnel`
podiumd-minikube update-hosts        # *.local in /etc/hosts
```

Open `https://zac.local` and trust the local CA `.pki/ca.crt`. After a reboot:
`podiumd-minikube start-cluster`. `setup-tunnel sudoers` installs a sudo rule
so the tunnel needs no password.

## What runs

- **Core:** ZAC, Open Zaak, Open Klant, PABC, Keycloak, Redis, Solr, Postgres,
  Mailpit, BRP/BAG mocks behind the api-proxy.
- **Profiles** (`podiumd.<name>.enabled`, all on with `--full`): objecten,
  openarchiefbeheer, opennotificaties, openformulieren, openinwoner, ita, kiss,
  omc, referentielijsten, openbeheer, openvtb, zaakbrug, zgw-office-addin,
  frankgateway, clamav, metrics.
- **Edge:** a WAF in front of NGINX Gateway Fabric with ExternalsPodiumD's
  routes, geoblock and admin allowlist (RFC 1918 always allowed), plus
  security header defaults where an app sends none, on `10.96.0.200`.

Every deviation from the estates is explained in `values.yaml` or the code,
and in [`.claude/plans/plan.md`](.claude/plans/plan.md).

## Commands

`podiumd-minikube --help` lists them, `podiumd-minikube <command> --help`
explains one. The ones you need most:

| Command | Does |
|---|---|
| `deploy [--full]` | Installs the Helm releases `podiumd-minikube`, `podiumd` and `monitoring-logging` |
| `start-cluster` | After a reboot: node, apps, tunnel |
| `show-cluster-status` | Memory and CPU against the budget, last deploy, problems |
| `reset-namespace` | Wipes the app data, keeps the cluster |
| `teardown-cluster` | Deletes the cluster |
| `replicas on\|off` | Redis 3 and Keycloak 2 pods for failover tests; a deploy undoes a missed `off` |
| `cluster-lock status\|take\|release\|run\|break` | The lock on the shared cluster |

## Shared cluster

Commands that change the cluster take `../.minikube-lock` and refuse while
someone else holds it. Take it by hand around manual changes
(`cluster-lock take "..."`, then `release`). Book the env ledger as well
([`.claude/memory/env-ledger.md`](.claude/memory/env-ledger.md)).

## Tests and checks

```bash
./run_python_checks      # lint, types and unit tests; the pre-commit hook runs it
cd tests && pytest       # live checks of this project's code on the cluster
```

Application behaviour is podiumd-tests' job: `podiumd-tests run --env minikube
--tier smoke` after a deploy. Memory budgets and tuning:
[`.claude/memory/memory-tuning.md`](.claude/memory/memory-tuning.md).

## Layout

```text
Chart.yaml, values.yaml, templates/   # the chart
src/podiumd_minikube/                  # the podiumd-minikube command
unit_tests/, tests/                    # offline and live tests
vendor/                                # copied files, provenance in NOTES.md
```
