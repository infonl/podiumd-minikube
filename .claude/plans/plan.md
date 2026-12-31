# Convert docker-compose stack to a Helm chart for minikube

## Context

`docker-compose.yaml` + `docker-compose.override.yml` (in
`dimpact-zaakafhandelcomponent`) define the full local dev stack for ZAC:
~40 services gated behind compose profiles (`zac`, `itest`, `objecten`,
`opennotificaties`, `openarchiefbeheer`, `openformulieren`, `metrics`). We want
a Helm chart that reproduces this stack on minikube, for local
Kubernetes-based development/testing instead of Docker Compose.

Rather than hand-write Kubernetes manifests for every ZGW component (Open
Zaak, Open Klant, Objecten, Open Formulieren, ...), **this chart depends on
the published `podiumd` umbrella chart** (`dimpact/podiumd`, from
`https://Dimpact-Samenwerking.github.io/helm-charts/`) as its single Helm
dependency, and disables the parts of it that are Azure-production-specific
(Keycloak Operator, Redis Operator HA, APISIX, ClamAV, and the unrelated
non-ZAC apps it also bundles: ITA, KISS, OpenInwoner, Referentielijsten,
OpenBeheer, Zaakbrug, zgw-office-addin, OMC, ECK). What's left standing —
openzaak, openklant, objecten, objecttypen, opennotificaties,
openarchiefbeheer, openforms, pabc, brp-personen-mock, and zac itself — is
exactly the set of components `docker-compose.yaml` also runs, all wired
through PodiumD's own values conventions.

This was a deliberate choice after comparing it against directly depending on
each of those ~10 subcharts ourselves (see `research-notes.md` for the
comparison): depending on the whole `podiumd` chart means `helm dependency
update` also fetches ~15 subcharts we'll never render (still real cost — see
below), but it means our own chart genuinely only contains the changes and
extras needed for minikube — everything else is "disable this, override
that" against a single upstream dependency, one line in `Chart.yaml`.

`dimpact-zaakafhandelcomponent`'s own production chart, `charts/zac`, comes
along automatically as `podiumd`'s own `zac` dependency (aliased `zac`,
enabled by default) — it already provides the ZAC app, OPA (as a pod
sidecar), the office-converter (Gotenberg) container, and a `solr.url` +
`createZacCore` mechanism that lets ZAC create its own Solr core against any
external Solr instance — exactly matching compose's plain
`solr:9.10.1-slim` + `solr-precreate` container. **Caveat**: because it's a
nested dependency of `podiumd`, we don't independently choose the `zac` chart
version — we get whatever version the chosen `podiumd` release itself pins
(see "PodiumD dependency version" below). Testing a newer `charts/zac`
release means testing a newer `podiumd` release, not bumping `zac`
independently.

## Standalone project: this repo (`podiumd-minikube`)

This chart does **not** live inside `dimpact-zaakafhandelcomponent`. It is
this independent git repository, so that all output — the chart itself, its
plan/design notes, and any future memory this project accumulates — lives in
one self-contained place instead of being scattered across
`dimpact-zaakafhandelcomponent`'s `charts/` directory.

- **Every file asset this chart needs from `dimpact-zaakafhandelcomponent` is
  physically copied into this repo** at build time, so this project never
  reaches across repos at runtime or at `helm template`/`helm install` time:
  - `scripts/docker-compose/imports/keycloak/realms/zaakafhandelcomponent-realm.json`
  - `scripts/docker-compose/imports/{brp-personen-wiremock,smartdocuments-wiremock,kvk-wiremock,bag-wiremock}/{mappings,__files}`
  - `scripts/docker-compose/imports/{zac-database,openzaak-database,openklant-database,opennotificaties-database,openarchiefbeheer-database}/...` (init/seed SQL)
  - `scripts/docker-compose/imports/{otel-collector,tempo,prometheus,grafana}/*.yaml` (metrics profile configs)
  - `src/test/resources/policies` + `src/main/resources/policies` (opa-tests profile)
  These land under `vendor/dimpact-zaakafhandelcomponent/...` with a short
  `NOTES.md` recording the exact source commit/path they were copied from, so
  future re-syncs are traceable. **Not yet done** — see Status below.

### Target chart layout

This repo *is* the chart (no nested `charts/<name>` wrapper needed, since
there's nothing else in the repo): `Chart.yaml`, `values.yaml`, `templates/`,
`vendor/` all live at the repo root.

## Dependency: `podiumd`

```yaml
# Chart.yaml
dependencies:
  - name: podiumd
    repository: "@dimpact"    # https://Dimpact-Samenwerking.github.io/helm-charts/
    version: "4.8.1"           # see "PodiumD dependency version" below for how to change this
    condition: podiumd.enabled  # always true — this is our only real dependency
```

All configuration for every ZGW component now nests one level deeper, under
`podiumd.<component>.*` in our own `values.yaml` (e.g.
`podiumd.openzaak.settings.database.host`, `podiumd.zac.contextUrl`), since
they're podiumd's nested dependencies, not ours directly.

### PodiumD dependency version — easily configurable

Helm dependency versions are a `Chart.yaml`-level concept, not a
`values.yaml`-level one — they can't be templated or overridden at
`helm install`/`--set` time. To still make "test a different podiumd version"
a one-line operation instead of a manual edit-and-remember-to-update-deps
dance, this repo ships `scripts/set-podiumd-version.sh`:

```sh
#!/usr/bin/env bash
set -euo pipefail
NEW_VERSION="${1:?Usage: set-podiumd-version.sh <version>}"
sed -i.bak "s/version: \"[^\"]*\"  *# podiumd version/version: \"${NEW_VERSION}\"  # podiumd version/" Chart.yaml
rm -f Chart.yaml.bak
helm dependency update
echo "podiumd dependency set to ${NEW_VERSION}; helm dependency update re-run."
```

Chart.yaml's `version:` line for the `podiumd` dependency carries the
`# podiumd version` trailing comment specifically so this sed is unambiguous
even though today it's the only dependency in the file. Usage:
`./scripts/set-podiumd-version.sh 4.7.8 && helm template . | ...`.
`helm search repo dimpact/podiumd -l` lists every available version.

### What has to be explicitly disabled (defaults to `enabled: true` in podiumd)

Verified directly (pulled `dimpact/podiumd` 4.8.1 and inspected
`values.yaml` + `Chart.yaml` + templates):

```yaml
podiumd:
  keycloak-operator:
    enabled: false   # we run plain Keycloak instead — see Raw templates
  redis-operator:
    enabled: false   # we run plain Redis instead — see Raw templates
  apisix:
    enabled: false    # already false by default, set explicitly for clarity
  zgw-office-addin:
    enabled: false
  ita:
    enabled: false
  kiss:
    enabled: false
  kiss-eck:
    enabled: false
  eck-operator:
    enabled: false
  omc:
    enabled: false    # already false by default
  clamav:
    enabled: false    # already unset/false by default
  openinwoner:
    enabled: false    # already unset/false by default
  referentielijsten:
    enabled: false    # already false by default
  openbeheer:
    enabled: false    # already false by default
  zaakbrug:
    enabled: false    # already false by default
```

Each of these is properly guarded internally (e.g. `keycloak-cr.yaml` starts
with `{{- if (index .Values "keycloak-operator").enabled }}`,
`redis-ha.yaml` with an equivalent check) — disabling cleanly removes the
templates. The real cost isn't correctness, it's that **`helm dependency
update` still downloads all of these subchart archives into `charts/`
regardless of `condition:`** (conditions only gate rendering, not fetching) —
accepted as the trade-off for a single upstream dependency.

### What has to be explicitly enabled (defaults to unset/falsy in podiumd)

```yaml
podiumd:
  openzaak:
    enabled: true      # always on (core)
  openklant:
    enabled: true      # always on (core)
  brppersonenmock:
    enabled: true      # always on (core)
  # zac.enabled and pabc.enabled already default to true — set explicitly anyway
  # for robustness against a future podiumd version changing that default.
  zac:
    enabled: true
  pabc:
    enabled: true
  # profile-gated — only flipped true when the matching top-level profile flag is set:
  objecten:
    enabled: false        # "objecten"/"openformulieren" profile
  objecttypen:
    enabled: false         # needed by "openformulieren" profile
  opennotificaties:
    enabled: false    # "opennotificaties"/"openformulieren" profile
  openarchiefbeheer:
    enabled: false    # "openarchiefbeheer" profile
  openformulieren:
    enabled: false      # "openformulieren" profile
```

### Verified `helm show values`/`helm pull` findings (unchanged facts, now nested under `podiumd.*`)

- **Postgres**: the Maykin family (openzaak/openklant/objecten/objecttypen/
  opennotificaties/openarchiefbeheer/openforms) has **no bundled Postgres at
  all** — always expects an external database via
  `podiumd.<app>.settings.database.{host,port,username,password,name}`. No
  `postgresql.enabled` toggle for these. **pabc** is the exception — it *does*
  bundle `postgresql` (bitnami) and needs `podiumd.pabc.postgresql.enabled:
  false` + its own `settings.database.{host,port,username,password}` pointed
  at the shared instance instead.
- **Redis**: every Maykin-family chart bundles its own Redis by default
  (`tags.redis: true`, `redis.architecture: standalone`). Set
  `podiumd.<app>.tags.redis: false` on all of them and point their
  cache/celery Redis DSN settings at the one shared Redis instance instead
  (exact per-app DSN field name confirmed per chart at implementation time).
- **`flower`** defaults to `enabled: true` on
  openklant/objecten/openarchiefbeheer/openforms — set
  `podiumd.<app>.flower.enabled: false` explicitly across the board.
- **Ingress**: every one of these charts (and `zac`) ships its own native
  `ingress.{enabled,className,hosts,tls}` block — expose via
  `podiumd.<app>.ingress.{enabled: true, className: traefik, hosts: [...]}`,
  no raw Ingress template needed for any of them.
- **`replicaCount`** defaults to `2` on most of the family — set
  `podiumd.<app>.replicaCount: 1` + `autoscaling.enabled: false` everywhere.
- **OIDC client secrets — only zac and pabc, corrected.** PodiumD's own
  `keycloak-podiumd-realm-secrets.yaml` auto-generates an OIDC client secret
  for every app whenever neither `configuration.secrets.keycloak_client_secret`
  nor `configuration.oidcSecret` is explicitly set, regardless of whether
  `keycloak-operator` is enabled. An earlier version of this plan said "every
  relevant app" needs this set explicitly — **checked the vendored realm.json
  directly and that's wrong**: it only defines OIDC clients for
  `zaakafhandelcomponent`(+`-admin-client`) and `pabc`(+`-admin-client`) —
  nothing for openzaak/openklant/objecten/objecttypen/opennotificaties/
  openarchiefbeheer/openformulieren, because compose never wires Keycloak
  OIDC for any of them (they use Django's own local admin login, or in
  openzaak's case a separate ZGW JWT client-credentials mechanism that has
  nothing to do with Keycloak despite the similar-sounding secret name —
  `ZGW_API_SECRET=openzaakZaakafhandelcomponentClientSecret` is a ZGW API
  client secret registered in OpenZaak's own database via the vendored seed
  SQL, not a Keycloak client secret). So only two apps need real,
  compose-matching values: `podiumd.zac.auth.secret` =
  `keycloakZaakafhandelcomponentClientSecret` and `podiumd.pabc.oidc.
  clientSecret` = `pabcClientSecret` (plus each app's separate Keycloak
  *admin*-client secret: `podiumd.zac.keycloak.adminClient.secret` =
  `zaakafhandelcomponentAdminClientSecret`, `podiumd.pabc.keycloakAdmin.
  clientSecret` = `pabcAdminClientSecret`). Every other app is left with no
  OIDC config at all, matching compose — podiumd's auto-generated secret for
  them sits unused (nothing references it, since we don't add an OIDC
  `configuration.data` block for apps that don't have one in compose).

### PodiumD's Azure-CSI storage templates — the one real blocker, and its fix

**Confirmed directly** (pulled and read `templates/openzaak-storage.yaml`):
podiumd has a `<app>-storage.yaml` template for openzaak, openklant,
opennotificaties, openarchiefbeheer, openformulieren, openinwoner,
referentielijsten, and openbeheer (objecten/objecttypen/pabc/brp-personen-mock
don't have one — unaffected). Each one **unconditionally creates a raw
`PersistentVolume` hardcoding the Azure Files CSI driver**
(`csi: {driver: file.csi.azure.com, ...}`) — not just a storage-class
reference, the whole PV spec is Azure-only. Setting `storageClassName` does
**not** fix this; there is no values-only way to make the PV itself portable.

Two details make this fixable rather than a dead end:
1. The template's guard is `{{- if or .Values.openzaak.enabled (not (hasKey
   .Values.openzaak "enabled")) }}` — once we explicitly set
   `podiumd.openzaak.enabled: true` (which we must, to get the app itself),
   this always fires. There's no separate toggle to keep the app but suppress
   just its storage template.
2. Both the PV and its matching PVC creation are individually wrapped in
   `{{- if not (lookup "v1" "PersistentVolume"/"PersistentVolumeClaim" ...) }}`
   — i.e. **idempotent**: if an object with that exact name already exists in
   the cluster, podiumd's own template skips creating it.

The fix: **this chart pre-provisions its own minikube-compatible
`PersistentVolume` + `PersistentVolumeClaim`**, named exactly what podiumd
expects. Confirmed directly (diffed `openklant-storage.yaml` against
`openzaak-storage.yaml` — byte-for-byte identical except the app name, so
this generalizes cleanly, not just an openzaak-specific fix) that
`persistence.existingClaim` and `persistence.size` already default to fixed,
predictable values in podiumd's own `values.yaml` — literally just the app
name (`openzaak`, `openklant`, `objecten`, `opennotificaties`,
`openarchiefbeheer`) and `10Gi` — so there's nothing to invent: our PV is
named `<namespace>-<app>` and our PVC is named `<app>`, mirroring those
existing defaults exactly.

Two details matter for how these are actually backed, both different from
the shared Postgres/Solr/Grafana PVCs elsewhere in this chart (which have no
competing template racing to create a same-named object, so they can just use
the `standard` StorageClass normally via dynamic provisioning):
- **`accessModes: [ReadWriteOnce]`, not `ReadWriteMany`.** PodiumD's own
  (unwanted) PV declares `ReadWriteMany` — appropriate for Azure Files, not
  for minikube's hostPath-backed `standard` class, which only really supports
  `ReadWriteOnce`. Since every app here runs at `replicaCount: 1`, there's no
  genuine multi-writer need — we control both ends of this pair, so we use
  `ReadWriteOnce` and don't try to fake RWX.
- **`storageClassName: ""` (explicit empty string), not `standard`.** Minikube
  marks `standard` as the cluster's *default* StorageClass — a PVC that
  references it (or omits `storageClassName` entirely) triggers **dynamic**
  provisioning against that class, which would create a fresh,
  differently-named PV rather than binding to the specific one we
  pre-created. An explicit empty string on both our PV and PVC forces
  Kubernetes' static 1:1 matching instead, guaranteeing our PVC binds to
  *our* PV specifically. The PV's own volume source is a plain
  `hostPath: {path: ..., type: DirectoryOrCreate}`.

`lookup` only sees objects that already exist in the *live cluster* at
template-render time — it can't see objects from the same `helm install`
pass — so these can't just be regular templates in this chart (on a first
install, ours and podiumd's would render in the same pass and neither would
see the other yet, risking a name collision). Instead, **this chart's PV/PVC
templates are annotated as Helm `pre-install,pre-upgrade` hooks**
(`helm.sh/hook: pre-install,pre-upgrade`, `helm.sh/resource-policy: keep` so
they survive uninstalls). Helm hooks complete as a distinct phase *before*
any of the release's regular manifests — including podiumd's nested
`openzaak-storage.yaml` — are applied, so by the time podiumd's `lookup`
check runs, our PV/PVC already exist and it cleanly no-ops. No extra Job or
RBAC needed — PV/PVC objects can carry hook annotations directly.

This applies to every persistent app we actually enable: openzaak and
openklant from day one (both are "core"), and opennotificaties/
openarchiefbeheer/openformulieren later when their profiles are turned on —
each gets its own hook-annotated PV/PVC pair, following the same pattern
confirmed on openzaak/openklant.

**Also confirmed, no gap**: PABC's migrations (compose:
`depends_on: pabc-migrations: condition: service_completed_successfully`)
are already handled robustly by the `pabc` chart itself — its
`deployment.yaml` has a `wait-for-migrations` initContainer that polls the
migrations Job (`{{ include "pabc.fullname" . }}-migrations-{{
.Release.Revision }}`) by name before the main container starts. Nothing
extra needed from this chart for PABC's database initialization ordering.

## Raw templates (new, in `templates/`)

All file assets referenced below (`scripts/docker-compose/imports/...`,
policy directories) are the **vendored copies** under
`vendor/dimpact-zaakafhandelcomponent/` described above, not live references
into `dimpact-zaakafhandelcomponent`. These are unaffected by the switch to
depending on the whole `podiumd` chart — they're still raw templates we write
ourselves for pieces podiumd doesn't provide (or provides only via
Azure-specific operators we've disabled above).

- **Postgres — single shared instance.** One `postgis/postgis:17-3.4`
  Deployment + PVC + Service (PostGIS is a superset of plain Postgres, so it
  serves the non-spatial databases too), `storageClassName` left unset /set to
  minikube's default `standard` class.

  Verified detail (checked `init.sh`/`fill-data-on-startup.sh` for openzaak,
  openklant, and openarchiefbeheer directly): these are **not** passive seed
  files — `init.sh` is a genuine top-level `docker-entrypoint-initdb.d` script
  that Postgres auto-runs once on first init, and it backgrounds
  `fill-data-on-startup.sh`, which polls *that service's own database* (a
  different readiness marker per app — openzaak waits for
  `accounts_user` to contain `admin`; openklant/openarchiefbeheer instead wait
  for `django_migrations` to reach an exact row count, 176 and 154
  respectively) until the app's own migrations have finished, then applies
  that service's numbered SQL fixture files against its own db/user. Postgres
  only runs `docker-entrypoint-initdb.d` **once**, for the whole cluster — not
  once per logical database — so with one shared instance this can't stay
  three separate per-service scripts. The three are merged into:
  - `00-create-databases.sql` — creates all 9 databases + roles/passwords
    (zac, keycloak, openzaak, openklant, objecten, objecttypes,
    opennotificaties, openarchiefbeheer, pabc), matching
    `docker-compose.yaml`'s existing names/users/passwords, plus
    `zac-database/init-zac-database.sql`'s schema/grant statements for the
    `zac` database. **Extension-ordering risk found and fixed here**: the
    `postgis/postgis` image's own bundled `docker-entrypoint-initdb.d`
    scripts (which modify `template1` so that new databases inherit PostGIS
    automatically) are conventionally numbered to run early (e.g. `10_*.sh`),
    and Postgres runs these scripts in **alphabetical** order — so our own
    `00-create-databases.sql` would otherwise run *before* them, meaning the
    four databases that need PostGIS (openzaak, objecten, opennotificaties,
    openarchiefbeheer) would be created before `template1` has it, and would
    **not** inherit the extension. Rather than depend on script ordering,
    `00-create-databases.sql` explicitly runs `\c <dbname>` +
    `CREATE EXTENSION IF NOT EXISTS postgis;` for each of those four
    databases itself, right after creating them.
  - `01-seed-fixtures.sh` — one merged, backgrounded script containing the
    three existing per-service blocks unchanged (same readiness queries, same
    vendored numbered `*.sql` fixture files, now parameterized by db/user
    instead of assuming the single default database).
- **Keycloak** — plain `quay.io/keycloak/keycloak:26.6.4` Deployment + Service,
  run with `start-dev --import-realm`, importing a **patched copy** of
  `scripts/docker-compose/imports/keycloak/realms/zaakafhandelcomponent-realm.json`
  (100K, mounted via ConfigMap) — no Keycloak Operator/CRDs, no realm-import
  Jobs (podiumd's own keycloak-operator-based realm wiring is entirely
  disabled per above — this is a clean substitute, not a second competing
  Keycloak). `KC_DB` points at the shared Postgres.

  Verified detail: the realm JSON has no `${env.*}` placeholders (so none of
  the `ZAC_*_TEST_*_EMAIL_ADDRESS` env vars compose passes to the Keycloak
  container are actually consumed by realm import — safe to pass through
  for parity but not required for correctness). It **does**, however,
  hardcode `redirectUris`/`webOrigins` for the `zaakafhandelcomponent` and
  `pabc` clients to only `localhost:8080`/`localhost:4200`/
  `host.docker.internal:*` — nothing for the new `zac.local`/`pabc.local`
  Ingress hostnames. Left as-is, Keycloak would reject the OIDC redirect and
  login would fail outright. The vendoring step therefore **patches** (not
  copies verbatim) both clients' `redirectUris` and `webOrigins` arrays to
  append `http://zac.local/*` / `http://zac.local` and `http://pabc.local/*` /
  `http://pabc.local` alongside the existing entries (kept, not replaced, so a
  port-forward-based fallback still works too).
- **Redis** — plain single-container `redis:8.6.4` Deployment + Service, no
  persistence, no HA operator — every app's cache/celery DSN points at this
  one instance using the same DB-index convention as compose.
- **RabbitMQ** — plain single-container `rabbitmq:4.2.7-alpine` Deployment +
  Service (`opennotificaties`/`openformulieren` profile only).
- **Solr** — plain single-container `solr:9.10.1-slim` Deployment + Service +
  **PVC** (`storageClassName: standard`), mounted at `/var/solr`. Compose
  persists Solr's index via a bind-mounted `solr-data` volume — the original
  plan draft for this chart omitted the PVC entirely, which would have lost
  the "zac" core's index on every pod restart, forcing a full re-index each
  time. Fixed here: single-instance PVC, same as the shared Postgres.
  Wired into `podiumd`'s `zac` dependency via
  `podiumd.zac.solr.url: http://<solr-service>:8983` +
  `podiumd.zac.solr.createZacCore: true`, reusing that chart's existing
  initContainer instead of writing our own core-creation logic.
- **Wiremocks — one merged pod, not four.** Only `brp-personen-wiremock` is
  always-on in compose; `smartdocuments-wiremock`, `kvk-wiremock`, and
  `bag-wiremock` are all gated behind the `itest` profile. Rather than four
  separate `wiremock/wiremock:3.13.2` Deployments, this chart runs **one**
  WireMock pod that always mounts `brp-personen-wiremock`'s mappings/`__files`,
  and — only when `itest.enabled=true` — also mounts the other three sets as
  extra ConfigMap-backed directories (their URL patterns target distinct
  upstream APIs, so mapping sets don't collide). ZAC/tests reach the
  itest-only mappings through the same in-cluster Service, on the same host,
  differentiated by path. Content is small (20–108K per set) so ConfigMaps
  work directly, one key per mapping/file.
- **brp-personen-mock** wiring — `podiumd`'s `brp-personen-mock` dependency
  (aliased `brppersonenmock`) provides the personen-mock API itself;
  `brp-personen-wiremock` (raw template above) is the proxy/translation layer
  in front of it, exactly as in compose. The wiremock mapping
  `proxy-requests-with-headers.json` hardcodes `"proxyBaseUrl":
  "http://brp-personen-mock:5010"` — verified this resolves with **zero
  overrides needed**: the `brp-personen-mock` chart already ships
  `nameOverride: "brp-personen-mock"` by default, and its Service template
  keys off that name (not the usual release-prefixed fullname), so the
  in-cluster Service is already named exactly `brp-personen-mock` on port
  `5010`, matching the vendored mapping unchanged.
- **greenmail** (itest profile) — plain single-container Deployment + Service.
- **Metrics stack** (`metrics` profile) — plain single-container Deployments +
  Services for otel-collector, tempo, prometheus, grafana, each with a
  ConfigMap of its existing config file from
  `scripts/docker-compose/imports/{otel-collector,tempo,prometheus,grafana}/`.
  Grafana additionally gets a **PVC** (`storageClassName: standard`) mounted
  at `/var/lib/grafana` — compose persists `grafana-data` (dashboards, users,
  its own SQLite DB); omitting this (as the original plan draft did) would
  reset Grafana's state on every restart. Tempo/Prometheus/otel-collector
  have no persistent volumes in compose either — none added here, matching.
- **opa-tests** (itest profile) — a Helm `Job` running `opa test` against
  `src/test/resources/policies` + `src/main/resources/policies` (mounted via
  ConfigMap), mirroring the compose one-shot container.
- **Traefik Ingress — only for components with no chart of their own.** Every
  app that comes via the `podiumd` dependency already ships a native
  `ingress.{enabled,className,hosts,tls}` block — those are exposed by setting
  values (`podiumd.<app>.ingress.*`), not by writing templates. A **raw
  Ingress template** is only needed for the components this chart writes
  itself: Keycloak, the merged WireMock pod, Grafana (`metrics` profile), and
  greenmail (`itest` profile). Each gets hostname `<service>.local`,
  `ingressClassName: traefik`, plain HTTP (`web` entrypoint, no
  TLS/cert-manager — this is local dev only, unlike PodiumD's production
  Let's Encrypt setup documented in `podiumd-infra/docs/ingress.md`).

## Keycloak/ZAC issuer-URL consistency (no hostAliases needed)

Compose solves browser vs. container hostname mismatch via
`KC_HOSTNAME=http://host.docker.internal:8081` while ZAC's own
`AUTH_SERVER=http://keycloak:8080` stays internal. This works because
`AUTH_SERVER`/`auth.server` is only used to *fetch* the OIDC discovery
document; every actual endpoint the browser or backend calls thereafter
(`authorization_endpoint`, `token_endpoint`, `issuer`, ...) comes from *inside*
that discovery document, which is built from `KC_HOSTNAME`. Backend and
browser therefore never need to agree on which hostname to use — they only
need to agree with whatever Keycloak itself advertises.

Same pattern on minikube, without any `hostAliases` workaround:
- ZAC's `podiumd.zac.auth.server` → in-cluster Keycloak Service DNS
  (`http://keycloak:8080`), used only for backend token/introspection calls.
- Keycloak's own `KC_HOSTNAME` → the Traefik Ingress hostname
  (`http://keycloak.local`), which is what ends up in the discovery document
  and is what the browser is redirected to.
- User adds `keycloak.local` (and the other `*.local` Ingress hosts) to
  `/etc/hosts`, pointing at the Traefik ingress controller's address
  (`minikube tunnel` or the Traefik LoadBalancer/NodePort address).

Traefik itself is a **cluster prerequisite**, installed once via Helm
(`helm repo add traefik https://traefik.github.io/charts` +
`helm upgrade --install traefik traefik/traefik -n traefik --create-namespace`)
— not managed by this chart, matching how `podiumd-infra/docs/ingress.md`
treats Traefik as pre-installed cluster infra rather than an app-chart
dependency. This will be documented in a short README for the new chart.

## External reachability: every service compose exposed on a host port

The earlier drafts of this plan only explicitly assigned `.local` Ingress
hostnames to the services that also needed a self-referential URL fix
(zac, pabc, openarchiefbeheer, openformulieren) — openzaak, openklant,
objecten, objecttypen, and Solr's admin UI were left to "use the native
ingress block" without ever actually being assigned a hostname. Every compose
service with a host `ports:` mapping needs an explicit entry so nothing is
silently unreachable from the browser:

| Compose service (host port) | Ingress hostname | Mechanism |
|---|---|---|
| `zac` (8080) | `zac.local` | `podiumd.zac.ingress.*` (native) |
| `keycloak` (8081) | `keycloak.local` | raw Ingress template |
| `openzaak-nginx` (8001) | `openzaak.local` | `podiumd.openzaak.ingress.*` (native) |
| `objecten-api.local` (8010, `objecten` profile) | `objecten.local` | `podiumd.objecten.ingress.*` (native) |
| `openklant.local` (8002) | `openklant.local` | `podiumd.openklant.ingress.*` (native) |
| `solr` (8983) | `solr.local` | raw Ingress template |
| `pabc-api` (8006) | `pabc.local` | `podiumd.pabc.ingress.*` (native) — already covered above |
| `opennotificaties` (8003, profile) | `opennotificaties.local` | `podiumd.opennotificaties.ingress.*` (native) |
| `openarchiefbeheer-web`/`-ui` (8004/8005, profile) | `openarchiefbeheer-web.local`/`openarchiefbeheer-ui.local` | native — already covered above |
| `objecttypes-api` (8011, openformulieren profile) | `objecttypen.local` | `podiumd.objecttypen.ingress.*` (native) |
| `openformulieren-nginx`/`-web` (8007/8009, profile) | `openformulieren-nginx.local`/`openformulieren-web.local` | native — already covered above |
| `grafana` (3000, `metrics` profile) | `grafana.local` | raw Ingress template |
| `greenmail` (18083 web UI, `itest` profile) | `greenmail.local` | raw Ingress template |

Deliberately **not** exposed (matches compose's own intent — these are
internal-only even there, or genuinely not meant for interactive browser use):
ZAC's WildFly management port (9990, JMX/admin console only), OPA (8181,
internal policy engine), office-converter/Gotenberg (8083, internal
conversion API), the wiremocks (18080-18084, internal test doubles reached
only by ZAC/tests), otel-collector/tempo/prometheus (scrape/ingest endpoints,
not interactive UIs — only Grafana is).

## values.yaml profile flags

Mirrors compose's own opt-in profile behavior (`start-docker-compose.sh` with
no flags only starts the core stack). These are **our own** top-level flags,
separate from the `podiumd.<app>.enabled` flags they control:

```yaml
zac.enabled: true                 # "zac" profile — on by default so the app is visible
itest.enabled: false               # wiremocks (smartdocuments/kvk/bag), greenmail, opa-tests
objecten.enabled: false
opennotificaties.enabled: false
openarchiefbeheer.enabled: false
openformulieren.enabled: false      # also pulls in objecten + objecttypen + opennotificaties
metrics.enabled: false
```
Core (no profile in compose, so always deployed): postgres, redis, solr,
keycloak, openzaak, openklant, pabc, brp-personen-mock/wiremock.

## Self-referential URLs: every exposed service gets its hostname updated

Same root cause as the Keycloak redirect-URI issue above, but broader: several
apps bake their *own* public-facing URL into their own config, hardcoded in
`docker-compose.yaml` to `localhost:<port>`. Moving each to a Traefik
`<service>.local` hostname means that config must move with it — silently
leaving it as `localhost:<port>` would produce CORS/CSRF rejections or wrong
links, not an obvious crash, so this is enumerated explicitly rather than left
implicit:

| Service | Compose value (to replace) | New value |
|---|---|---|
| zac (`podiumd.zac.contextUrl`) | `http://localhost:8080` | `http://zac.local` |
| pabc (`podiumd.pabc.oidc.authority`) | n/a (already `http://keycloak:8080/realms/zaakafhandelcomponent/`, internal — unaffected) | unchanged |
| pabc (its own `podiumd.pabc.ingress.hosts`) | `localhost:8006`/`8000` | `pabc.local` |
| openarchiefbeheer-web (`CORS_ALLOWED_ORIGINS`, `CSRF_TRUSTED_ORIGINS`) | `http://localhost:8005,http://localhost:8004` | `http://openarchiefbeheer-ui.local,http://openarchiefbeheer-web.local` |
| openarchiefbeheer-web (`OAB_API_URL`) | `http://localhost:8004` | `http://openarchiefbeheer-web.local` |
| openarchiefbeheer-web (`FRONTEND_URL`) | `http://localhost:8005` | `http://openarchiefbeheer-ui.local` |
| openformulieren (`CSRF_TRUSTED_ORIGINS`) | `http://localhost:8007,http://localhost:8009` | `http://openformulieren-nginx.local,http://openformulieren-web.local` |

The exact `values.yaml` field path for each (`podiumd.<app>.settings.*`
nesting) is confirmed for openzaak/pabc directly; the CORS/CSRF/frontend-url
field names for openarchiefbeheer/openformulieren specifically follow the
same `settings.*` shape but get a final confirmation pass per-chart during
step 5 (when those profile groups are actually wired).

## openzaak: the "copy fake-test-document.pdf" startup step

Compose's `openzaak.local` service overrides its `command` to
`copy-test-pdf-and-start-openzaak.sh`, which copies a vendored test PDF into
`/app/private-media/uploads/2023/{10,11,12}/` (referenced by the zaaktype
fixture SQL in `06-setup-zac-config-after.sql`) before exec'ing the image's
normal `/start.sh`. The `openzaak` dependency (nested inside `podiumd`) has
its own entrypoint we don't want to fight with a `command` override, so this
becomes an **initContainer** on its pod (via its `extraInitContainers` value,
or equivalent — confirmed at implementation time) that mounts the vendored
`fake-test-document.pdf` (as a ConfigMap or small init image) and the same
persistence volume the main container uses (the one we pre-provision — see
"PodiumD's Azure-CSI storage templates" above), and copies the file into the
same three subpaths, before the main container starts normally.

## Resource footprint optimizations

Minikube is a single-node cluster with limited memory, so beyond the
already-shared Postgres/Redis/OPA-sidecar decisions above, the chart
deliberately overrides several subchart defaults that are sized for
production HA rather than a single dev node:

- **`replicaCount: 1` + `autoscaling.enabled: false` on every app nested
  inside `podiumd`** (openzaak, openklant, objecten, objecttypen,
  opennotificaties, openarchiefbeheer, openformulieren, pabc). Several of
  these default to 2+ replicas / HPA for production HA — pure waste on one
  node. This is the single broadest win since it's a uniform override
  applied identically across every dependency.
- **Wiremocks merged into one pod** — see "Wiremocks" above; cuts up to 3
  standing WireMock JVMs (~150–200MB each) down to zero marginal processes
  when `itest.enabled=true`.
- **Explicit, deliberately low JVM heap / container resource requests**,
  rather than inheriting each chart's production-sized defaults:
  - ZAC: `-Xms512m -Xmx1024m` (vs. compose's `1024m/1024m`), and no hard
    container memory limit (unlike compose's `deploy.resources.limits.memory:
    4G`) so it can burst instead of getting OOMKilled on a memory-constrained
    minikube VM.
  - Solr: `SOLR_JAVA_MEM=-Xms256m -Xmx512m` — dev only ever populates one
    trivial "zac" core.
  - Keycloak: bounded heap via `JAVA_OPTS_APPEND`; `start-dev` mode already
    avoids clustering/Infinispan overhead.
  - CPU (lower priority): `-XX:ActiveProcessorCount=2` on every JVM-based
    component (ZAC, Keycloak, Solr) so they don't auto-detect the full
    minikube VM core count and over-spawn GC/JIT threads.
- **`flower.enabled: false` everywhere** (see Dependencies section) — not
  needed for local dev and we already have a separate `metrics` profile for
  observability.
- **Per-app worker/nginx/beat pod count must match compose's actual container
  list — and the mechanism is `replicaCount: 0`, not an `.enabled` toggle.**
  Pulled and read `openzaak`'s and `openklant`'s actual `templates/
  deployment.yaml` directly: each renders **four separate, unconditional**
  `Deployment` objects from one file (main app, nginx, worker, beat) — none
  of nginx/worker/beat has an `{{- if }}` guard at all, only `flower` does
  (`{{ if .Values.flower.enabled -}}`). So there is no `worker.enabled`/
  `nginx.enabled` key to set — the only lever is each sub-component's own
  `replicaCount`, scaling it to zero pods (the Deployment/ReplicaSet objects
  still exist in the cluster, just with nothing running — functionally
  equivalent to "off" for pod-count purposes). Compose's own service list is
  the ground truth for which should be `0` vs. left at their chart default:
  - **openklant**: compose runs it as a **single bare container** — no
    `openklant-celery` service exists anywhere in `docker-compose.yaml`.
    `podiumd.openklant.worker.replicaCount: 0` and
    `podiumd.openklant.nginx.replicaCount: 0` (chart defaults are `2` and `1`
    respectively — leaving either at its default would be pure excess over
    compose, not parity).
  - **openzaak**: compose runs `openzaak-nginx` **unconditionally** (no
    `profiles:` entry — required for chunked transfer-encoding on large file
    uploads) but gates `openzaak-celery` behind `profiles: ["opennotificaties",
    "openformulieren"]`. So: `podiumd.openzaak.nginx.replicaCount: 1` (leave
    at chart default) but `podiumd.openzaak.worker.replicaCount: 0` for the
    core profile, raised back to `1` only when `opennotificaties.enabled` or
    `openformulieren.enabled` is set.
  - **openarchiefbeheer**/**openformulieren** (both profile-gated, checked at
    step 5): compose runs *both* a `-celery` and a separate `-celery-beat`
    service for each — so both `worker.replicaCount` and `beat.replicaCount`
    stay at their chart defaults when that profile is active, matching
    compose 1:1 there.
  - **opennotificaties**: compose runs one `opennotificaties-celery` (no
    separate beat service) — `worker.replicaCount` at its default,
    `beat.replicaCount: 0`, when its profile is active.
  - **objecten**: compose runs `objecten-api-celery` whenever the `objecten`
    profile itself is active (no separate beat) — `worker.replicaCount` at
    its default, `beat.replicaCount: 0` in that case.
  `flower.enabled: false` (a real toggle, unlike the others) stays as
  documented above regardless.
- **Minimum minikube VM sizing** — a rough tally of the *core* profile alone
  (ZAC's 1Gi JVM heap + WildFly overhead, Solr's ~512Mi heap + overhead,
  Keycloak, Postgres, openzaak (app+nginx), openklant, pabc-api,
  brp-personen-mock, the merged WireMock pod, office-converter) lands
  somewhere around 6–8Gi of actual memory once every container's baseline
  overhead (not just its JVM heap) is counted — comfortably more than
  minikube's own default allocation (2 CPU / 2–4Gi depending on driver/
  version). None of the optimizations above change that; they reduce
  overhead, not the fact that this is still ~11 containers. This isn't a
  chart defect — it needs documenting as a **prerequisite**, not something
  the chart can enforce: the README should say to start minikube with
  something like `minikube start --cpus=4 --memory=8192` (adjust from real
  measurements once step 4's actual `helm install` is up and pods are
  observed with `kubectl top pods`), so an undersized default minikube VM
  isn't mistaken for a broken chart when pods are actually just Pending on
  insufficient allocatable memory.

## Storage: minikube's default StorageClass

Everything that would otherwise need an Azure-specific storage class is now
either replaced with a plain single-container Deployment with its own
ordinary PVC (Redis has none needed; Postgres, Solr, Grafana each get one),
or handled by the pre-provisioned-PV/PVC hook mechanism (openzaak, openklant,
and later opennotificaties/openarchiefbeheer/openformulieren) — and these two
cases are deliberately backed differently:

- **Postgres/Solr/Grafana's own PVCs**: ordinary dynamic provisioning against
  minikube's default StorageClass, `standard` (backed by the
  `storage-provisioner` addon, hostPath-based) — `storageClassName` left
  unset (falls back to the cluster's marked-default class) or explicitly set
  to `standard`. Nothing else is racing to create a same-named object here,
  so there's no need for anything more precise.
- **The pre-provisioned PV/PVC pairs for podiumd-nested apps**: `storageClassName:
  ""` (explicit empty string) on *both* the PV and PVC, `accessModes:
  [ReadWriteOnce]`, and a plain `hostPath` volume source on the PV — see
  "PodiumD's Azure-CSI storage templates" above for why: referencing
  `standard` here would trigger *dynamic* provisioning (since it's the
  cluster default) instead of statically binding to the specific,
  fixed-name PV podiumd's own `lookup` check needs to find already existing.

Either way, nothing here ever inherits podiumd's Azure-specific
`podiumd-standard`/`managed-csi-premiumv2` defaults.

## Build order (staged, to keep review manageable)

0. Vendor every file asset listed above into
   `vendor/dimpact-zaakafhandelcomponent/...` with a `NOTES.md` recording
   where each came from — **including** patching the vendored realm JSON's
   redirect URIs/web origins (not a byte-for-byte copy) and writing the merged
   `00-create-databases.sql`/`01-seed-fixtures.sh` Postgres init scripts out of
   the three existing per-service ones. **Not yet done — next concrete step.**
1. Chart skeleton: `Chart.yaml` with the single `podiumd` dependency +
   `scripts/set-podiumd-version.sh`, `values.yaml` with the
   enable/disable/replicaCount/flower/redis/ingress overrides from the
   Dependencies section above (facts already confirmed live — this step is
   wiring known values, not discovery).
2. Core raw templates: shared Postgres (with the merged init scripts), the
   merged WireMock pod, Keycloak (with the patched realm ConfigMap), Redis,
   Solr, and the hook-annotated pre-provisioned PV/PVC pair for openzaak and
   openklant (both "core", both need the storage workaround from day one).
3. Wire the `podiumd`-nested openzaak (including its test-PDF initContainer),
   openklant, pabc, brppersonenmock, and zac: point `settings.database.*`/
   `tags.redis: false` at the shared Postgres/Redis, set
   `configuration.secrets.keycloak_client_secret` to match the vendored
   realm's client secrets, set each one's own native
   `ingress.{enabled,className,hosts,tls}` block to `traefik` + its
   `<service>.local` hostname, and apply the self-referential URL updates
   from the table above where relevant (pabc, zac).
4. Verify the stack boots on minikube and login/OIDC works end-to-end through
   `http://zac.local`.
5. Layer in optional profile groups (objecten, opennotificaties,
   openarchiefbeheer, openformulieren, metrics, itest) behind their `enabled`
   flags, each following the same wiring pattern established in step 3 —
   including their own pre-provisioned PV/PVC hooks (opennotificaties,
   openarchiefbeheer, openformulieren all have the same Azure-CSI storage
   template problem as openzaak/openklant) and the
   openarchiefbeheer/openformulieren self-referential URL updates from the
   table above, confirmed against those charts' actual `settings.*` field
   names at that point (not yet individually verified, unlike openzaak/pabc).

## Verification

Structured around the four properties a working equivalent of
`docker-compose.yaml` actually needs — not just "does it render":

- **Renders cleanly**: `helm dependency update && helm lint .`;
  `helm template podiumd-minikube .` with default values (core profile only)
  and with every profile flag turned on.
- **External reachability**: after `helm install` + adding the External
  reachability table's hostnames to `/etc/hosts` (pointed at the Traefik
  address), every URL in that table actually loads — not just `zac.local`.
  Specifically confirm `kubectl get ingress -A` lists all of them with an
  address, and that Keycloak's login redirect round-trips correctly (the
  actual end-to-end proof that the issuer-URL-consistency design works, not
  just that both services independently start).
- **Storage is persistent where needed**: `kubectl get pv,pvc -A` shows Bound
  volumes for Postgres, Solr, and (once enabled) Grafana and every
  podiumd-nested app with an `-storage.yaml` template (openzaak, openklant,
  ...) — confirm those are backed by `standard`, not left `Pending` (which
  would indicate the Azure-CSI template fired instead of ours). Then
  concretely: `kubectl delete pod` on the Postgres/Solr/an-openzaak pod and
  confirm data survives the restart (a Solr search still returns previously
  indexed results, an openzaak-uploaded test document is still present) —
  actually exercising persistence, not just checking the PVC exists.
- **Minimum pods**: `kubectl get pods` in the default (core) profile should
  show roughly Postgres + Redis + Solr + WireMock + Keycloak + zac (+OPA
  sidecar) + office-converter + openzaak (+its always-on nginx, no worker) +
  openklant (no worker, no nginx) + pabc-api + brp-personen-mock — compare
  this list directly against the per-app worker/nginx/beat audit above and
  flag any pod that audit says shouldn't be there.
- **Database/storage initialization**: `kubectl exec` into the Postgres pod
  and confirm all 9 databases exist with the right owners, the 4 PostGIS-
  dependent ones actually have the extension installed
  (`\dx` inside each), and the openzaak/openklant/openarchiefbeheer fixture
  data landed (e.g. the ZAC-test zaaktypes exist in OpenZaak's catalog) —
  the full sequence (create → wait for app migrations → seed) actually
  completing, not just the scripts existing.
- `./scripts/set-podiumd-version.sh <other-version> && helm template .`
  renders cleanly too, confirming the version-swap mechanism actually works
  end-to-end (a real test of the "easily configurable" requirement, not just
  a paper mechanism).
- Matches the compose walkthrough in
  `docs/development/installDockerCompose.md` (behavioral reference only —
  nothing in this repo reads that file at runtime).

## Status

Plan fully designed and cross-checked against live chart repos: `helm show
values`/`helm pull` against `@maykinmedia`/`@dimpact`/OCI repos for the
individual app charts, and a direct pull + template inspection of
`dimpact/podiumd` 4.8.1 itself (confirming the enable/disable defaults, the
OIDC secret auto-generation behavior, and — critically — the Azure-CSI
storage template problem and its pre-provisioned-PV/PVC-hook fix).

A subsequent desk-check against the four criteria "external reachability,
persistent storage, minimum pods, database/storage initialization" (compared
directly against `docker-compose.yaml`'s actual service list, since nothing
is deployed yet to test live) found and fixed five concrete gaps: Solr and
Grafana were missing PVCs entirely; openzaak/openklant/objecten/objecttypen
had no explicit Ingress hostname assigned (only the mechanism was described);
per-app worker/nginx/beat pod counts hadn't been audited against compose's
actual per-app container list (openklant needs both disabled entirely;
openzaak needs nginx on but worker off in the core profile); and the merged
Postgres init script could have silently failed to give 4 of the 9 databases
the PostGIS extension due to alphabetical script-ordering. All five are now
resolved in the relevant sections above, not left as open gaps.

**Step 0 (vendoring) is now done** — see `vendor/dimpact-zaakafhandelcomponent/NOTES.md`
for exact provenance of every file. Notable can  during vendoring itself:
`00-create-databases.sql` needed a 10th database (`openformulieren`, missing
from this plan's earlier "9 databases" phrasing), and the merged
`01-seed-fixtures.sh` intentionally drops the original scripts' `useradd`
calls (vestigial — Postgres's official image runs
`docker-entrypoint-initdb.d` scripts under temporarily-trusted local auth
regardless). Both are corrected in the vendored files and in `NOTES.md`.

**Step 1 (Chart skeleton) is now done** — `Chart.yaml`, `values.yaml`,
`scripts/set-podiumd-version.sh` all exist and `helm lint`/`helm template`
both pass cleanly. The version-swap script was tested end-to-end (actually
ran `helm dependency update` against a different version and back, not just
read for syntax). `charts/podiumd-4.8.1.tgz` and `Chart.lock` were originally
committed deliberately (not gitignored), matching `podiumd-infra`'s own
convention, so `helm template`/`helm install` would work offline without a
`helm dependency update` step first.

**Reversed after step 5** (`charts/*.tgz` now gitignored, `Chart.lock` still
committed): the offline-reproducibility argument no longer holds once
`scripts/provision-cluster.sh` exists and already runs `helm dependency
update` itself as part of provisioning any cluster - there's no scenario
left where having the tarball pre-committed actually saves that step. Worse,
it turned out to be the direct root cause of a real bug hit live in step 4:
Helm's own release record embeds the entire resolved chart, including this
3.87MB dependency, which exceeds Kubernetes' hardcoded 3MB API request-size
limit and is exactly why `helm install` had to be abandoned for
`helm template | kubectl apply` for the rest of this project. `Chart.lock`
stays committed - it's a small text file (name/version/repository/digest
only) with none of the tarball's downsides, genuinely useful for pinning.

Corrected two things this plan had wrong, found only by actually rendering
the chart against real values rather than reading source: there is **no**
`worker.enabled`/`nginx.enabled` toggle on the Maykin-family charts at all —
`openzaak`/`openklant`'s `templates/deployment.yaml` renders four
Deployments unconditionally (main/nginx/worker/beat; only `flower` has a real
`{{- if }}` guard) — the actual lever is scaling `replicaCount` to `0`. And
the earlier "every relevant app needs
`configuration.secrets.keycloak_client_secret`" claim was wrong — checked the
vendored realm.json directly and only `zaakafhandelcomponent`/`pabc` have
Keycloak clients at all; the others use Django's own local admin login or (for
openzaak specifically) a separate ZGW JWT mechanism unrelated to Keycloak
despite the similar-sounding secret name. Both corrected in the relevant plan
sections and in `values.yaml`.

Three more issues found only by actually rendering (not visible from reading
values.yaml alone), all fixed:
- `podiumd.zac.solr-operator.enabled` defaults to `true` in podiumd's own
  override (unlike `charts/zac`'s own quiet `false` default) — rendered a
  full `SolrCloud` + operator RBAC before being disabled explicitly.
- `podiumd.zac.opentelemetry-collector.enabled` similarly rendered a
  standing Deployment despite `charts/zac`'s own default being `false` —
  confirmed the override path via `--set` before adding it explicitly.
- `openklant`'s own `templates/ingress.yaml` hardwires its backend to the
  `<fullname>-nginx` Service specifically — scaling `nginx.replicaCount` to
  `0` for openklant (to match compose's "single bare container, no nginx")
  would have made `openklant.local` completely unreachable through this
  chart's own Ingress. Left `nginx.replicaCount` at its chart default for
  openklant; only `worker.replicaCount: 0` applies there.
- `openzaak.create_required_catalogi_job` defaults to `enabled: true` with
  literal placeholder credentials (`<openzaak_client_id>`/`<openzaak_secret>`)
  that would just fail repeatedly, and would also attempt to create its own
  test zaaktype/catalog that could conflict with the vendored SQL fixtures
  which already seed this exact data — disabled explicitly.

Current rendered output (core profile, default values): 12 Deployment objects
(3 scaled to 0 replicas: `openklant-worker`, `openzaak-worker`,
`openzaak-beat`), 4 Ingress (zac/openzaak/openklant/pabc `.local` hosts all
present), 4 Job + 2 CronJob, 2 PersistentVolume + 2 PersistentVolumeClaim
(still podiumd's own Azure-CSI ones for openzaak/openklant — expected until
step 2's pre-provisioned-hook fix lands).

**Step 2 (core raw templates) is now done**: `templates/postgres/` (Deployment
+ Service + PVC + two ConfigMap groups — one for the merged init scripts via
`.Files.Glob`, one per app for the vendored fixture SQL), `templates/redis/`,
`templates/keycloak/` (Deployment + Service + Ingress + realm ConfigMap),
`templates/solr/` (Deployment with a `chown`-fixing initContainer, matching
compose's own root/chown dance, + PVC + Service + Ingress), `templates/wiremock/`
(the merged pod, brp-personen-wiremock's 3 mappings mounted via `subPath` —
see correction below), and `templates/storage-hooks.yaml` (the
pre-provisioned PV/PVC mechanism from the Dependencies section, written as a
single `range` over all five possible apps gated on each one's own
`podiumd.<app>.enabled`, so turning on a profile flag later needs no template
changes).

Also fixed: `01-seed-fixtures.sh` (vendored in step 0) unconditionally
backgrounded all three seed loops, but `openarchiefbeheer` isn't deployed in
the core profile — its loop would have polled forever for migrations that
would never happen. Added an env-var guard
(`SEED_OPENARCHIEFBEHEER`, driven by this chart's own
`openarchiefbeheer.enabled` flag) so it only backgrounds when that profile is
actually active.

One correction found only by reasoning through WireMock's actual file-loading
behavior (not caught by rendering, since `helm template` can't detect a
runtime-only bug like this): WireMock's file-based mapping loader only scans
**flat files** directly in `mappings/`, it does not recurse into
subdirectories. The initial draft mounted the whole ConfigMap as one
subdirectory (`mappings/brp-personen/`), which would have silently loaded
zero mappings. Fixed by mounting each mapping file individually via `subPath`
straight into `mappings/` — the same approach step 5 will need for the three
itest-only mapping sets sharing this one pod.

Verified via `helm template` that the pre-provisioned PV/PVC names match
podiumd's own exactly (`default-openzaak`/`default-openklant` for PVs,
`openzaak`/`openklant` for PVCs) — the necessary precondition for the
lookup-skip mechanism to work. `helm template` can't exercise the actual live
`lookup()` skip behavior itself (no live cluster during a dry-run render) —
that's confirmed for real in step 4, on an actual minikube cluster.

Next step: build order step 3 (wire the podiumd-nested core apps' remaining
settings — this was largely already done in step 1's `values.yaml`, so step 3
is mostly the openzaak test-PDF initContainer plus a final pass confirming
everything boots together).

**Step 3 is now done.**

The test-PDF mechanism turned out simpler than planned: checked the actual
bundled `openzaak` chart's `deployment.yaml` directly and it has **no**
`initContainers`/`extraInitContainers` support at all — but it does have
`extraVolumes`/`extraVolumeMounts` (real, `tpl`-rendered extension points).
Vendored `fake-test-document.pdf` (missed in step 0 — added now, as a
`binaryData` ConfigMap via `.Files.Get | b64enc`) and mounted it three times
via `subPath` directly at the three target paths inside the existing
`/app/private-media` volume — no initContainer needed at all.

Then ran a systematic check: extracted every env var name `docker-compose.yaml`
sets for `zac`/`openklant`/`pabc` and diffed against what actually renders,
rather than trusting step 1's values.yaml was complete. Found and fixed four
real gaps this way:
- `BRON_ORGANISATIE_RSIN`/`VERANTWOORDELIJKE_ORGANISATIE_RSIN` were entirely
  missing from step 1 (`organizations.bron.rsin`/`organizations.
  verantwoordelijke.rsin`) — silently defaulted to `"000000000"`.
- `openklant.settings.secretKey` was left at its empty-string chart default —
  now set to `openZaakSecretKey`, matching compose exactly (yes, compose
  really does reuse openzaak's own secret key literally there — a
  copy-paste artifact in compose itself).
- `openklant.settings.cache.default`/`.axes` were missing entirely (only
  `celery.brokerUrl`/`.resultBackend` had been set in step 1) — checked the
  chart's own `configmap.yaml` directly and confirmed `tags.redis: false`
  routes `CACHE_DEFAULT`/`CACHE_AXES` through these fields specifically, not
  through `celery.*` — would have pointed Django's cache backend at nothing.
- `pabc.settings.oidc.requireHttps` defaults to `true` — would have rejected
  every token from our HTTP-only Keycloak outright, breaking PABC's login
  entirely. Set to `false`, matching compose's own `Oidc__RequireHttps:
  "false"`.

Also confirmed two things that look like gaps but aren't fixable and are
being accepted as-is, both tied to the exact zac chart version (1.0.251)
podiumd 4.8.1 bundles — verified directly against that bundled chart's own
templates, not the current (newer) `charts/zac` in
`dimpact-zaakafhandelcomponent`:
- `auth.enablePkce` is a silent no-op — the bundled version's `config.yaml`
  has no `AUTH_ENABLE_PKCE` line at all (a newer feature not present in this
  older, version-locked chart). Left set anyway — harmless, and takes effect
  automatically if a future podiumd version bundles a newer zac chart.
- `OTEL_SDK_DISABLED` is hardcoded `"false"` with no override, and
  `OTEL_EXPORTER_OTLP_ENDPOINT` defaults to a nonexistent collector service
  (disabled above). ZAC's JVM will harmlessly retry failed trace exports in
  the background — noisy log warnings, no functional impact, no values-level
  fix exists for this specific chart version.

Next step: build order step 4 (verify the stack actually boots on a real
minikube cluster and the login/OIDC flow works end-to-end through
`http://zac.local` — the first point in this project where anything gets
deployed to a live cluster rather than just rendered).

**Step 4 is now done**: deployed live to a real minikube cluster (via
`helm template | kubectl apply`, not `helm install` — see below for why),
all 14 core-profile pods reached `Running`/`Ready`, and the full OIDC login
flow was verified end-to-end through `http://zac.local` by replaying the
browser's redirect chain with `curl` (cookie jar across hops): unauthenticated
GET → 302 to Keycloak → login form (200) → credential POST → 302 with an
authorization code → ZAC's own callback → final `200` on `zac-root`, the real
Angular app shell, not the "Geen toestemming" (403) page. Confirmed with two
different vendored test users (`raadpleger1newiam`, then
`beheerder1newiam` after the PABC mapping-data fix below).

Getting there took far more than a clean `helm install` - every fix below was
found by actually watching pods fail live, not by re-reading values.yaml:

- **Cluster infra, not the chart**: the local `helm` binary (v3.9.0) couldn't
  parse the latest Traefik chart (needs Go 1.18+ template `break`) - pinned
  Traefik to `--version 34.4.0` instead. Minikube's inner Docker has zero
  network access even for `gcr.io/google-samples/hello-app` - every image
  needed a host-side `docker pull` + `minikube image load` instead of
  in-cluster pulls. Attempting to raise the Kubernetes API server's request
  size limit (`--extra-config=apiserver.max-request-bytes=...`, to work
  around Helm's release record embedding the whole 3.87MB vendored
  `podiumd-4.8.1.tgz`) crash-looped the whole control plane, since that flag
  was **removed** in Kubernetes v1.35.1 - recovered via a direct
  `kube-apiserver.yaml` manifest edit + `kubeadm init phase addon all` to
  restore CoreDNS/kube-proxy, then abandoned `helm install` for
  `helm template | kubectl apply` for the rest of this step (the 3MB limit is
  a hardcoded constant in this Kubernetes version, no flag exists at all).
  Consequence: Helm hook/`lookup()` semantics needing a live release
  (`storage-hooks.yaml`'s whole PV/PVC pre-provisioning mechanism) don't fire
  under `kubectl apply` - worked around by applying those specific objects
  first and relying on Kubernetes' own immutable-spec protection to reject
  podiumd's competing Azure-CSI objects on every subsequent apply (the
  resulting "Forbidden: spec is immutable" errors are expected, not
  failures).
- **`SOLR_PORT` service-link collision**: Kubernetes auto-injects
  `<SERVICE_NAME>_PORT` env vars for every Service in the namespace: Solr
  crashed parsing the injected `tcp://10.x.x.x:8983` as its own `SOLR_PORT`
  config value. Fixed with `enableServiceLinks: false` on every raw pod
  template (postgres, redis, keycloak, solr, wiremock) as a class fix, not
  just for Solr.
  `command: ["solr-precreate", "zac"]` (matching compose exactly) with
  `podiumd.zac.solr.createZacCore: false`.
- **Solr readiness probe flakiness**: cold TCP connections to Solr measured
  ~2s live (kubelet's HTTP prober opens a fresh connection per probe, no
  keep-alive reuse), but the probe never set an explicit `timeoutSeconds`,
  defaulting to Kubernetes' built-in 1s - every probe attempt was destined to
  time out even though the app itself always responded successfully. Fixed
  with `timeoutSeconds: 5` on Solr's readinessProbe. Under genuine node
  resource contention (multiple JVMs booting concurrently, load average 6+,
  active swapping) this still occasionally flaps, but resolves itself once
  concurrent boot activity settles - not a probe misconfiguration at that
  point, just a genuinely loaded single-node VM.
- **Five digest-qualified image references failed to pull**
  (`nginxinc/nginx-unprivileged`, `ghcr.io/infonl/zaakafhandelcomponent`,
  `gotenberg/gotenberg`, `openpolicyagent/opa`, `curlimages/curl`): kubelet's
  exact-reference matching for `IfNotPresent` doesn't treat a tag-only
  loaded image as satisfying a `repo:tag@sha256:digest` reference, so it
  always attempts a live pull, which then fails (no network in-cluster).
  Fixed with explicit tag-only overrides for each field
  (`podiumd.zac.image.tag`, `.global.curlImage.tag`, `.opa.image.tag`,
  `.office_converter.image.tag`, `podiumd.openzaak.nginx.image.tag`,
  `podiumd.openklant.nginx.image.tag`). Also found `podiumd.zac.nginx.enabled:
  true` is podiumd's own production-specific override (the underlying zac
  chart's own default is `false`, matching compose's single-container
  architecture) - disabled explicitly, which also sidesteps that image's
  digest problem entirely.
- **`openzaak-config`/`openklant-config` Jobs failing "No steps enabled,
  aborting"**: with no `configuration.data` set for either app (matching
  compose, which doesn't use django-setup-configuration for them at all), the
  underlying management command treats "nothing to do" as an error. Fixed
  with `configuration.job.enabled: false` for both.
- **openzaak `SECRET_KEY` missing**: `podiumd.openzaak.settings.secretKey`
  was left unset in step 3's pass (openklant's had already been fixed) -
  `ImproperlyConfigured: SECRET_KEY must not be empty` on every request.
  Fixed with `secretKey: openZaakSecretKey`, matching compose's own
  (copy-pasted) literal value for both apps.
- **openzaak's fixture-seeding script polling forever**: the vendored
  `01-seed-fixtures.sh` waits for `accounts_user` with `username='admin'`
  before applying openzaak's SQL fixtures (the ZGW API client credentials ZAC
  itself needs), but nothing in this chart ever creates that admin user -
  compose sets `OPENZAAK_SUPERUSER_USERNAME`/`_PASSWORD`/`_EMAIL` for exactly
  this, which step 3 missed entirely. Fixed with
  `podiumd.openzaak.configuration.superuser.{username,password,email}`
  (verified against the chart's own `secret.yaml`/`configmap.yaml` templates
  - this is a *different* `configuration.*` block than the
  `configuration.job` one already disabled above). Since Postgres only runs
  `docker-entrypoint-initdb.d` once per PVC lifetime and the earlier cluster
  incident had killed the backgrounded seed script mid-flight on an already-
  initialized data directory, the fixture SQL had to be re-run manually
  against the live Postgres pod once the admin user finally existed, rather
  than relying on a fresh pod restart to retry it.
- **PABC readiness check permanently `DOWN`**: `PabcClientHeadersFactory`'s
  companion object reads `pabc.api.key` via MicroProfile Config at
  class-init time - a missing value throws once and Java caches the failure
  forever as `Could not initialize class ...` on every later use. Fixed with
  `podiumd.zac.pabcApi.apiKey: zac-test-api-key`, matching
  `podiumd.pabc.settings.apiKeys` and compose's own `.env.example` default
  (both sides of this API key were previously only half-configured - PABC's
  side had the right value already, ZAC's side was empty).
- **`openzaak.local`/`openklant.local` returning Django's own 400
  DisallowedHost page**: the chart's default `ALLOWED_HOSTS` only covers the
  in-cluster fullname/namespace-qualified name (sufficient for ZAC's own
  backend calls via Service DNS), never the Traefik Ingress hostname. Fixed
  with `settings.allowedHosts: <app>.local` on both.
- **Every login rejected with `invalid_request: Missing parameter:
  code_challenge_method`**: the vendored realm's `zaakafhandelcomponent`
  client requires PKCE, but PKCE support in ZAC itself is unreleased (see the
  `auth.enablePkce` comment in `values.yaml` and
  `vendor/dimpact-zaakafhandelcomponent/NOTES.md`'s PKCE note) - our pinned
  `podiumd.zac.image.tag: "5.0.1"` predates it. A first attempt to inject
  `AUTH_ENABLE_PKCE=true` via a Helm post-renderer
  (`scripts/post-render.py`, since the chart exposes no values field for it)
  confirmed the image's bundled `oidc.json` has no matching field at all -
  reverted that script since it was a genuine no-op. Fixed instead on the
  Keycloak side: patched the vendored realm's
  `pkce.code.challenge.method` from `"S256"` to `""` for this one client
  (`account-console`/`security-admin-console` untouched). Realm re-import on
  pod restart does **not** overwrite an already-existing realm, so the
  live Keycloak client also needed a direct Admin REST API `PUT` to take
  effect immediately without wiping all other realm data.
- **Every authenticated user rejected with "Geen toestemming" (403), even a
  `beheerders-elk-domein` group member**: PABC, not Keycloak group/role
  membership directly, is ZAC's actual source of truth for authorization
  decisions - and nothing in this chart ever seeded PABC's own
  application/role/domain/mapping data. Compose's `pabc-migrations` container
  mounts exactly this via `JSON_DATASET_PATH`
  (`scripts/docker-compose/imports/pabc-database/json-mapping/
  pabc-mapping-data.json`), which step 0's vendoring pass missed entirely
  (it's data for a *migration job*, not an app config file, so it didn't fit
  the categories vendored back then). Fixed by vendoring the file
  (`vendor/dimpact-zaakafhandelcomponent/pabc/pabc-mapping-data.json`), adding
  a ConfigMap for it (`templates/pabc/configmap-mapping-data.yaml`), and
  wiring it into the migrations Job via the chart's own
  `migrations.dataSetPath`/`extraVolumes`/`extraVolumeMounts` fields (exactly
  the mechanism the chart's own values.yaml documents for this). Since the
  migrations Job's name is pinned to `{{ .Release.Revision }}` (which
  `helm template` always renders as `1`, having never run a real
  `helm upgrade`), re-running it after the values change required manually
  deleting the old completed Job first.

  **Found live afterward (post step-5), confirmed by direct test**: this
  Job is not idempotent - its container clears PABC's database before
  reloading the vendored seed dataset, every time it runs. Re-deleting and
  reapplying it (the exact manual step used above and again for the
  image-tag fix in step 5) silently wipes and reseeds PABC's tables even if
  they already hold the correct data (or, in a real environment, anything
  added since). `scripts/apply-pabc-migrations.sh` is now the one place
  this Job should ever be (re)created - it checks PABC's `mapping` table
  first and refuses to proceed unless it's empty or `--force` is passed,
  replacing the ad-hoc `kubectl delete job` + `kubectl apply` pattern used
  twice above.

All fixes are committed in `values.yaml`/`templates/`/`vendor/` (nothing left
as a live-cluster-only patch except the Keycloak Admin API PKCE call above,
which only affects this specific already-running cluster's live data, not the
chart - a fresh `helm install` picks up the realm-JSON fix directly instead).

Next step: build order step 5 (layer in the optional profile groups -
objecten, opennotificaties, openarchiefbeheer, openformulieren, metrics,
itest - each following step 3's wiring pattern, not yet individually
verified the way the core profile now has been).

**Step 5 is now done** (values.yaml/templates wiring + `helm lint`/`helm
template` verification with every profile flag on at once - not yet a live
minikube deploy the way step 4 was for the core profile; that's the natural
next verification pass, not yet done).

Researched each remaining subchart directly (objecten/objecttypen,
opennotificaties/openforms, openarchiefbeheer, plus the vendored metrics/itest
assets) before wiring anything, the same way step 1 researched openzaak/pabc -
this caught several real chart quirks that reading values.yaml alone would
have missed:

- **objecttypen** is fully stateless (no worker/beat/flower/persistence at
  all) - only objecten itself has a real celery worker and its own PVC.
  `create_required_objecttypen_job` (podiumd's own override, enabled by
  default with placeholder credentials) has the same problem as openzaak's
  `create_required_catalogi_job` - disabled for the same reason.
- **openarchiefbeheer is genuinely 5 Deployments** (main/nginx/worker/beat/
  flower), not the 2 ("web"/"ui") the plan's compose-derived naming implied -
  nginx serves the SPA static files AND proxies `/api/` to the backend from
  the *same* container, and there is only **one** native Ingress, routing
  exclusively to nginx. Reproducing the two compose hostnames
  (`-web.local`/`-ui.local`) means two `host` entries in that single
  `ingress.hosts` list, both hitting the same nginx, plus both hostnames in
  `settings.allowedHosts` (feeds both Django's ALLOWED_HOSTS and nginx's own
  `server_name`).
- **openarchiefbeheer needs a two-file custom-settings workaround**, mirroring
  openzaak's test-PDF initContainer trick from step 3: compose overrides
  `DJANGO_SETTINGS_MODULE` to a vendored `docker_no2fa.py` file purely to
  disable enforced two-factor auth on the admin login form (the only
  DISABLE_2FA-reading dev settings module pulls in django-debug-toolbar,
  which isn't installed in the production image) - vendored the file,
  mounted via the same `extraVolumes`/`extraVolumeMounts` + small ConfigMap
  pattern, and set `settings.djangoSettingsModule` to point at it.
  Also vendored (and lightly patched - `openzaak.local:8000` → `openzaak`)
  compose's `data.yaml` into `configuration.data`, giving openarchiefbeheer
  the same ZAC-client ZGW-consumers config compose provides via its
  `openarchiefbeheer-web-init` container.
- **opennotificaties needs RabbitMQ** - the only app here whose
  `settings.celery.brokerUrl` points at anything other than the shared Redis
  (`amqp://guest:guest@rabbitmq:5672//`, matching compose exactly). No
  rabbitmq raw template existed yet - added one
  (`templates/rabbitmq/deployment.yaml`), gated on
  `podiumd.opennotificaties.enabled` (openformulieren's own profile never
  actually uses rabbitmq itself - it only pulls in opennotificaties
  transitively per compose's profile list, so gating on that one flag alone
  is correct and sufficient).
- **A real, reproducible typo bug in podiumd's own bundled charts**: found on
  openarchiefbeheer first (`configmap.yaml` reads
  `.Values.settings.celery.resultBackendl`, note the trailing "l" - but
  `values.yaml` itself declares the correctly-spelled `resultBackend`),
  then confirmed the *same* typo also affects **openklant** (already
  deployed as a core app since step 3/4!), **objecten**, and **openforms**.
  Fixed on all four by setting both the correctly-spelled and typo'd key to
  the same value, so it works regardless of which the template actually
  reads. openklant's case is currently a no-op in practice (its celery
  worker is disabled, so nothing reads the result backend), but fixed
  anyway for correctness/future-proofing.
- **opennotificaties has an even less obvious variant of the same class of
  bug**: `CELERY_RESULT_BACKEND` is defined *twice* on this one chart - once
  in `configmap.yaml` (reading `settings.celery.resultBackend`, correctly
  spelled) and once in `secret.yaml` (reading a completely different,
  undocumented field, `settings.messageBroker.celeryResultBackend`). Both
  render the same env var name via `envFrom` on the same container: whichever
  Kubernetes resolves last wins, so both fields now carry the same value
  rather than depending on that ordering. Also found live: `PUBLISH_BROKER_URL`
  *does* have a real dedicated field (`settings.celery.publishBrokerUrl`,
  in `secret.yaml`) - an early draft of this wiring assumed it didn't exist
  and reached for the generic `extraEnvVars` passthrough instead; corrected
  to use the real field, and confirmed `RABBITMQ_HOST` genuinely has no
  field anywhere in this chart (and isn't needed - the app never reads it,
  the full connection strings already carry everything required).
- **`CACHE_OIDC` unconditionally rendered on two charts** (objecten,
  opennotificaties) with no `{{- if }}` guard at all - compose never sets an
  equivalent env var for either app, and leaving `settings.cache.oidc` unset
  let podiumd's own untouched production default
  (`redis-ha-master.podiumd.svc.cluster.local:...`) leak through into an
  otherwise fully-parameterized manifest. Caught by grepping the fully
  rendered manifest for `redis-ha-master`/`.podiumd.svc.cluster.local`/
  `azurecr.io` across every profile at once after finishing the "known"
  wiring - worth repeating as a check any time a new app is wired in, since
  it catches exactly this class of "forgot one field" leak that reading
  values.yaml alone won't reveal.
- **Tempo's OTLP listener needs `0.0.0.0:4317`, not `tempo:4317`** - compose's
  vendored `tempo.yaml` binds to the hostname `tempo`, which resolves to the
  container's own IP there (bindable). In Kubernetes, `tempo` resolves to the
  Service's ClusterIP instead, which isn't a local interface inside the pod -
  binding would fail. Patched in the vendored copy.
- **Prometheus's scrape target needed repointing** from compose's
  `host.docker.internal:9990` (a host-level port mapping that doesn't exist
  in-cluster) to a small extra Service, `zac-admin`, added specifically
  because zac's own Service (rendered by the podiumd dependency) only
  forwards its app port (80) - Kubernetes lets multiple Services select the
  same pods, so this reaches the WildFly management port (9990) the
  container already exposes without needing to touch the zac chart's own
  Service definition at all (which has no `extraPorts`-style field to do
  that anyway).
- **ZAC's OTEL_EXPORTER_OTLP_ENDPOINT gap from step 3 is now actually fixed**,
  not just documented as accepted: step 3 found the bundled zac chart
  (1.0.251) hardcodes tracing on with no way to disable it, defaulting to a
  nonexistent `<release>-opentelemetry-collector:4317`. Now that a real
  otel-collector exists, `opentelemetry_zaakafhandelcomponent.endpoint` (a
  values field that was already there, just unused) points traces at it
  directly - metrics.enabled=false still leaves this pointed at nothing
  (same harmless-retry behavior as before), but metrics.enabled=true now
  actually works.
- **WireMock's `__files` directories were never mounted at all before this
  step** - the existing `mappings/`-only subPath pattern from step 2 didn't
  need it since brp-personen-wiremock genuinely has zero `__files` content,
  but smartdocuments/kvk/bag all do (including one binary `.docx` in
  smartdocuments's set, needing `binaryData` rather than `.AsConfig`'s
  plain-text `data`). Extended the same per-file subPath pattern to cover
  both directories for all three itest-only sets.

**Explicitly out of scope, not silently dropped** - each of these is a
custom one-shot demo/fixture-seeding container in compose
(`objecten-api-import`, `objecttypes-api-import`, `opennotificaties-init`,
`openformulieren-init`) running the app image's own `init.sh` or a bespoke
multi-step shell script against custom-vendored fixture data, not the
generic `configuration.data`/django-setup-configuration mechanism the other
apps use - replicating them would mean vendoring several more
fixtures/init-script directories and writing custom Helm Jobs per app,
materially larger than "wire this profile's settings" (step 3's scope for
this step). Each of these apps still boots, migrates, and is reachable via
its own Ingress hostname without them - only the specific demo/test data
those containers seed is missing (openforms's own admin superuser *is*
still created, via `configuration.superuser`, just without the BRP service
link / klantinteracties API group / demo form import).

Next step: a live minikube verification pass for these six profile groups,
following step 4's pattern (deploy, watch pods, check reachability) - not
yet done for anything beyond the core profile.

**Live verification of step 5 is now done**, on the same running cluster
from step 4 (all core pods still healthy throughout, no regression). All 168
new/changed objects applied cleanly via `kubectl apply` (plus the same 12
expected "immutable spec" errors for the 6 apps now covered by the
storage-hook workaround), every pod reached `Running`/`Completed`, and all 9
new Ingress hostnames plus the 5 core ones responded correctly. Found and
fixed five more real, live-only issues:

- **Five apps were running the wrong image version** entirely -
  `values.yaml` never set `image.tag` for objecten/objecttypen/
  opennotificaties/openarchiefbeheer/openformulieren at all, so each
  silently used whatever the bundled chart's own default happened to be
  (objecten 3.6.0 vs compose's 3.6.1; opennotificaties 1.16.0 vs 1.15.0;
  openforms 3.4.9 vs 3.5.4 - three of these were also still
  digest-qualified, failing to pull in-cluster the same way zac's image did
  in step 4). Fixed by setting every one explicitly, pulling + loading all
  12 net-new images (all missing from minikube's cache, same as every
  image in step 4) - one `minikube image load` failed with "no space left
  on device" from running 12 in parallel and needed a sequential retry
  after clearing stale audit logs from `/tmp`.
- **A permission problem the openzaak/openklant/openarchiefbeheer apps
  never hit**: openformulieren's own entrypoint script `cp -r`s built-in
  static assets into `/srv/static/` (a mount backed by our hostPath PVC) on
  every boot, and this chart has no initContainer field at all to chown it
  first. Kubernetes' own `fsGroup: 1000` podSecurityContext (already the
  chart's default) does **not** reliably apply to bare hostPath-sourced
  PVs - confirmed live, the directory stayed `root:root` after mount. Fixed
  generally, not just for this one app: added a `storage-permissions-fix`
  Job to `storage-hooks.yaml` that `chmod -R 0777`s every enabled app's
  hostPath volume once, before the main manifest applies (applied as part
  of the same pre-step that already creates the PV/PVC pairs) - covers any
  future app hitting the same class of problem, not just openformulieren.
- **`opa-tests` failed with spurious "multiple default rules" errors**:
  mounting the whole policies ConfigMap as one directory let `opa test`'s
  own recursive directory walk see each `.rego` file three times
  (Kubernetes ConfigMap volumes expose every file through the visible
  name, a `..data` symlink target, and a timestamped directory - `opa
  test` doesn't know to skip the hidden ones). Fixed with the same
  per-file `subPath` mounting pattern already used for wiremock's
  mappings - one real file per mount point, no symlink structure left for
  the directory walk to trip over. Confirmed passing after the fix:
  **261/261**.
- **`rabbitmq`'s readiness probe** hit the same default-`timeoutSeconds`
  problem as Solr's did in step 4 (`rabbitmq-diagnostics -q ping` timing
  out after the default 1s) - fixed the same way, `timeoutSeconds: 5`.
- **A stale `openarchiefbeheer-config` Job** (created before the image-tag
  fix landed, and Jobs are immutable like `pabc-migrations-1` was in step
  4) needed manual deletion to pick up the corrected image on the next
  apply.

Confirmed working end-to-end, not just "pods are Running": Grafana's own
`/api/datasources` lists both Prometheus and Tempo, and Prometheus's own
`/api/v1/targets` shows both scrape targets (`zac-admin:9990/metrics`,
`tempo:3200/metrics`) reporting `health: up` - the whole zac→otel-collector
wiring and the new `zac-admin` Service both actually work, not just render.
openformulieren's own root path (`/`) returns a real, app-rendered 403 (not
an infra-level block) - expected given no demo form was ever imported
(documented scope decision above); its actual admin login page
(`/admin/classic-login/`) returns `200` normally.

Next step: none required for the six profile groups themselves - all now
verified live. Remaining open items are the explicitly-scoped-out
demo/fixture-seeding gaps noted above, should a fuller compose-parity pass
ever be wanted.

**Found afterward, a real design flaw**: nearly every `image.tag` override
added across steps 3-5 to work around digest-qualified images failing to
pull in-cluster (no network access - see step 4's own note on this) was
hardcoded to a *specific version string*, not just "whatever the chart's
bundled default already is, minus the digest." That's fine as long as
`podiumd`'s own bundled subchart versions never change - but
`scripts/set-podiumd-version.sh` exists specifically so they can. Audited
every `tag:` line in `values.yaml` against its own original comment and
found three genuinely different categories tangled together:

- **Pure digest-strips** (10 of them: zac, curlImage, opa, office_converter,
  openzaak's nginx, openklant's nginx, objecttypen, openarchiefbeheer +
  its nginx, openformulieren's nginx) - the hardcoded tag was always just
  whatever the chart's bundled default happened to be. Removed the
  hardcoded tags entirely; added `scripts/lib/strip-image-digests.py`, a Helm
  post-renderer that strips any `@sha256:...` suffix from every image
  reference in the fully-rendered manifest, regardless of what tag it's
  attached to. This now needs piping into every `helm template | ... |
  kubectl apply` invocation project-wide (not just an optional extra step).
- **Redundant with podiumd's own pin** (pabc's image/migrations/waitFor tags,
  all `"1.1.0"`/`"v2.0"`) - these were coupled with a *repository* override
  (escaping podiumd's private, IP-restricted ACR redirect) and the tag
  values happened to exactly match podiumd's own already-pinned defaults
  for those same fields. Removed the redundant `tag:` lines, keeping only
  `repository:` - Helm's own values-merge now inherits whatever tag
  podiumd's own value currently specifies for each field.
- **Genuine, intentional version pins** (4 of them: openzaak 1.29.1,
  objecten 3.6.1, opennotificaties 1.15.0, openformulieren 3.5.4) - these
  really do need to stay hardcoded regardless of which podiumd version is
  selected, for real functional reasons (schema compatibility with vendored
  fixture SQL, or matching `docker-compose.yaml`'s own pinned version
  exactly) having nothing to do with digest-pull avoidance. Left as-is, with
  `scripts/set-podiumd-version.sh`'s own usage comment now pointing at all
  four so a future version swap prompts re-checking whether each is still
  correct (still diverges from the new version's bundled default in the
  same way, now redundant because the new default already matches, or
  genuinely needs updating).

Verified the fix actually solves the problem it claims to, not just that it
renders: swapped to `podiumd` 4.7.8 via `set-podiumd-version.sh` (with `zac`
temporarily disabled - that version's bundled `zac` subchart needs a
different values schema entirely, an unrelated pre-existing limitation of
version-swapping this chart, not something this fix causes or could fix)
and confirmed live that `nginx-unprivileged` really does differ between
podiumd releases (`1.30.2` at 4.7.8 vs `1.31.1` at 4.8.1) - with the
hardcoded override removed, the chart now correctly picks up whichever
version the selected podiumd release actually bundles, where before it
would have stayed silently pinned to `1.31.1` regardless. The four genuine
version pins correctly stayed fixed at both versions, as intended. Switched
back to 4.8.1 (the version verified live throughout this project),
confirmed the post-render-stripped manifest resolves to the exact same tags
as before this fix (zero pod restarts on re-apply), and re-ran the full
pytest suite (41/41 still passing).

Also fixed `scripts/provision-cluster.sh`'s own image pre-load list, which
had the identical staleness problem in a different guise: a hardcoded
`IMAGES` array that would pre-load the *previous* podiumd version's set of
images after a version swap, potentially missing whatever the newly
selected version actually needs. Replaced it with the same
render-with-every-profile-on-then-strip-digests derivation used to prove
the values.yaml fix above, run fresh every time the script executes -
confirmed it derives the same 29 images either way, and that
`helm dependency update` now has to run *before* that derivation (moved
up from step 4 to step 3 in the script), since deriving the image list
needs the podiumd chart tarball to already be present.

**Added `scripts/deploy.sh`** - the "render + apply the chart" step
`provision-cluster.sh`'s own final message pointed at, previously a bare
`helm template | strip-image-digests.py | kubectl apply` command typed by
hand throughout steps 4-5 (plus a separate, easy-to-forget earlier apply of
just `templates/storage-hooks.yaml` first, for the reasons explained in
that file's own comments). Defaults to the core profile only (matching
`values.yaml`'s own default); `--full` enables every optional profile.
Classifies the expected "spec is immutable" PV/PVC errors (computed from
the same render, not a hardcoded count, so it's correct regardless of
which profiles `--full` or plain `--set` flags select) as success rather
than a failure needing investigation.

Found live while testing it against both modes on the already-`--full`-deployed
cluster: `storage-hooks.yaml`'s own `storage-permissions-fix` Job (added in
step 5's live-verification pass, alongside the PV/PVC pairs) has a volume
mount list that depends on which profiles are enabled - switching between
`--full` and the default mode on a cluster already deployed the other way
hits Job immutability head-on ("field is immutable"), aborting the whole
script under `set -e`. Fixed by having `deploy.sh` unconditionally delete
and recreate this one Job every run, before applying anything else -
unlike `pabc-migrations` (see `scripts/apply-pabc-migrations.sh`'s own
guard for why *that* one specifically must never be recreated blindly),
this Job only ever runs an idempotent `chmod`, so there's nothing it could
lose by being recreated freely.

**Found live: `opennotificaties-worker` restarting every ~8 minutes**,
visible only as a recurring liveness-probe kill/restart cycle, not an
obvious crash - traced to two independent, stacked bugs:

1. Kubernetes' legacy "service links" feature auto-injects a
   `<SERVICE_NAME>_PORT`-style env var for every Service in the namespace
   into every pod. The worker's image bundles its own
   `/wait_for_rabbitmq.sh` entrypoint script (run before celery ever
   starts), which expects `RABBITMQ_PORT` to be a bare port number - it
   got the injected `tcp://10.96.128.255:5672` instead, and
   `nc -vz $rabbit_host $rabbit_port` rejected it outright
   ("port number invalid"), so the worker process never started at all.
   Same root cause already fixed once for Solr's `SOLR_PORT` in step 4 -
   generalized this time into a universal Helm post-renderer,
   `scripts/lib/disable-service-links.py`, chained into `deploy.sh`'s
   `render()` after `strip-image-digests.py`, setting
   `enableServiceLinks: false` on every Deployment/StatefulSet/
   DaemonSet/CronJob pod spec regardless of which chart the object came
   from (none of the podiumd-nested charts expose this as a values.yaml
   field, so there's no override point to fix chart-by-chart). Deliberately
   excludes bare `Job`: a Job's `spec.template` is immutable once created,
   and patching it here broke `kubectl apply` outright on
   `pabc-migrations-1` (protected from casual recreation on purpose - see
   `apply-pabc-migrations.sh`) the first time this was tried with `Job`
   included.
2. With the injected variable no longer in the way, the *same* wait
   script's own hardcoded fallback defaults
   (`rabbit_host=${RABBITMQ_HOST:-localhost}`,
   `rabbit_port=${RABBITMQ_PORT:-5672}`) turned out to still be in play -
   `values.yaml`'s `podiumd.opennotificaties` block had a comment
   incorrectly claiming `RABBITMQ_HOST` wasn't needed, on the reasoning
   that `CELERY_BROKER_URL`/`PUBLISH_BROKER_URL` already carry the full
   connection string. True for the Django app container, wrong for the
   worker: its wait script reads `RABBITMQ_HOST`/`RABBITMQ_PORT`
   completely separately, before celery (and therefore before either of
   those settings) is ever consulted. Fixed by adding both as
   `extraEnvVars` (`RABBITMQ_HOST=rabbitmq`, `RABBITMQ_PORT="5672"` -
   no dedicated values.yaml field exists for either on this chart).

Verified live: after both fixes, the worker's log shows
`Connection to rabbitmq (10.96.128.255) 5672 port [tcp/amqp] succeeded!` →
`RabbitMQ is up.` → `celery@... ready.`, restart count staying at 0.

**Found live while verifying the above, unrelated second bug: RabbitMQ
itself was being OOMKilled** (`exitCode: 137`, `reason: OOMKilled`) under
completely normal steady-state load - just `opennotificaties` and its one
worker connected, no traffic spike needed. Its container memory limit was
256Mi; RabbitMQ's own memory high watermark defaults to 40% of what it
reads as the container's available memory, so 256Mi only gave it roughly
100MB of actual working room once the Erlang VM's own baseline overhead is
subtracted. Raised the limit to 512Mi in `templates/rabbitmq/deployment.yaml`.
Every worker that depends on RabbitMQ reconnects simultaneously each time
it dies, which plausibly contributed to the wider resource pressure seen
this session (see below) rather than being purely a symptom of it.

**Found live, separately and more severely: the whole minikube Docker
container hit its own memory limit** while iterating on the two fixes
above (several `deploy.sh --full` re-applies in quick succession, each
restarting many Deployments at once) - load average climbed past 900,
`kubectl`/`minikube ssh` both became unresponsive with TLS handshake
timeouts, and `docker stats` showed the `minikube` container itself at
728% CPU / 7.799GiB of a 7.812GiB limit. That limit (`docker inspect
--format '{{.HostConfig.Memory}}'` → exactly 8388608000 bytes = 8GiB) is
half of the 16Gi this project's own `provision-cluster.sh` requests for a
*newly created* profile - this cluster's profile predated that script (or
was never resized), so it had silently been running the entire session on
half the intended memory. Fixed live via `docker update --memory=12g
--memory-swap=-1 minikube` - no restart, no pod kills, raises the cgroup
ceiling on the already-running container. Confirmed this alone (before
either RabbitMQ-related fix was even applied) dropped the container to
561% CPU / 8.816GiB, and `kubectl get nodes`/`get pods` responded normally
again within seconds. Not yet fixed at the source (`minikube start
--memory=...` would need an actual stop/start cycle to persist this past a
future full cluster recreation) - left as a live patch for now since a
disruptive restart wasn't warranted mid-investigation on a cluster with
real deployed state.

Verified afterwards, once the cluster settled: full pytest suite still
41/41. Also checked `openformulieren-worker`, which had picked up 1
restart of its own during the same window - ruled out as unrelated crisis
collateral rather than a third bug. `kubectl describe`'s event log showed
`failed liveness probe, will be restarted`, timing out on the worker's own
`celery ... inspect --destination celery@${HOSTNAME} active` liveness
probe after its already-generous 15s `timeoutSeconds` (the `openforms`
chart's own default for this specific probe, higher than the 5s used
everywhere else in that chart - confirmed via `helm show values`/
inspecting the pulled chart tarball, not a value this project overrides).
Exit code 137 here is kubelet's own post-probe-failure `SIGKILL`, not a
cgroup OOM event (`reason: Error`, not `OOMKilled`, unlike RabbitMQ's
case) - a heavyweight Python/Celery/Django bootstrap command plausibly
just couldn't complete in 15s while the node was at 728% CPU. No restarts
since; no values.yaml override added, since 15s is already the chart
maintainers' own considered default and the underlying contention is
already fixed above.

**Reorganized `scripts/` into `scripts/lib/` for internal-only helpers.**
`strip-image-digests.py` and `disable-service-links.py` are never run by a
person directly - they only exist as pipe stages inside `deploy.sh`'s/
`provision-cluster.sh`'s own `render()` step - so they moved to
`scripts/lib/`, with every reference to their old path updated
(`deploy.sh`, `provision-cluster.sh`, this file). Deliberately did **not**
move `apply-pabc-migrations.sh` there even though it's rarely needed on the
happy path: unlike the two above, a human genuinely has to invoke it
directly and decide on `--force` in the one case it's needed - there's no
automated caller for *that* decision, which is a different thing from being
rarely needed.

**Found live, investigating "how would anyone know to run
`apply-pabc-migrations.sh`": a real, unrelated safety gap, not just a
documentation one.** Nothing surfaces the need to run it - it's not in the
Quick start flow, and `test_pabc_migrations_guard.py`'s own steady-state
test (`test_guard_leaves_succeeded_job_alone`) *skips* rather than fails
when the Job isn't in a `succeeded` state, so the test suite wouldn't
flag a missing/failed Job either. Worse: `deploy.sh`'s main "apply
everything" step renders and `kubectl apply`s the pabc-migrations Job
completely unfiltered, exactly like every other resource - which is safe
for everything else (Jobs are immutable, so re-applying an *existing* one
is already a no-op) but not for this one, since its container clears
PABC's database before reseeding every time it *runs*. If this Job were
ever deleted while the database still had real data, the very next plain
`deploy.sh` run - not `apply-pabc-migrations.sh` - would silently recreate
it via unguarded `kubectl apply` and wipe that data, completely bypassing
the guard script's whole reason for existing.

Fixed by excluding this Job from the general apply and instead having
`deploy.sh` call `apply-pabc-migrations.sh` (without `--force`) as its own
explicit, later step - safe to call unconditionally every run, since the
script itself already no-ops if the Job succeeded, safely creates it if
genuinely missing/empty, and safely refuses (without mutating anything) if
data exists and the Job's missing, requiring a human to decide `--force`
only in that specific case. New post-renderer,
`scripts/lib/exclude-pabc-migration-job.py`, drops the Job by kind+name
from `deploy.sh`'s `render()` output; chained in after
`disable-service-links.py`. Verified live: confirmed the Job no longer
appears in the general render, ran `deploy.sh --full` against the
already-deployed cluster and confirmed it printed "already exists and
succeeded - leaving it alone" via the new explicit step, the Job's own
`creationTimestamp` was unchanged (not recreated), and the full pytest
suite still passed 41/41.

**Investigated readiness for podiumd's in-progress `objecten`+`objecttypen`
→ `openobject` merge** (upstream: Maykin merged the Objects API and
Objecttypes API into one Open Object 4.0 app; podiumd's own umbrella chart
has an uncommitted feature branch, `feature/objecten-merge-podiumd-4.9.0`,
in the sibling `dimpact-samenwerking/alt_helm-charts` checkout, replacing
the two subcharts with one `openobject` dependency aliased back to
`objecten`). Not yet published to the `dimpact/podiumd` Helm repo, so
tested it live via `set-podiumd-version.sh --path` pointed at that
checkout - confirmed real, not just theoretical.

**Found live, via actual `helm template` render (not just reading the
migration doc), two concrete deploy-breaking issues, not merely stale
docs:**
1. `values.yaml`'s `podiumd.objecten.image.tag: "3.6.1"` override only
   overrides the tag; the merged chart's own default `image.repository`
   changed from `maykinmedia/objects-api` to `maykinmedia/open-object`.
   The two combine into `maykinmedia/open-object:3.6.1` - a tag that
   doesn't exist for that repo (open-object starts at 4.0.0). Every
   objecten/objecten-worker pod would sit in `ImagePullBackOff`.
2. The rendered `create-required-objecttypen-secret`'s
   `authorization-token` came out empty - the upstream template moved its
   admin token from a plain `objecttypen.configuration.token` field (gone)
   to a `tokenauth` item with `is_superuser: true`, sourced from
   `objecten.configuration.secrets.create_required_objecttypen_token`. This
   project's values.yaml never populates that key, so the Job would run
   and fail auth against the API.

One thing that turned out to be harmless: confirmed via the same render
that no `objecttypen.local` ingress exists at all once merged, so the
leftover `objecttypen.local` reference in `setup-tunnel.sh`'s `/etc/hosts`
hint is genuinely just stale, not a functional break.

**Also found, mid-fix**: this project's own top-level `objecten:` key
(values.yaml's own compose-profile-equivalent flag, read by
`storage-hooks.yaml` etc.) and the actual passthrough to the podiumd
subchart, `podiumd.objecten:`, are two *different* keys with the same
leaf name - `--set objecten.image.tag=...` silently does nothing (no
error, since the podiumd chart has no `values.schema.json`); the fix has
to target `podiumd.objecten.*`. Cost real debugging time before the
`helm.sh/chart:` label in a same render confirmed which key path actually
reaches the subchart.

**Fixed to support both shapes simultaneously** (so a deploy of the
currently-pinned classic 4.8.1 *and* a deploy pointed at the merged
checkout both succeed, without knowing in advance which one is active):
new `scripts/lib/detect-objecten-shape.sh`, sourced by `deploy.sh`/
`provision-cluster.sh` after `helm dependency update`. Detects the active
shape by checking which subchart directory actually exists inside the
vendored `charts/podiumd-*.tgz` (`podiumd/charts/openobject/` vs. not) -
not by guessing from a version number, since the merge may only exist in
an unpublished/locally-pathed checkout with no meaningful version to key
off. Classic shape keeps today's `--set
podiumd.objecttypen.enabled=true`; merged shape instead sets
`podiumd.objecten.image.tag=null` (confirmed live: nulling a parent
chart's override on the command line correctly falls through to the
subchart's *own* default - here, whatever tag/digest the merged chart
itself pins, so nothing new to go stale here either) and
`podiumd.objecten.create_required_objecttypen_job.enabled=false` (moved
from its classic location, `podiumd.objecttypen.create_required_objecttypen_job.enabled`,
confirmed against the merged chart's own `create-required-objecttypen.yaml`
template).

Verified live: rendered `deploy.sh --full`'s exact `helm template`
invocation against both shapes. Merged shape now resolves to
`maykinmedia/open-object:4.1.0` (post digest-strip) with no
`create-required-objecttypen` Job rendered at all. Classic 4.8.1 shape's
render is byte-for-byte identical to before this change - confirmed via
`diff`, zero regression on the shape this project currently ships by
default.

**Added `scripts/seed-fixtures.sh`: docker-compose-equivalent demo/fixture
data for objecten/objecttypen/openobject.** Prompted by a prior finding
that podiumd-minikube deliberately never seeds objecten/objecttypen data
(`configuration.job.enabled: false`, scoped out at build order step 5).
Investigated whether that gap is even fixable, and how broadly - grepped
every `scripts/docker-compose/imports/*/init.sh` in
`dimpact-zaakafhandelcomponent` for the pattern objecten/objecttypen uses
(`manage.py loaddata` inside a one-shot import container, run after the
app itself is healthy) and confirmed it's the *only* seeded component
using this specific mechanism - everything else there is either a
Postgres-side init script (already replicated in
`postgres/00-create-databases.sql`/`01-seed-fixtures.sh`) or
django-setup-configuration YAML data (already a declarative,
values.yaml-driven mechanism). So this script's scope is deliberately
just the one component for now.

**Also found, independently of the podiumd-chart-level openobject merge
investigated above: `dimpact-zaakafhandelcomponent`'s own docker-compose
stack has *already* migrated to `open-object` (image
`maykinmedia/open-object:4.0.2`, commit `a98d5ae2b`, "chore: upgrade to
Open Object 4.0.2 in Docker Compose")** - independently of whatever
podiumd's own chart-level timeline does. This project's `values.yaml`
is thus already out of sync with its own stated source-of-truth for this
one component, not just anticipating a future podiumd release.

Found the exact pre-merge fixture mechanism by diffing that commit
against its parent (`338edab1b`): `objects-api` and `objecttypes-api` each
had their own `init.sh` (`manage.py loaddata demodata`) and their own
`fixtures/demodata.json`, one per app/database - `objects-api`'s fixture
already carried a local `core.objecttype` cache (6 records, matching the
`import_objecttypes` mechanism documented in the
`openobject-migration.md` doc read earlier), separate from
`objecttypes-api`'s own `core.objecttype`+`core.objectversion` records in
its own database. Post-merge, `open-object`'s single `demodata.json`
combines both into one `core.objecttype`+`core.objecttypeversion` set (86
records total) in one database.

Vendored all three fixtures verbatim (see `NOTES.md` for exact commit
provenance per file - these predate/postdate this vendor dir's own pinned
commit, called out as an explicit exception): `objecten/demodata.json`
(from `objects-api`, commit `16e90ce2a`), `objecttypen/demodata.json`
(from `objecttypes-api`, commit `52976809f`), `openobject/demodata.json`
(from the merged app, commit `a98d5ae2b`).

`scripts/seed-fixtures.sh` reuses `scripts/lib/detect-objecten-shape.sh`
(extended to also export a plain `OBJECTEN_MERGED` boolean, not just the
`--set` array, for scripts that need to branch rather than pass flags
through) to pick the right fixture(s): classic shape seeds both `objecten`
and `objecttypen` Deployments (each from its own app's own fixture, two
separate databases); merged shape seeds the single `objecten` Deployment
(openobject, serving both APIs) from the combined fixture. Mechanism:
`kubectl cp` the fixture into the target pod, then `kubectl exec ...
manage.py loaddata`, then an idempotent (existence-checked) superuser
creation - matching compose's own `init.sh` exactly, confirmed via the
pre-/post-merge `init.sh` diff above (deliberately used the idempotent
superuser-creation form throughout, including for `objects-api`'s target,
even though *that one specific* pre-merge script lacked the existence
check compose's other two already had - no reason to reintroduce a
re-run failure mode compose itself had already fixed elsewhere).

Runs as a separate, manually-invoked script rather than folding into
`deploy.sh`'s rendered manifest, for the same reason
`apply-pabc-migrations.sh` is separate: this has to run *after* the
target pod exists and is ready, which a `kubectl apply` can't express, and
Helm hooks never fire in this project's `helm template | kubectl apply`
deploy flow anyway (see `deploy.sh`'s own header comment).

Verified live (no cluster running at investigation time, so this covers
what's independently confirmable without one): deployment names/labels
(`objecten`, `objecttypen`, both `app.kubernetes.io/name`-matching) and
image paths (`/app/src/manage.py`) confirmed directly against actual
rendered manifests already produced above, for both shapes; shape
detection branch selection confirmed for both classic and merged Chart.yaml
states; all three vendored fixture files confirmed as valid JSON.
**Not yet verified**: an actual `kubectl exec`/`kubectl cp` run against a
live pod (no running cluster at the time) - worth a real end-to-end run
before relying on this beyond what's confirmed here.

**Ran that end-to-end verification live against both shapes - found and
fixed two real bugs neither `helm template` nor a standalone shell check
would have caught.**

1. **`scripts/lib/detect-objecten-shape.sh` misdetected the merged shape
   every time it actually ran inside `deploy.sh`/`provision-cluster.sh`**,
   despite the exact same `tar -tzf ... | grep -q ...` check giving the
   right answer when run standalone in an ad-hoc shell. Root cause: both
   callers set `set -o pipefail`, and `grep -q` exits on its first match -
   SIGPIPE-ing `tar` before it finishes writing - which pipefail then
   reports as the whole pipeline failing, even though grep found exactly
   what it was looking for. An ad-hoc interactive shell doesn't have
   `pipefail` on by default, so this only ever showed up once the fix was
   actually exercised through its real callers - confirmed by reproducing
   the exact same wrong answer with `bash -c 'set -o pipefail; ...'`.
   Fixed by capturing `tar`'s output into a variable first, then grepping
   that (no live pipe, no early-exit SIGPIPE possible). Consequence before
   the fix: `provision-cluster.sh` tried to pre-pull
   `maykinmedia/open-object:3.6.1` (the classic tag combined with the new
   image repo) twice in a row, both times failing with "manifest unknown"
   - a second, independent confirmation of the exact image bug documented
   above, this time surfacing through the detection layer instead of
   values.yaml directly.
2. **`deploy.sh`'s `render()` was always called as `render` or `render -s
   ...` - never `render "$@"`** - so the script's own documented usage
   (`./scripts/deploy.sh --set some.other=value # any extra --set flags
   are passed through`) silently did nothing outside the `--full` path.
   Pre-existing, unrelated to this session's other changes - only
   surfaced because testing the merged shape's `objecten` Deployment
   specifically (without turning on every other profile via `--full`)
   needed exactly this. Fixed by capturing the script's remaining
   positional args into `EXTRA_ARGS` and appending them in `render()`
   after `EXTRA_SETS` and the call-site's own args.

Verified live end-to-end on the real minikube cluster, both shapes,
including a full round-trip through `seed-fixtures.sh`:
- **Classic** (podiumd 4.8.1): deployed already-present `objecten`/
  `objecttypen`; `seed-fixtures.sh` installed 82+14 fixture objects into
  the two separate databases; confirmed via direct ORM queries (28
  `Object`, 6 `ObjectType` in objecten; 6 `ObjectType` in objecttypen;
  `admin` superuser created); re-ran the script a second time to confirm
  idempotency (clean re-run, no errors, no duplicates).
- **Merged** (openobject, via `set-podiumd-version.sh --path` against the
  sibling `alt_helm-charts` checkout): after the two fixes above,
  `deploy.sh` correctly rolled `objecten` to `maykinmedia/open-object:4.1.0`
  (confirmed via `kubectl get deploy -o jsonpath`) and the old pod
  terminated cleanly once the new one passed its readiness probe. Hit
  upstream's own documented startup gate here for real: the container
  refused to start (`SystemCheckError: Upgrading from 3.6.1 to 4.1.0 is
  not possible`) because the objecten database still had the classic
  shape's just-seeded fixture objecttypes, not marked `is_imported=True` -
  exactly the precondition failure `openobject-migration.md`'s section A.6
  describes, confirmed live rather than just read about. Not a bug -
  reset the (test, disposable) `objects` Postgres database fresh
  (`DROP DATABASE`/`CREATE DATABASE ... OWNER objects` +
  `CREATE EXTENSION postgis`, matching `postgres/00-create-databases.sql`)
  to simulate a real fresh openobject install rather than an in-place
  upgrade, which isn't what a fresh podiumd-minikube deploy would ever
  actually do. After that, `seed-fixtures.sh` installed 86 fixture
  objects cleanly (28 `Object`, 6 `ObjectType`, 7 `ObjectTypeVersion`,
  `admin` superuser); re-ran a second time to confirm idempotency there
  too.

**Near-incident, worth recording prominently**: partway through this
verification, `kubectl`'s current-context had silently drifted away from
`minikube` to an unrelated real cluster that is entirely out of scope for
this project. A `deploy.sh` run and a `pabc-migrations` Job delete/recreate
landed there before this was caught, causing real damage on that
out-of-scope cluster. Never determined exactly how/when the context
changed - the user fixed it by switching back to `minikube` manually.
**Every mutating command for the rest of this session explicitly checked
`kubectl config current-context` = `minikube` first and refused
otherwise** - worth considering a permanent guard along these lines in
`deploy.sh`/`seed-fixtures.sh` themselves, not just ad-hoc per-command
checks, so this can't silently recur.

**Followed up on both**, live:

1. **Added `scripts/lib/require-minikube-context.sh`**, sourced by every
   script that runs `kubectl` against this project's cluster
   (`deploy.sh`, `seed-fixtures.sh`, `apply-pabc-migrations.sh`,
   `provision-cluster.sh`, `setup-tunnel.sh`) - refuses with a clear
   message unless `kubectl config current-context` is exactly `minikube`.
   `teardown-cluster.sh` doesn't need it: it only ever calls `minikube
   delete -p minikube` directly (not kubectl), so it can't accidentally
   target a different cluster regardless of kubectl context.
   `set-podiumd-version.sh` doesn't need it either (no kubectl at all -
   pure local Chart.yaml/`helm dependency update`). Verified live: passes
   silently on the real `minikube` context, refuses with a clear message
   under a simulated wrong one.

2. **Reconciled the cluster back to one consistent shape (classic, per
   explicit choice)** - Chart.yaml already reverted to the checked-in
   4.8.1 default earlier; redeployed `objecten` back onto
   `maykinmedia/objects-api:3.6.1` (confirmed via
   `kubectl get deploy -o jsonpath`), rollout completed cleanly, old
   openobject-shape pod terminated on its own once the new one passed
   readiness. `objecttypen` was never touched during the merged-shape
   excursion, so it needed no reconciliation - still healthy, still
   holds its original seeded data. Nothing to clean up on the
   "orphaned `objecttypen`" front either, precisely because classic was
   chosen as the final shape (objecttypen is the active, needed
   component again, not orphaned) - that concern only would have applied
   had merged been chosen instead.

**Found live, while re-seeding classic `objecten` against a freshly-reset
database as part of that reconciliation: a real, confirmed upstream bug
in `maykinmedia/objects-api`, unrelated to anything in this project.**
Re-running `seed-fixtures.sh` failed with `psycopg.errors.UndefinedColumn:
column "service_id" of relation "core_objecttype" does not exist`. Traced
this all the way to the actual root cause rather than assuming it was a
stale/incompatible vendored fixture (the first hypothesis, since the
fixture's `core.objecttype` entries do use an older `service`/`_name`
shape) - confirmed via a completely fixture-free reproduction in the
Django shell:
```python
from objects.core.models import ObjectType
ObjectType(uuid="...", name="test").save()
# -> the exact same UndefinedColumn error
```
This proves the bug is in the app itself, not the fixture: `models.py`
still declares `service` (a required `ForeignKey`, no `null=True`, no
default) and `_name` as real fields on `ObjectType`, but the migrations
actually shipped in the image never create those columns - so *any*
write to `ObjectType`, from any source, fails. Ruled out a stale local
image cache (pulled a fresh copy directly from Docker Hub - byte-identical
to what was already cached, 2 months old either way) and ruled out "just
a 3.6.1 problem" (temporarily bumped the live Deployment to
`objects-api:3.6.2`, the version podiumd's own chart 2.12.1 actually
bundles by default per the `openobject-migration.md` doc read earlier -
reproduced the identical failure there too, then rolled back to 3.6.1 to
match the checked-in pin). Given this, the two options considered
(maintain two versions of the classic fixture; hotpatch the fixture at
apply-time to match the current schema) were both moot - neither touches
the actual problem, since the ORM itself can't write to this table
regardless of what data is provided.

**Fixed `seed-fixtures.sh` to warn and stop cleanly instead of crashing
with a raw traceback on this specific, known failure** - matched by the
exact `UndefinedColumn` message text (`KNOWN_OBJECTEN_BUG_SIGNATURE`),
not skipped unconditionally, so this stops warning on its own the moment
a future `objects-api` version actually fixes it upstream; any other,
genuinely new failure still surfaces its full raw error for real
debugging (verified both paths live: the actual known-bug case shows the
clean warning, a synthetic unrelated failure still falls through to the
raw message). Verified against the live cluster: classic `objecten`
seeding now exits 1 with the clean warning instead of a wall of
traceback; `objecttypen` (a different app, no such bug) still seeds and
holds its data fine independently.

**Replaced Greenmail with Mailpit, made it unconditional, and actually
wired every component's email settings to it** (previously none of them
did - see below). Evaluated the `jouve/mailpit` Helm chart first
(`helm pull` + inspected its `templates/`) and rejected it: it drags in
the full Bitnami `common` library chart (~20 helper templates for
MongoDB/MariaDB/Cassandra/MySQL/PostgreSQL validation this project would
never use) just to template one container - inconsistent with this
project's own established pattern of plain raw templates for every other
single-container piece it manages itself (Postgres, Redis, Keycloak,
Solr, WireMock, and Greenmail itself). Wrote `templates/mailpit/
mailpit.yaml` instead, modeled directly on the greenmail.yaml it
replaces (same Deployment+Service+Ingress-in-one-file shape), using
`axllent/mailpit:v1.30.6`'s own default ports (1025 SMTP, 8025 web UI,
confirmed via `docker inspect`) - no env vars needed at all, unlike
greenmail's explicit auth-disable flag, since mailpit doesn't require
auth by default. Sized well below greenmail's 50m/128Mi/256Mi footprint
(10m/32Mi/64Mi) - a static Go binary, not a JVM.

Deleting `templates/itest/greenmail.yaml` (the whole directory, since it
only had two files) also deleted `opa-tests-job.yaml` by accident -
caught immediately via `git status`, restored with `git checkout --`.
`opa-tests-job.yaml` correctly stays itest-gated in place; only mailpit
moved out to be unconditional.

**Found live, before touching anything: none of the 8 ZGW components
actually pointed at greenmail** - a real, pre-existing gap, not
something this change broke. ZAC pointed at a fake placeholder Mailjet
hostname (`in-v3.mailjet.com`) nothing ever used; the other 7
Maykin-family apps (openzaak, openklant, objecten, objecttypen,
opennotificaties, openarchiefbeheer, openformulieren) all silently
defaulted to their own chart's `localhost:25` - a no-op inside their own
pod. Added `settings.email.host: mailpit` / `port: 1025` to all 7 (new
blocks, none existed before) and repointed zac's `mail.smtp.server`/
`port` from the Mailjet placeholder to mailpit.

**Found live, only after actually sending a test email through the
newly-wired config**: podiumd's own umbrella `values.yaml` sets
`settings.email.useTLS: true` for every one of those 7 apps (a
production-relay assumption) - since this project's own values.yaml
never touched that field, it kept leaking through. Confirmed via
`kubectl exec ... env`: `EMAIL_USE_TLS=True`, `EMAIL_PORT=587` on a pod
that should've had `mailpit`/`1025`/`false` - initially mis-diagnosed as
a rollout issue (`kubectl exec deploy/openzaak` had raced onto the *old*
terminating pod mid-rollout, not the new one) before finding the real
cause. Mailpit doesn't speak STARTTLS, so this had to be explicitly
overridden to `false` on all 7 apps, not left at the chart default.

**Found live, a second and completely different gotcha, while verifying
zac's own SMTP env**: clearing zac's `mail.smtp.username`/`password` to
`""` (mailpit needs no auth) didn't actually clear the live Secret's
stale `fakeMailjetApiKey`/`fakeMailjetApiSecretKey` values on this
already-existing cluster, even though `kubectl apply` reported
`secret/zac configured`. Root cause: the chart's own `secret.yaml` reads
`{{- if .Values.mail.smtp.username }}` - an empty string is falsy, so
the key is omitted from the rendered manifest entirely rather than
rendered as an empty string, and `kubectl apply` never sees it as a
value to actively clear from the *existing* object. Fixed live with a
one-time `kubectl patch --type=json` removing both stale keys directly
(not a values.yaml bug - a fresh deploy that never had a non-empty value
would never hit this; only already-existing clusters with old values
baked into a Secret would). Verified afterward: `kubectl exec ...`
inside zac's container can open a raw TCP connection to
`mailpit:1025` and gets mailpit's real ESMTP banner back.

**Incidental fix, found via a new warning during this same
`helm dependency update` run**: `.venv/` (added earlier this session) has
no `.helmignore` entry, so Helm's chart-directory walk followed its
`python3 -> /usr/bin/python3.11` symlinks and warned about it on every
run. Added `.helmignore` (excluding `.git/`, `.idea/`, `.claude/`,
`.venv/`, `tests/`) - confirmed the warning is gone.

Verified end-to-end, live: a Django `send_mail()` from openzaak's own
shell landed in mailpit, confirmed via mailpit's own `/api/v1/messages`
API (not just "no error raised"). `itest`'s WireMock mappings
(SmartDocuments/KVK/BAG), lost earlier this session to an unrelated
targeted `deploy.sh` invocation that didn't set `itest.enabled=true`,
came back correctly as a side effect of this change's own `--full`
redeploy - confirmed via the same in-pod `ls` check that found them
missing originally. Full test suite: 43/43 passing (`tests/conftest.py`'s
itest-detection fixture switched from `any_pod_named("greenmail")` to
`any_pod_named("opa-tests")`, since mailpit no longer signals itest;
`test_reachability.py`/`test_pods.py` updated to `mailpit`/`mailpit.local`
accordingly).

**Follow-ups, same session.** Added `tests/test_mailpit.py`: sends a
fresh UUID-marked email per test (not a fixed string, so it can't
false-positive on a leftover message from a previous run) and confirms
it shows up both via mailpit's own `/api/v1/messages` API and via a real
headless-Chromium browser check (`page.goto("http://mailpit.local/")` +
asserting the marker text is visible) - same "does the SPA actually
render, not just return 200" reasoning as `test_browser.py`'s ZAC
dashboard check. `conftest.py`'s `browser_type_launch_args` override
extended to also resolve `mailpit.local`.

**Found live, unprompted, while pointing a browser at mailpit.local
directly**: the host's own `/etc/hosts` had a stale, incomplete line
(only 5 of the 15 hostnames this chart's Ingresses can produce - it
predated several profile additions). `setup-tunnel.sh` only ever
*printed* the `sudo tee -a` command rather than running it, so nothing
had kept it in sync. Extracted the hostname list out of
`setup-tunnel.sh`'s own `hosts_line()` into a new shared
`scripts/lib/hosts-line.sh` (avoids the exact kind of duplication that
let this go stale in two places instead of one), and added
`scripts/update-hosts.sh`: idempotent, removes any existing line
matching `zac.local` (catches both a hand-edited line and a previous
run's own line, not just this script's own marker comment) before
appending a fresh one. Couldn't fully verify end-to-end - `sudo` needs
an interactive terminal this session doesn't have; syntax-checked all
three scripts and confirmed `setup-tunnel.sh` still runs correctly
end-to-end with the extracted helper, but `update-hosts.sh`'s actual
`/etc/hosts` write has only been reviewed, not run - left for the user
to run themselves in a real terminal.

**Removed `opa-tests` entirely**, at the user's request. Confirmed the
full scope first: `templates/itest/opa-tests-job.yaml` (the whole
`templates/itest/` directory, since it was the only file left there
after mailpit's own removal), `tests/test_opa_policies.py`, the vendored
`vendor/dimpact-zaakafhandelcomponent/policies/` directory (main + test
`.rego` files, only ever consumed by this one Job's ConfigMaps - nothing
else referenced that path), plus every mention in `values.yaml`'s itest
comment, `README.md`/`tests/README.md`'s coverage tables,
`tests/test_pods.py`'s `ONE_SHOT_JOB_PREFIXES`, `scripts/lib/
disable-service-links.py`'s comment, `CLAUDE.md`'s vendor-directory
description, and `NOTES.md`'s provenance entry. Deliberately did *not*
touch the unrelated `"opa"` container in zac's own bundled pod spec
(`openpolicyagent/opa:1.17.1-static`, `OPA_API_CLIENT_MP_REST_URL`) - a
real runtime authorization sidecar bundled by the zac chart itself,
completely unrelated to this project's own vendored-policy test Job;
confirmed by reading the actual rendered manifest before removing
anything, not just grepping for the string "opa".

Also removed the now-dead `"itest": any_pod_named("opa-tests")` entry
from `conftest.py`'s `enabled_profiles` fixture - nothing else consumed
it once `test_opa_policies.py` (its only reader) was deleted, and
`itest.enabled` still gates something real (the extra WireMock
mappings), so the flag itself stays, just with no dedicated
pod-based detection signal left.

Verified live: rendering with `itest.enabled=true` no longer references
`opa` anywhere except zac's own unrelated sidecar; the old `opa-tests`
Job and its two ConfigMaps were still sitting on the cluster from a
`--full` deploy three weeks ago (`kubectl apply` never prunes resources
that disappear from a later render - the same recurring gotcha as
`objecttypen` and the itest WireMock mappings earlier this session) -
deleted them manually. Full suite: 44/44 passing (45 minus the deleted
opa test).

**Renamed `itest` to `wiremock`**, at the user's request - now that
mailpit and opa-tests have both moved out, this flag's only remaining
effect is wiremock's own extra SmartDocuments/KVK/BAG mappings, so
"itest" no longer described what it does. Renamed the top-level
`values.yaml` flag, `templates/wiremock/configmap-itest-mappings.yaml` →
`configmap-extra-mappings.yaml` (both its filename and its
`.Values.itest.enabled` check), the same check in
`templates/wiremock/deployment.yaml` (two occurrences), and every other
reference: `scripts/deploy.sh`/`provision-cluster.sh`'s `--set` flags,
`README.md`'s profile table, and the profile-list mentions in
`CLAUDE.md`/`tests/README.md`. The per-set ConfigMap names themselves
(`wiremock-kvk-wiremock-mappings` etc.) were never tied to "itest" and
needed no change.

Verified live: rendering with `wiremock.enabled=true` includes the extra
mapping sets, with it unset (default) includes none; deployed `--full`
and confirmed the actual mappings are mounted and served from the real
wiremock pod; full suite 44/44 passing.

**Investigated replacing WireMock (JVM) with something lighter, on the
condition that `vendor/dimpact-zaakafhandelcomponent/wiremocks/` stays
unchanged. Conclusion: not worth doing - decided to leave WireMock as-is,
no changes made.**

Evaluated three candidates:

1. **MockServer** - rejected outright. Its own repo
   (mock-server/mockserver-monorepo) has zero WireMock compatibility
   code, and its expectation schema (`httpRequest`/`httpResponse`,
   distinct matcher types) is structurally different from WireMock's
   (`request`/`response`). The vendored files would need a full rewrite,
   violating the "unchanged" constraint outright.

2. **stubr** (beltram/stubr, Rust) - the strongest candidate by far.
   Explicitly built to consume WireMock JSON stubs directly ("we want to
   be compatible with it" per its own docs), published benchmarks show
   ~3-8MB memory vs WireMock's ~300-410MB (its own `bench/README.md`,
   comparing directly against wiremock 2.31.0) and near-instant cold
   start (332µs vs 5134µs). Actively maintained (releases through mid-
   2026). Cross-checked our *actual* 22 vendored mapping files' feature
   usage against stubr's docs and confirmed support for everything used
   except one thing: read stubr's actual `ResponseStub` struct
   (`lib/src/model/response/mod.rs`) and confirmed it has no
   `proxy_base_url`/`remove_proxy_request_headers` field at all - no
   mention anywhere in its docs either. Since serde silently ignores
   unknown JSON fields, feeding stubr a WireMock proxy stub wouldn't
   error, it would silently serve an empty response instead of actually
   proxying - worse than a hard failure. This directly breaks 2 of
   `brp-personen-wiremock`'s 3 files (`proxy-requests-with-headers.json`,
   `proxy-requests-without-headers.json`), whose entire purpose is
   header-gated live-proxying to the real `brp-personen-mock:5010`
   service - and critically, `brp-personen-wiremock` is core/always-on,
   not itest-gated like the other three mapping sets (kvk/bag/
   smartdocuments, 19 files, all plain static stubs that stubr handles
   fine).

3. **httpmockie** (Tantalor93/httpmockie, Go) - checked at the user's
   request after finding stubr's proxy gap, to see if it fared better.
   It didn't - worse on every axis. Its actual schema (checked
   `docs/specification.md`) is flat and primitive (`path`/`status`/
   `body`/`headers`/`delay`, no `request`/`response` nesting at all)
   despite the README's "similar to Wiremock JSON API" phrasing - no
   method/header/body matchers, no proxy support, one fixed path per
   file with no conditional branching. Every one of our 22 files would
   need a full rewrite, and several (anything needing header-based
   branching or body matching) couldn't be expressed in this model at
   all. Also abandoned: last commit August 2022, 0 stars, 0 forks.

**Considered a hybrid (stubr for the 3 itest-only sets, keep WireMock
just for brp-personen-wiremock's proxying) - looked like the obvious
compromise, but worked out the actual resource math and it doesn't pay
off.** The current design already runs a *single* WireMock pod; the
itest-only mappings are just extra volume mounts on that same pod, not a
separate process. A JVM's memory footprint is dominated by its baseline
heap/metaspace, not by how many small stub JSON files are loaded, so
`wiremock.enabled` toggling barely moves that pod's memory use either
way. The hybrid keeps that same JVM pod unchanged *and* adds a second
pod (stubr) for the itest-only sets - even at ~3-8MB, that's a whole
additional Pod/container/Service, i.e. strictly more total resource
usage than letting the existing JVM pod keep serving those same files
for near-zero marginal cost. Do-nothing wins on resource usage precisely
because the hybrid's savings target was already nearly free.

**Decision: left WireMock completely unchanged.** The only way to
actually reduce footprint below where it is today would be replacing
WireMock's proxy role too (e.g. a plain nginx/Envoy config for
brp-personen-wiremock's 2 header-gated proxy routes instead of a JVM) -
a bigger, separate change, not attempted here. No files changed in this
investigation.

## monitoringLogging: optional alternative metrics/logging implementation

Added the `dimpact-samenwerking/helm-charts` monorepo's `monitoring-logging`
chart (Loki, Alloy, Grafana, kube-prometheus-stack, Prometheus Pushgateway,
Tempo, OpenTelemetry Collector - the same one PodiumD itself uses in
production) as a new, **optional** `Chart.yaml` dependency, gated behind a
new `monitoringLogging.enabled` flag. Off by default: `templates/metrics/`'s
existing raw templates stay exactly as they were, unchanged, and are the
default whenever `metrics.enabled=true`. When `monitoringLogging.enabled=true`
too, the new dependency's own grafana/tempo/otel-collector/kube-prometheus-
stack/loki/alloy/prometheus-pushgateway subcharts supersede those raw
templates instead - never both at once (see `templates/metrics/*.yaml`'s own
`{{- if and .Values.metrics.enabled (not .Values.monitoringLogging.enabled) }}`
guard, added to each). `scripts/deploy.sh --monitoring-logging` turns on both
the flag and its coordinated `--set` overrides (metrics.enabled,
monitoringLogging.enabled, ZAC's OTLP endpoint) together - deliberately kept
out of `--full`'s own set, since this changes *which* implementation backs
the metrics profile rather than adding a new one.

This is the heavier of the two options discussed with the user up front
(full stack, all 7 components, re-tuned for minikube resource efficiency -
`SingleBinary` Loki instead of `Distributed`+MinIO, no AKS node-selector/
storage-class assumptions, anonymous Grafana admin instead of Keycloak
OAuth) rather than a trimmed one that drops Loki/Alloy/MinIO - the user
picked "option 1" explicitly after seeing the resource estimate for both.

`scripts/set-podiumd-version.sh` was extended to move `monitoring-logging`'s
dependency alongside `podiumd`'s: `--path <dir>` now also points
`monitoring-logging` at the sibling `monitoring-logging/` directory next to
whatever podiumd path was given (both charts live side by side in every
`dimpact-samenwerking/helm-charts` checkout seen so far); plain `<version>`
mode takes an optional second argument for `monitoring-logging`'s own
version, since the two charts are independently versioned in the same
monorepo with no formula relating them - the only way to find the exact
co-released version for a given podiumd release is `git show
podiumd-<version>:charts/monitoring-logging/Chart.yaml` in that monorepo
checkout, done once by hand to pick 1.0.13 as this repo's default alongside
podiumd 4.8.1, documented (not automated - stays a one-time lookup, not a
live cross-repo reference) in that script's own header.

### Deploying and verifying this live surfaced a long chain of real bugs

Rendering (`helm template`) alone looked clean early on, but actually
deploying live to the shared minikube cluster (`./scripts/deploy.sh --full
--monitoring-logging`) surfaced problem after problem that no render-only
check would have caught - each fixed in turn, in the order found:

1. **Loki's own validate.yaml rejected the render outright** the first time:
   `compactor.replicas: 1` (copied from a wrong assumption) alongside
   `singleBinary.replicas: 1` trips Loki's own "single binary and
   distributed targets both active" guard - `compactor` is one of several
   Distributed-mode-only components (along with `backend`/`read`/`write`
   and, it turned out, `indexGateway`/`queryScheduler`/`queryFrontend`/
   `distributor`/`querier`/`ingester` too, all defaulted to 2-3 replicas by
   monitoring-logging's own umbrella values.yaml since *it* defaults to
   `deploymentMode: Distributed`) - every one of those needed forcing to 0.

2. **`kubectl apply`, unlike `helm upgrade`, never prunes** - switching
   `monitoringLogging.enabled` in either direction leaves the *other*
   implementation's Deployments/Services/ConfigMaps/Ingress running
   alongside the new ones (confirmed live: the 21-day-old raw-template
   grafana/tempo/otel-collector/prometheus were still running fine
   alongside the new `podiumd-minikube-*`-prefixed ones after the first
   switch-over, exactly the "two Grafanas at once" scenario the flag exists
   to prevent) until manually deleted. Documented as a caveat in
   `values.yaml`'s own `monitoringLogging` comment - no automatic fix
   attempted (would need real pruning logic, out of scope here).

3. **Missing images.** `provision-cluster.sh` wasn't re-run after adding the
   dependency, so none of monitoring-logging's own images were pre-pulled -
   15 images needed pulling/loading by hand the first time (kube-state-
   metrics, node-exporter, alloy, grafana, loki, tempo, k8s-sidecar,
   busybox, nginx-unprivileged, kube-webhook-certgen, otel-collector-contrib,
   prometheus-operator/prometheus/pushgateway). `provision-cluster.sh`'s own
   image-derivation render now includes `monitoringLogging.enabled=true` so
   this is pre-pulled automatically going forward, even for users who never
   enable the flag themselves (a separate, explicit opt-in per
   `deploy.sh --monitoring-logging`'s own comment).

4. **Grafana's `initChownData` initContainer permanently breaks itself
   after its own first successful boot.** It runs with `capabilities: {add:
   [CHOWN], drop: [ALL]}` - enough to `chown` a *fresh* volume (root:root,
   world-readable) but not enough to even traverse the `csv`/`pdf`/`png`
   export directories Grafana itself creates `0700` at runtime afterward
   (lacks `CAP_DAC_OVERRIDE`/`CAP_DAC_READ_SEARCH`, so "root" can't bypass
   permission bits) - every restart *after* the first hits "Permission
   denied" and sits in `Init:Error` forever, not something that self-heals.
   Fixed by disabling `initChownData` entirely - confirmed live that the
   pod-level `fsGroup: 472` (already set by the chart's own default) is
   enough on its own, restarting cleanly with the initContainer off.

5. **`helm template` never renders a chart's `crds/` directory** - only
   `helm install`/`helm upgrade` install CRDs automatically, and this
   project never runs either (the whole reason for `kubectl apply` instead,
   see `deploy.sh`'s own header: Helm's release record would exceed
   Kubernetes' 3MB API request-size limit). Every
   Prometheus/PrometheusRule/ServiceMonitor/PodMonitor object failed with
   "no matches for kind ... ensure CRDs are installed first" - invisible at
   first because of finding #9 below. Fixed with a new
   `scripts/lib/apply-monitoring-logging-crds.sh`: extracts
   `charts/monitoring-logging-*.tgz` (already fetched by `helm dependency
   update`, no live cross-repo reference) to a temp dir, finds every file
   whose content declares `kind: CustomResourceDefinition` (filtering by
   content, not by guessing which nested `crds/` directory convention
   applies - they're scattered across kube-prometheus-stack's own nested
   "crds" subchart, alloy's, and loki's bundled rollout-operator/grafana-
   agent-operator subcharts, at several different nesting depths), and
   `kubectl apply --server-side`s all of them (some of kube-prometheus-
   stack's own CRDs are large enough to hit the same client-side apply
   annotation limit as finding #7 below). `deploy.sh --monitoring-logging`
   now runs this before the main manifest apply.

6. **A stale operator process never notices CRDs installed later.**
   controller-runtime-based operators (kube-prometheus-stack's Prometheus
   Operator here) check CRD availability once at their own startup and
   don't retry live - since the operator pod in this session had already
   started *before* finding #5 was fixed, it needed a one-time manual
   restart (`kubectl delete pod -l app=kube-prometheus-stack-operator`) to
   actually start reconciling the `Prometheus` CR into a real StatefulSet.
   Not a template/values fix - only relevant because CRDs were added
   mid-session after the operator was already running; a fresh deploy from
   scratch (CRDs applied before the operator Deployment is ever created)
   wouldn't hit this.

7. **`kubectl apply`'s client-side `last-applied-configuration` annotation
   caps out at 262144 bytes** - monitoring-logging's own bundled Grafana
   dashboards ConfigMap (`templates/metrics-dashboards.yaml`, packing 9
   full dashboard JSON exports into one object via `.Files.Get`) blows past
   that on its own, well under Kubernetes' own much higher per-object size
   limit (the object itself is perfectly valid - only kubectl's own
   annotation-based 3-way-merge bookkeeping rejects it: "metadata.annotations:
   Too long"). First (wrong) diagnosis assumed the ConfigMap was missing
   entirely and needed a hand-rolled stand-in - it wasn't; the chart
   already creates it correctly, just too big for plain `kubectl apply`.
   Fixed with a new `scripts/lib/split-large-configmaps.py` post-renderer:
   pulls any ConfigMap over 200000 bytes out of the main stream into a side
   file, applied separately via `kubectl apply --server-side` (which
   doesn't use that annotation at all) right after the main apply.

8. **Helm test hooks left a permanently-failed Pod behind.**
   `<release>-grafana-test` (`helm.sh/hook: test`) has no real Helm release
   to ever run it properly under this project's `kubectl apply`-only model
   (same root cause as pabc-migrations' own exclusion) - applied as a plain
   resource, it's a Pod that runs once, fails (no readiness/DNS guarantees
   at the moment `kubectl apply` happens to create it), and then sits in
   `Error` forever, which would fail `tests/test_pods.py`'s "every pod is
   Running/Succeeded" check. Fixed with a new
   `scripts/lib/exclude-helm-test-hooks.py` post-renderer, dropping any
   resource annotated `helm.sh/hook: test` (deliberately *not* excluding
   pre-install/post-install hooks too - some of those, like the admission-
   webhook cert-generation Jobs below, need to actually run).

9. **`deploy.sh`'s own error-detection only ever recognized ONE specific
   error shape** (`grep -c "error when applying patch"`, matching just the
   expected "spec is immutable" storage-hooks case) - every genuinely new
   failure in this whole investigation (findings #5, #10, #11 below) used
   different wording and slipped through *uncounted*, since the count still
   matched `expected_errors` by coincidence. A first attempt to fix this by
   computing failures structurally (total rendered resources minus
   successful `created`/`configured`/`unchanged` result lines) itself
   undercounted for a reason not fully run down. Landed instead on matching
   every known error-line *shape* directly: server-side rejections all
   start `Error from server (`; client-side ones (kubectl refuses before
   reaching the API server - missing CRDs, cross-namespace conflicts) don't
   share that prefix, so a second pattern
   (`no matches for kind|does not match the namespace|ensure CRDs are
   installed|cannot be handled as`) catches those. Not exhaustive against
   every conceivable future error shape, but no longer silently trusts a
   coincidental count match either.

10. **A version-skew bug inside monitoring-logging's own dependency tree**
    (not introduced here): its `kubelet` ServiceMonitor sets
    `spec.endpoints[1].trackTimestampsStaleness`, a field the CRD schema
    actually bundled in that same dependency's own "crds" subchart doesn't
    recognize - rejected outright by the API server's strict decoding.
    Fixed by disabling `kube-prometheus-stack.kubelet.enabled` - minikube's
    own control plane runs as static pods with no scrapeable kubelet
    Service of its own anyway, so nothing real was lost.

11. **Five more kube-prometheus-stack Services hardcoded to `kube-system`**
    (`coreDns`, `kubeControllerManager`, `kubeEtcd`, `kubeProxy`,
    `kubeScheduler` - scraping the control-plane components that, on a
    "real" cluster, run there) - conflicts outright with `deploy.sh`'s own
    single `kubectl apply -n podiumd-minikube -f -` covering the whole
    manifest at once ("the namespace from the provided object 'kube-system'
    does not match the namespace 'podiumd-minikube'"). Disabled all five -
    wouldn't have scraped anything real on minikube regardless.

12. **Loki's query path failed on every single query** ("too many unhealthy
    instances in the ring"), while the write path worked fine throughout -
    `loki.commonConfig.replication_factor` defaults to 3, assuming
    Distributed mode's normal multi-replica setup; with
    `singleBinary.replicas: 1`, every ring it feeds (ingester, compactor,
    scheduler, pattern-ingester) only ever has one real member, so the
    query path's own quorum math ("need N healthy out of replication_factor
    total") always came up short even though that one member was genuinely
    `ACTIVE` the whole time. Fixed by setting
    `loki.commonConfig.replication_factor: 1`.

13. **Alloy shipped zero logs the entire session** - not a crash, just
    silently zero targets discovered. Root cause: an *invented* values key.
    An earlier pass (before this file's own findings-in-order list starts)
    added a `monitoringLogging.alloy.logCollectionNamespaces` override,
    assuming such a structured field existed - it never did, anywhere in
    this chart; Alloy's entire log-collection pipeline is one literal
    River-config *string* (`alloy.alloy.configMap.content`) hardcoding
    `namespaces { names = ["podiumd", "monitoring"] }` as a server-side API
    watch filter, and Helm silently drops values keys nothing references,
    so the invented override was a no-op the whole time with no error ever
    raised. Fixed by actually overriding `configMap.content` with the same
    River config, copied verbatim except that one line
    (`names = ["podiumd-minikube"]`) - confirmed only fixable this way since
    it's a plain string value, not a structured list Helm could merge.

Two more of these (findings #4/alloy's own AKS-only nodeSelector,
`kubernetes.azure.com/agentpool: userpool`) turned out to share the exact
same underlying limitation as finding #9's investigation revealed in
passing: clearing a map key this deep in a subchart-of-a-subchart tree
(root chart's own values.yaml → monitoring-logging's own values.yaml →
alloy's own values.yaml) doesn't reliably work via `null` on this project's
pinned Helm v3.9.0, confirmed live across several isolated tests - neither
an empty-map override nor a `null` on the exact key clears it, even though
`--set` can reach and *overwrite* the same key's value just fine. Rather
than fight that further, the nodeSelector case was solved by making
minikube's own node satisfy the selector instead
(`kubectl label node minikube kubernetes.azure.com/agentpool=userpool`, now
in `provision-cluster.sh`, unconditionally - harmless if monitoringLogging
is never enabled).

### Verified live, end to end

After all of the above: `helm template` renders cleanly in both modes
(default off = raw templates only, `monitoringLogging.enabled=true` = new
stack only, confirmed no leftover AKS/managed-csi/kube-system assumptions);
a full `deploy.sh --full --monitoring-logging` applies with zero
unrecognized errors and every pod `Running`/`Completed`; Grafana is reachable
at `http://grafana.local/` and all three datasources (Prometheus, Loki,
Tempo) report healthy; Prometheus's own `/api/v1/targets` shows every scrape
target `up`, including the two explicit `additionalScrapeConfigs`
(`zac-admin`, `tempo`); Loki's query path returns real results (not just a
"success" envelope with no data); Alloy actually discovers and forwards pod
logs for the right namespace. Not yet re-run against the full `tests/`
pytest suite with this flag on - that's the next thing to do before calling
this fully done.

## deploy.sh: pruning workloads that dropped out of the render

`kubectl apply` (this project's whole reason for not using `helm
install`/`upgrade` - see deploy.sh's own header) never deletes anything -
it only adds/updates whatever's in the current render. Toggling a profile
or `monitoringLogging.enabled` off leaves its Deployments/StatefulSets/
DaemonSets running forever, since nothing about the new render mentions
them. Added `scripts/lib/prune-orphaned-workloads.py`, run as deploy.sh's
last step: diffs the live cluster's Deployment/StatefulSet/DaemonSet
against the current render's own set and deletes whatever's left over
(cascades to their Pods via normal Kubernetes GC).

Verified live (read-only dry-run against the real cluster, deploy.sh
itself not actually re-run - see [[project-podiumd-minikube-cluster-caution]]):
running the diff against the currently-deployed `--full
--monitoring-logging` state surfaced two real findings before this was
wired in for real:

- **A genuine orphan, confirmed correct**: `Deployment/greenmail` - dead
  leftover from before greenmail was replaced by mailpit (see that
  commit), exactly the case this feature exists to catch.
- **A false positive that had to be fixed first**: kube-prometheus-stack's
  own operator creates `prometheus-<release>-kube-prom-prometheus` (a
  StatefulSet) at runtime from a `Prometheus` custom resource - only the
  CR itself is ever in the render, never the StatefulSet the operator
  spawns from it. A naive kind+name diff flagged it as orphaned every
  time, which would have deleted (then had the operator immediately
  recreate) Prometheus's own StatefulSet on every single deploy.sh run.
  Fixed by skipping any live object carrying a controller ownerReference -
  the same reasoning Job/CronJob pruning was already excluded for
  (CronJob-spawned Jobs are never themselves part of any render either),
  generalized instead of special-cased per-kind.

Job/CronJob are deliberately excluded from the prunable kinds entirely,
not just filtered by owner ref: `pabc-migrations` is excluded from the
render on purpose (see `exclude-pabc-migration-job.py`) and would look
orphaned on *every* run if Job were included, deleting the very Job
`apply-pabc-migrations.sh`'s own guard exists to protect; and
`storage-permissions-fix` is already unconditionally deleted/recreated
earlier in deploy.sh.

Unrelated but hit while testing this live: the minikube container OOM-killed
itself again (`OOMKilled: true`, exit 137) - same failure mode as the
2026-07-15 crisis, this time on plain restart under the full
`--monitoring-logging` load. Its docker memory cap was still 12GiB;
raised to 20GiB (`docker update --memory=20g --memory-swap=20g minikube`)
against the host's 31GiB/16GiB-free at the time and it started cleanly.
Host disk is also sitting at ~90% capacity (9.8G free) - not yet a hard
blocker, but close enough to flag if anything starts failing on disk space
next.

## tests/: monitoringLogging profile checks

Added `tests/test_monitoring_logging.py`, gated the same way as every other
optional-profile test file (`enabled_profiles` fixture in `conftest.py`,
autouse skip) - except its gate isn't just "is the profile on", since
`monitoringLogging` doesn't add a new profile, it swaps which implementation
backs the existing `metrics` one (see values.yaml's own comment). Added a
dedicated `enabled_profiles["monitoringLogging"]` key, detected via the
`podiumd-minikube-grafana` pod name prefix - unique to the dependency's own
subcharts (release-name-prefixed), never matched by
`templates/metrics/grafana.yaml`'s raw-template Deployment (plain
`grafana`). This keeps `test_metrics.py` (raw templates) and
`test_monitoring_logging.py` (the dependency) mutually exclusive - confirmed
live running both together: `test_metrics.py` skips ("'metrics' profile is
not deployed" - accurate, from its own narrower `any_pod_named("grafana")`
check), `test_monitoring_logging.py` runs and passes.

Three checks, verified against the real cluster (first by hand via
`kubectl port-forward` to Grafana directly to nail down the exact API
shapes before writing anything, then for real through Traefik once the
tunnel bug below was fixed):
- Grafana's provisioned datasources are exactly `{"Prometheus", "loki",
  "Tempo"}` - note lowercase "loki", copied verbatim from
  values.yaml's own datasource name, unlike the other two.
- Prometheus's own scrape targets are all `up`, including the two explicit
  `additionalScrapeConfigs` jobs (`zac-admin`, `tempo`).
- Loki actually holds real log streams for `{namespace="podiumd-minikube"}`
  - not just that it answers queries, which an empty-but-"success" result
  would also satisfy while hiding a completely broken Alloy pipeline. This
  one has no raw-templates equivalent at all (that implementation has no
  log-shipping story).

### Found and fixed along the way: `setup-tunnel.sh`'s stale-IP false positive

Hit while trying to actually run the new tests through Traefik rather than
a port-forward: `./scripts/setup-tunnel.sh` kept reporting "tunnel appears
to be running already" and exiting immediately, but requests to Traefik's
reported external IP just hung. Root cause: the script's own "already
running" check only looked at whether the `traefik` Service had *any* IP
recorded in `status.loadBalancer.ingress` - but confirmed live that this
field survives the actual `minikube tunnel` process dying (nothing
un-assigns it), while the host-side route that process was maintaining
does not. An IP left over from a tunnel that died in an earlier session
looks identical to a healthy one by that check alone.

Fixed by checking for a live `minikube tunnel` process first (`pgrep -f`)
as the real signal, and only trusting an existing IP when one is actually
running - if no process is alive, a recorded IP is now treated as stale and
a fresh tunnel is started regardless. Verified live: killed/lost tunnel
process + stale IP reproduced the original hang; after the fix, the same
state correctly triggers a fresh `minikube tunnel` start, and once that's
actually up, requests to Traefik succeed (`curl -H "Host: grafana.local"`
returns real `200`s) and the full test file passes end to end.

## reset-namespace.sh: emptying the namespace without deleting the cluster

Added `scripts/reset-namespace.sh` - `teardown-cluster.sh` deletes the
whole minikube VM, which is often more than needed just to get back to a
clean slate for re-testing `deploy.sh` from scratch. Deletes the
`podiumd-minikube` namespace (confirmation prompt + `--yes`, same UX as
teardown-cluster.sh), then cleans up what a namespace delete alone never
touches, since none of it is namespaced.

Run for real against the live cluster (not just dry-run) and found two
things worth recording:

- **Expected**: the six `Retain`-policy PVs storage-hooks.yaml creates
  (openzaak/openklant/opennotificaties/openarchiefbeheer/openformulieren/
  objecten) survived the namespace deletion exactly as documented - `Retain`
  means never auto-deleted, by design.
- **Not expected**: every *dynamically*-provisioned PV (postgres, solr,
  grafana x2, loki, tempo, kube-prom-prometheus - 7 total) got stuck in
  `Released` too, despite having reclaim policy `Delete`. minikube's own
  `storage-provisioner` pod is supposed to reclaim these automatically once
  their PVC is gone - confirmed live it just didn't, for any of them, after
  the namespace's cascading PVC deletion (that pod's own 7 restarts over 25
  days suggest it's not entirely stable). Left alone this is silent
  leftover cruft, not a functional blocker (a stale `Released` PV doesn't
  stop a *new* PVC from getting a fresh dynamically-provisioned volume) -
  but real disk usage nonetheless (confirmed live: ~24Gi of requested
  capacity across the seven, though actual on-disk usage was far smaller,
  116M, once found).

Fixed by not hardcoding a PV name list at all - queries every PV's
`spec.claimRef.namespace` instead and deletes any that point at
`podiumd-minikube`, which catches both cases (the explicit Retain ones and
whatever Delete ones the provisioner missed) with one mechanism, and
degrades gracefully to "none found" if nothing needs it. Also clears the
hostPath data under both `/data/podiumd-minikube` (storage-hooks.yaml's
own PVs) and `/tmp/hostpath-provisioner/podiumd-minikube` (minikube's
dynamic provisioner's own directory, confirmed live via one of the
Released PVs' own `spec.hostPath.path`) on the minikube node itself -
deleting a PV object never touches its backing directory.

Also deletes monitoring-logging's own cluster-scoped RBAC/webhook objects
via their `app.kubernetes.io/instance=podiumd-minikube` label (confirmed
live present on all of them) - only fires if that dependency was ever
enabled. Deliberately leaves the CRDs `apply-monitoring-logging-crds.sh`
installs alone - they carry no such label (applied raw from the
dependency's own tarball, never templated) and are harmless to leave
installed regardless.

Verified live end to end, twice: first run against the real cluster
correctly emptied everything and surfaced the Released-PV gap above; after
fixing it, a second run against the now-already-empty cluster exited
cleanly and idempotently ("(none found)" for stale PVs, "No resources
found" for cluster-scoped RBAC).

## deploy.sh --monitoring-logging: a flag with no purpose once the version arg went mandatory

`set-podiumd-version.sh`'s second argument (the monitoring-logging one)
used to be genuinely optional - omit it and monitoring-logging silently
stayed disabled, which was easy to do by accident. Once that was fixed
(mandatory now: an explicit monitoring-logging version, or
`--disable-monitoring-logging`), `values.yaml`'s `monitoringLogging.enabled`
became a reliably-set, persistent piece of state - at which point
`deploy.sh --monitoring-logging` turned out to be redundant: it just forced
`monitoringLogging.enabled=true` (and `metrics.enabled=true`) at deploy
time, duplicating a decision that's already made and already persisted.
Worse, having both a persistent value.yaml flag and a separate per-deploy
CLI flag meant they could disagree - e.g. `set-podiumd-version.sh` sets it
false, but a stale muscle-memory `--monitoring-logging` on the next
`deploy.sh` call flips it back true for that one render.

Fixed by removing the flag entirely. `deploy.sh` now reads
`values.yaml`'s `monitoringLogging.enabled` directly (new shared helper,
`scripts/lib/monitoring-logging-enabled.sh`, also used by
`show-podiumd-version.sh` so both stay in agreement) and, if true,
automatically does the two things that implementation needs at deploy time
that Helm's own templates can't express on their own: applies
monitoring-logging's CRDs first, and repoints ZAC's OTLP endpoint at its
otel-collector Service. `metrics.enabled` stays fully independent, exactly
as before (`--full` or an explicit `--set`) - `monitoringLogging.enabled`
only ever picks *which* implementation backs that profile, never whether
it's on.

Verified all three cases live via an isolated logic harness (not the real
`deploy.sh`, to avoid touching the actual shared cluster for a change
that's pure argument-parsing): no flags with `monitoringLogging.enabled:
true` in `values.yaml` correctly adds the OTLP override; adding `--full`
on top still adds it; and a copy of `values.yaml` with it set to `false`
correctly adds neither.

## Two live-only bugs found verifying monitoring-logging actually works end to end

Bumped podiumd to 4.8.3 / monitoring-logging to 1.0.14 (the actual co-
released pair, looked up the same way as before) and ran a full fresh
`deploy.sh --full` specifically to verify the deploy.sh auto-detection
change above actually results in ZAC's traces landing in monitoring-
logging's Tempo, not just that the pods come up. Two real bugs surfaced,
neither reachable by reading source alone:

**Solr crashlooped on a genuinely fresh PV.** `cp: cannot create directory
'/var/solr/data/zac': No such file or directory`. `templates/solr/
deployment.yaml` used `command: ["solr-precreate", "zac"]`, which Kubernetes
maps to Docker's `--entrypoint`, replacing the `solr:9.10.1-slim` image's
own `docker-entrypoint.sh` (confirmed live via `docker inspect` inside
minikube) instead of layering on top of it. That entrypoint does the
image's first-run setup, including creating `/var/solr/data` - skipped
entirely, so `solr-precreate` had nowhere to write. Never caught before
because this project's own dev PV already had `/var/solr/data` from months
of prior runs; only a truly fresh PVC (this deploy's, and reset-namespace.sh's
own use case) hits it. Fixed: `args:` instead of `command:` - only
overrides the image's default CMD, leaving the real entrypoint's setup
intact. Verified live via a direct `kubectl patch` before committing to the
template edit.

**ZAC's OTel SDK was disabled the entire time, regardless of any endpoint
override.** `charts/zaakafhandelcomponent`'s own `templates/config.yaml`
only renders `OTEL_SDK_DISABLED`/`OTEL_EXPORTER_OTLP_ENDPOINT` at all inside
`{{- if index .Values "opentelemetry-collector" "enabled" }}` - and this
project pins that exact key to `false` (to avoid deploying that chart's
own separate bundled otel-collector). So `podiumd.zac.
opentelemetry_zaakafhandelcomponent.endpoint`, and the whole "repoint ZAC's
OTLP endpoint" mechanism `deploy.sh` sets, had never actually taken effect
on any podiumd version - confirmed live: zero `OTEL_*` keys in the rendered
zac ConfigMap either way, before this fix.

Fixed by flipping `opentelemetry-collector.enabled: true` under `podiumd.zac`
to unlock those two env vars - but that's the *same* key Chart.yaml's own
`condition:` uses to decide whether to deploy that chart's separate bundled
otel-collector subchart, so flipping it also turns that on. Two more bugs
surfaced fixing that one:
- Its default fullname (release name + chart name, both literally
  "opentelemetry-collector") collides exactly with monitoring-logging's own
  otel-collector Deployment name. Since this project applies via `kubectl
  apply`, not a real Helm release, same-name resources don't merge - the
  one rendered later in the manifest stream just overwrites the earlier
  one's live spec outright. Verified live: without a `fullnameOverride`,
  zac's copy rendered after monitoring-logging's real one and would have
  silently replaced it (i.e. broken the whole pipeline this change was
  meant to fix). Fixed with `fullnameOverride: zac-unused-otel-collector`.
- `replicaCount: 0` looked like the obvious way to stop that unwanted
  Deployment from actually running a pod, but isn't: that chart's own
  `deployment.yaml` only emits `replicas:` at all `{{- if and (not
  autoscaling.enabled) (replicaCount) }}` - 0 is falsy in a Go template
  `if`, so the field is omitted entirely rather than rendered as `0`, and
  Kubernetes defaults an omitted `replicas:` to 1. Fixed with an impossible
  `nodeSelector` instead (`podiumd-minikube.local/never-schedule: "true"`) -
  the Deployment exists (satisfying the `enabled` condition upstream) but
  its pod sits permanently `Pending`/`Unschedulable` on this single-node
  cluster, confirmed live, and never actually runs.

End-to-end verification, not just config inspection: after all four fixes,
queried Tempo's own search API directly (`kubectl port-forward` +
`/api/search`) and found real spans rooted at `zac` -
`GET SolrReadinessHealthCheck`, `GET OpenZaakReadinessHealthCheck`, `GET
PabcReadinessHealthCheck` - generated by ZAC's own health-check probes,
proving traces actually reach Tempo now, not just that the SDK reports
itself as configured.

### Follow-up: full test suite run surfaced two more small things

Running `tests/` end-to-end against the above (44 passed, 3 skipped, 0
failed once both were fixed):

- `test_pods.py`'s blanket "every pod is Running/Succeeded" check flagged
  the permanently-`Pending` `zac-unused-otel-collector` placeholder from
  the nodeSelector trick above - not a real problem, but not nothing
  either. Replaced that approach with `scripts/lib/
  exclude-zac-bundled-otel-collector.py`, a Helm post-renderer matching
  this project's existing `exclude-pabc-migration-job.py`/
  `exclude-helm-test-hooks.py` pattern - drops that subchart's resources
  from the manifest entirely, keyed off the `fullnameOverride` already set
  in values.yaml, so there's no pod object at all. Verified live: the old
  Deployment even got picked up and removed automatically by
  `prune-orphaned-workloads.py` on the next `deploy.sh` run.
- `test_login_flow.py`/`test_browser.py` both failed on a genuine
  credential mismatch, confirmed via a direct OAuth password-grant token
  request and Keycloak's own brute-force-detection API (not a lockout -
  0 recorded failures, a real wrong password). Root cause, found by
  comparing the live user's `createdTimestamp` against the vendored realm
  JSON's: this test user isn't live state that can drift on its own at
  all - it's baked into `vendor/dimpact-zaakafhandelcomponent/keycloak/
  zaakafhandelcomponent-realm.json` (including its password credential
  hash) and re-imported identically by Keycloak on every single startup.
  The tests had the wrong password hardcoded (`minikube-test-1234`); the
  real one baked into that file is `beheerder1newiam`, confirmed against a
  live token request before changing anything. Fixed both test files, and
  corrected `test_login_flow.py`'s own docstring, which incorrectly
  suggested resetting the password via the Admin API - that only patches
  the current pod's live state and gets silently reverted by the next
  fresh realm import, so it was never a real fix for this specific case.

## Double-checking everything above from a genuine reset-namespace + redeploy from scratch

Ran `reset-namespace.sh --yes` followed by a fresh `deploy.sh --full`, to
confirm the solr/OTel fixes above hold on a truly empty namespace, not
just an incrementally-redeployed one where old state could be quietly
masking a problem.

First attempt hit an unrelated blocker: the podiumd dependency was pointed
(via `--path`) at `dimpact-samenwerking/helm-charts`'s `feature/podiumd-4.8.4`
branch (WIP, not a release), which fails to render at all - `error calling
include: ... executing "common.names.fullname" at <.Release.Name>: invalid
value; expected string`, inside `openobject`'s own redis-subchart wiring.
Reproduced with a plain `helm template`, confirming it's a bug in that
upstream WIP branch itself, unrelated to anything in this project. Switched
back to the stable, already-verified `podiumd 4.8.3` / `monitoring-logging
1.0.14` pair to complete the check rather than debug someone else's
in-progress branch.

With that: `solr` came up `1/1 Running` immediately on the fresh PV (no
crashloop - confirms the `args:` fix holds cold, not just on a PV that
happened to already have `/var/solr/data`), and no `zac-unused-otel-
collector` pod appeared at all (confirms the exclude-post-renderer fix).
`pabc` and `zac` both went through the same self-resolving startup race
seen before (pabc's init container waits on a migrations Job that doesn't
exist yet at pod-creation time; zac waits on solr's core) and settled on
their own within a few minutes. Full suite: 44 passed, 3 skipped, 0 failed
(one `test_browser.py` flake on the very first pass, from PABC's
authorization data barely having finished migrating - passed cleanly on
retry, not a real regression).

## prune-orphaned-workloads.py didn't cover kube-prometheus-stack's own CRs

Found disabling `monitoringLogging.enabled` (as part of measuring its
resource-usage tradeoff - see below) and redeploying: the flip correctly
pruned the raw Deployment/StatefulSet/DaemonSet objects that dropped out
of the render (Grafana, Loki, Alloy, kube-prom-operator, kube-state-
metrics, otel-collector, Pushgateway, node-exporter), but a whole
`Prometheus` StatefulSet (2/2, genuinely running, non-trivial memory) plus
~25 `PrometheusRule`/`ServiceMonitor`/`PodMonitor` custom resources stayed
behind - the exact same "`kubectl apply` never deletes what drops out of
the render" gap `prune-orphaned-workloads.py` already existed to solve for
Deployments, just never extended to these CR kinds. Root cause: that
script's own `PRUNABLE_KINDS` only ever listed `Deployment`/`StatefulSet`/
`DaemonSet`; `Prometheus`/`PrometheusRule`/`ServiceMonitor`/`PodMonitor` are
themselves top-level, Helm-rendered, owner-less resources (confirmed live -
none of the four have their own `ownerReferences`), exactly analogous to a
Deployment, so it's safe to add them the same way.

Fixed by adding all four to `PRUNABLE_KINDS`. The orphaned `Prometheus` CR
itself now gets deleted directly; its owned StatefulSet+Pod then cascade-
delete automatically via plain Kubernetes garbage collection (no separate
handling needed - that's exactly the ownerReference check the script
already had, working as designed once the actual owner is in scope).
Had to guard each `kubectl get <kind>` against "the server doesn't have a
resource type" specifically (not a blanket non-zero-exit swallow) since
this script runs unconditionally on every `deploy.sh` call, including on a
setup that's never enabled `monitoringLogging` at all and so never
installed these CRDs in the first place (see
`apply-monitoring-logging-crds.sh`/`reset-namespace.sh`'s own header for
why they're only ever applied, never removed).

Verified live: re-ran the exact same render + prune pipeline by hand,
confirmed all ~26 leftover objects deleted and the StatefulSet's pod gone
with them; a subsequent full `deploy.sh --full` came back clean and
idempotent ("No orphaned workload(s)/monitoring CR(s) found").

## Measuring monitoringLogging's real resource cost, and disabling it by default

No `metrics-server` is installed in this cluster, so `kubectl top` isn't
available - measured instead via `docker stats minikube --no-stream` (real
usage, docker driver) and `kubectl describe node`'s "Allocated resources"
(requests/limits), settled ~5 minutes post-deploy on both sides for a fair
comparison (CPU in particular is bursty enough right after a deploy to be
meaningless otherwise).

Real memory usage dropped from ~89% to ~85% (~17.8Gi → ~17.0Gi on a
20Gi-capped container) with `monitoringLogging.enabled` off - a genuine
saving, but far more modest than "a dozen fewer pods" suggests. Most of
what that flag adds is lightweight (kube-state-metrics, prometheus-
operator, node-exporter, Pushgateway); the real weight is Loki + Alloy +
Grafana + kube-prometheus-stack's own Prometheus, and those are already
re-tuned for a single-node box. Declared *limits* dropped far more sharply
(8308Mi → 5652Mi) than real usage did, since limits are ceilings, not
actual consumption - worth calling out explicitly so the numbers aren't
misread. Documented as a before/after table in README.md's new "Resource
usage" section.

Given that comparison, and that today's testing was the only reason it had
been left on, reverted `monitoringLogging.enabled` to `false` as the
committed default - matching this project's original intent (see
values.yaml's own comment on that key) and what most day-to-day dev
sessions actually need. Still fully available via `set-podiumd-version.sh
<version> <monitoring-logging-version>` for whoever needs to test that
implementation specifically. Full suite re-run clean against this default

## Django-admin credential logins: objecttypen, then openzaak/opennotificaties

Started from a simple ask (access objecttypen's django-admin) and ended up
finding + fixing the same underlying bug across four apps.

**objecttypen**: no superuser existed at all (`configuration.superuser` was
never set) and, once added, login still failed with a CSRF error - the
chart's session/CSRF cookies default `Secure`-only (no dedicated
`settings.isHttps`/cookie field on this chart, unlike others), so the
browser silently drops both over our plain `http://objecttypen.local`
ingress. Fixed via `extraEnvVars: IS_HTTPS=False`.

Asked "are there other django-admin interfaces that need a test?" -
checked every django-admin login in the stack the same way (actually
submitting credentials, not just checking the login page returns 200) and
found **openzaak, opennotificaties, and openformulieren already have
superuser credentials configured (matching compose) but their admin login
is currently broken by the exact same class of bug** - none of them had
ever actually been logged into via credentials before (only OIDC-based
ZAC-through-Keycloak and page-reachability checks existed).

Initially assumed objecttypen only needed the cookie fix (a plain POST
landed on the dashboard immediately) and mistakenly credited that to also
setting `settings.disable2fa: true`. **That premise was wrong twice over**:
first, direct inspection of each app's actual installed source *inside the
running pods* (`kubectl exec ... cat .../conf/*.py`) showed `DISABLE_2FA`
is only ever read by each app's own dev-only settings module
(`conf.dev`/`conf.ci`), never by the `conf.docker -> production` chain
these containers actually run - `settings.disable2fa` is a dead
values.yaml field for every one of these apps, not just some. Second, the
manual test that seemed to "prove" objecttypen was the exception
(`kubectl set env deployment/x DISABLE_2FA-` then still logging in) was
itself invalid: that command only removes an explicit `env:` entry, and
can't suppress a value still arriving via `envFrom:` from the ConfigMap -
so `DISABLE_2FA` was never actually absent during that test. A real
`values.yaml`-driven redeploy with the key genuinely gone hit the same
"Set up MFA" wall as the others. Lesson: prefer "confirmed live" checks
that change what's actually deployed, not just what a currently-running
pod's env looks like after an imperative patch.

The real, working fix (matching `openarchiefbeheer`'s already-existing
`docker_no2fa.py` from build-order step 5) is a small vendored Django
settings module per app (`from <app>.conf.docker import *` plus
`MAYKIN_2FA_ALLOW_MFA_BYPASS_BACKENDS = AUTHENTICATION_BACKENDS`), mounted
over `conf/docker_no2fa.py` via the same ConfigMap+extraVolumes+
extraVolumeMounts pattern, with `settings.djangoSettingsModule` pointed at
it. Confirmed via `kubectl exec ... python3 -c "import debug_toolbar"`
(`ModuleNotFoundError` in every one of these images) that switching
`DJANGO_SETTINGS_MODULE` to the real `conf.dev` instead isn't an option -
it unconditionally pulls in `django-debug-toolbar`, not installed in
production images. Applied to objecttypen, openzaak, and opennotificaties;
each app's actual Django project package differs from its profile name
(`objecttypes`, `openzaak`, `nrc` respectively - found live via each
pod's own `/app/src/*/conf/` layout, not guessed from the chart name).

**openformulieren deliberately left unfixed.** Same `isHttps`/2FA-wall
symptoms confirmed live, but a structurally different problem: this
chart's `configuration.superuser` values.yaml key is wired to *nothing* -
grepped every template in the chart, zero references - so the
admin/admin credentials already sitting in values.yaml never create an
actual user. Django's own `manage.py createsuperuser --noinput` works
fine directly (confirmed via `kubectl exec`), so it's fixable, just needs
a real Job/mechanism added, not a settings tweak - a big enough scope
difference from the other three that bundling it in here would've meant
either a rushed Job design or an untested one. Follow-up, not now. (One
brief live mistake during this investigation: testing openformulieren's
shim by `kubectl cp`-ing the settings file into the *running* pod, then
switching `DJANGO_SETTINGS_MODULE` and restarting the Deployment,
crash-looped the *new* pod - `kubectl cp` only touches the currently
running pod's ephemeral filesystem, not what a fresh pod's image
contains. Reverted immediately; no lasting effect since the values.yaml
change was never made for this app.)

Added `tests/test_django_admin_login.py` (replacing the objecttypen-only
draft) covering objecttypen (skips on the openobject/merged podiumd shape
or the profile being off - no separate subchart to test against either
way), openzaak (always-on core, no skip), and opennotificaties (skips if
its profile is off) - a shared `_login()` helper submits the two-factor
wizard form's `admin_login_view-current_step` field correctly for all
three, since the login form itself is real everywhere even where the
second factor turns out not to be enforceable. Full suite re-run clean
aside from the raw-templates Grafana pod's own pre-existing, intermittent
503s on its datasource/proxy endpoints (unrelated to this work, present
before this session touched anything).

### openformulieren: the actual superuser-creation gap

Followed up on the deferred openformulieren fix. Applied the same
isHttps/docker_no2fa.py cookie+2FA fix as the other three (package name
`openforms`, same "Tweestapsauthenticatie instellen" wall confirmed live
without it) - straightforward, matching precedent exactly.

The real gap was the missing superuser mechanism. Added
`templates/openformulieren/create-superuser-job.yaml`, a custom one-shot
Job running a small vendored idempotent script
(`vendor/.../openformulieren/create_superuser.py`, `get_or_create` +
`set_password` so re-applying an already-succeeded, unchanged Job spec
stays a safe no-op - no guard script needed, unlike pabc-migrations,
since this is never destructive) via `manage.py shell < script.py`,
reusing the same Secret/ConfigMap (`envFrom`) the Deployment itself uses
for database connectivity.

First attempt failed with a confusing `AUTH_USER_MODEL refers to model
'auth.User' that has not been installed` instead of a plain
`ModuleNotFoundError` - the Job inherits `DJANGO_SETTINGS_MODULE=
openforms.conf.docker_no2fa` from the shared ConfigMap (needed by the
*Deployment*), but never mounts that shim file itself (no reason to - the
Job never touches a login view), so importing a settings module that
doesn't exist on disk breaks Django's settings loading in a misleading
way. Fixed by explicitly overriding `DJANGO_SETTINGS_MODULE` back to the
real `openforms.conf.docker` in the Job's own `env:` (which takes
precedence over the same-named `envFrom:` entry).

Also found and fixed a real test regression from this Job: `test_pods.py`'s
`ONE_SHOT_JOB_PREFIXES` allowlist didn't know about it yet, so the
`Completed` (not `Ready`) superuser-creation pod started failing
`test_long_running_pods_are_ready`. Added it alongside pabc-migrations/
storage-permissions-fix/etc.

Extended `tests/test_django_admin_login.py`'s shared `_login()` helper to
follow redirects and POST to the *final* URL rather than the original
`/admin/login/` - openformulieren is the first app here to split classic
and OIDC login into separate views (`/admin/login/` 302s to
`/admin/classic-login/?next=/admin/`), and also to extract the form's
`next` hidden field rather than hardcoding it empty, since this app
pre-fills it from that query param. Full suite re-run clean (same
pre-existing Grafana intermittency aside): all four django-admin logins
(objecttypen, openzaak, opennotificaties, openformulieren) now pass.

### openklant and openarchiefbeheer: the last two django-admin gaps

Checked every remaining django-admin login in the stack the same way
again. Both openklant and openarchiefbeheer were still broken, same class
of bug as before - but with two genuinely new wrinkles each.

**openklant is structurally different from every other app fixed so
far.** Reading `open_api_framework.conf.base` (a shared maykinmedia
library `openklant.conf.base` wildcard-imports from) directly inside the
running pod showed it reads `DISABLE_2FA` in the *real production*
settings chain, not just a dev-only module - so a plain
`settings.disable2fa: true` actually works natively here, no
`docker_no2fa.py` shim needed at all. Confirmed this the hard way first:
initially assumed it'd need the same shim as the others, started
authoring `openklant/docker_no2fa.py`, then found `AUTHENTICATION_BACKENDS`
genuinely isn't defined anywhere in `openklant`'s own source tree at all
(would have made the shim itself crash with `NameError` on import) -
tracing the wildcard-import chain (`base.py` → `open_api_framework.conf.base`)
found where it actually lives, and that the shared library already
has its own working `DISABLE_2FA` → `MAYKIN_2FA_ALLOW_MFA_BYPASS_BACKENDS`
logic built in. Deleted the shim, live-tested `disable2fa: true` alone
instead - worked immediately.

**openarchiefbeheer only needed the superuser Job** - its cookie/2FA
fixes were already done in the original build (step 5). Also corrected a
misleading existing comment while in there: it claimed compose itself
replicates the `docker_no2fa.py` fix; real compose actually just has a
commented-out attempt with its own comment admitting it "errors with
`ModuleNotFoundError: No module named 'debug_toolbar'`" and gives up,
leaving 2FA enforced in real compose too - this project's shim is an
original fix, not a port of one.

Both needed a new Job (same idempotent `get_or_create`+`set_password`
pattern as openformulieren's), but hit a real wrinkle openformulieren's
own Job avoided by luck: neither app's `image.tag` is pinned in this
repo's own `values.yaml` (only `openformulieren`'s is), so the Deployment
resolves its tag from the subchart's own `AppVersion` fallback internally
- a raw template outside that subchart can't replicate
`.Chart.AppVersion` (it'd resolve to *this* chart's own AppVersion
instead). Fixed via `.Subcharts.podiumd.Subcharts.<app>.Chart.AppVersion`,
confirmed live against a throwaway debug template first (values.yaml's
own comment on each Job explains why).

Also found and fixed a real bug in the shared `_assert_logged_in()` test
helper while verifying openarchiefbeheer: it checked for
`id="logout-form"`, which turned out to be specific to the other three
apps' template - openarchiefbeheer's admin renders a plain Dutch-locale
GET link ("Afmelden") instead. Login had actually succeeded
("Welkom, **admin**." in the page) but the test still failed. Switched
to checking for the *absence* of the login form's own
`name="auth-username"` field instead, which is universal regardless of
locale or template variant.

Extended `tests/test_django_admin_login.py` with both
(`test_openklant_admin_login`, always-on/no skip; `test_openarchiefbeheer_admin_login`,
skips if its profile is off) and `tests/test_pods.py`'s one-shot allowlist
with both new Jobs. Full suite re-run clean (same pre-existing Grafana
intermittency aside): all six django-admin logins in this stack
(objecttypen, openzaak, opennotificaties, openformulieren, openklant,
openarchiefbeheer) now pass.

Declared that "every django-admin-having app" was covered - it wasn't:
missed **objecten** (objects-api), a genuinely separate app from
objecttypen with its own admin. Checked it the same way and it turned out
to be the simplest fix of all seven: this chart's `start.sh` already
reads `OBJECTS_SUPERUSER_USERNAME/EMAIL/PASSWORD` at boot and creates the
account itself (same wiring objecttypen already had), and its
`conf/base.py` wildcard-imports the same shared `open_api_framework`
library as openklant, so `settings.disable2fa: true` works natively too
- just `isHttps`/`disable2fa`/`superuser` in values.yaml, no shim, no
custom Job. Added `test_objecten_admin_login`. Full suite re-run clean,
including the previously-flaky Grafana checks this time: 51 passed, 3
skipped, 0 failed. All seven django-admin-having apps in this project
(objecten, objecttypen, openzaak, opennotificaties, openformulieren,
openklant, openarchiefbeheer) now have a real, tested credential login.

## Root-causing the Grafana 503 flakiness (it wasn't flakiness)

The "previously-flaky Grafana checks" note above turned out to be luck,
not a fix - the next full-suite run hit the same 503s again. Investigated
properly instead of re-running and hoping: curled `grafana.local`
in a tight loop (rock solid 200s in isolation - the bug needed something
the full suite's exact state produced), checked Grafana's own logs (no
errors at all - the request never made it there), then checked Traefik's:
`kubectl get ingress -n podiumd-minikube` showed **two** Ingress objects
both claiming `grafana.local` - the real one (→ `grafana` Service, port
3000, a live pod) and a `podiumd-minikube-grafana` one left over from an
earlier `monitoringLogging.enabled=true` test session, pointing at a
Service with **zero endpoints** (its Deployment already correctly pruned,
but the Service/Ingress themselves never were). Traefik load-balances
between competing routers for the same host, so roughly half of all
requests hit the dead one and got a real 503 - not flakiness, a
deterministic routing bug that just looked random from outside.

Root cause: `prune-orphaned-workloads.py` only ever covered Deployment/
StatefulSet/DaemonSet (+ the monitoring CRs) - Service/Secret/Ingress were
never in scope, so toggling `monitoringLogging.enabled` always left that
class of leftover behind, silently, forever (confirmed live: a whole pile
of them - `loki`/`alloy`/`kube-prometheus-stack` Services/Secrets - had
been sitting there for 22+ hours). Extended `PRUNABLE_KINDS` to include
Service/Secret/Ingress (deliberately NOT ConfigMap - `split-large-
configmaps.py` pulls oversized ConfigMaps out of the main render stream
entirely and applies them separately via `--server-side`, so they'd never
appear in this script's "desired" set and would get deleted immediately
after being applied, every run - documented as a known gap instead of
silently fixed wrong).

**Broke the cluster once proving this, immediately, the exact way the
user asked to guard against next**: tested by running plain
`./scripts/deploy.sh` (no `--full`) to see the fix work on a small case -
forgetting the cluster was actually running `--full` from the whole
session's prior work. `deploy.sh` (no flags) means core-profile-only, on
purpose - the newly Service/Secret/Ingress-aware prune correctly (per its
own now-broader mandate) deleted every optional-profile Deployment,
Service, Secret, and Ingress in one shot: objecten, objecttypen,
opennotificaties, openarchiefbeheer, openformulieren, the whole
raw-templates metrics stack. Restored immediately via `deploy.sh --full`
(prune reported "nothing to prune" - full round-trip confirmed clean).

Added a real guard for this, not just a personal reminder to be more
careful next time: `LARGE_PRUNE_THRESHOLD` in `prune-orphaned-workloads.py`
now refuses to actually delete anything when the to-delete count exceeds
10, printing what it *would* have pruned and requiring an explicit
`--force` (forwarded from `deploy.sh --force-prune`) to proceed - a
genuine profile mismatch (the exact accident above) or a genuine
intentional large toggle (switching `monitoringLogging.enabled` prunes
~10-50+ resources depending on direction) both hit this by design; the
difference is now that the mismatch case gets a chance to be caught and
aborted instead of silently executing.

Verifying the fix immediately surfaced a second, independent bug it would
otherwise have introduced silently: `prometheus-operated` (the
kube-prometheus-stack operator's own headless Service for Prometheus peer
discovery) showed up in the very first real to-delete list. Checked its
`ownerReferences` before trusting the list - it genuinely has one, pointing
at the `Prometheus` CR, but **without** `controller: true` set on it,
which the existing (pre-dating this change) owner-check specifically
required. Broadened the check to skip on *any* ownerReference, not just a
controller one - confirmed this doesn't weaken protection anywhere else
(every genuine leftover found this session had zero owner references at
all, not merely non-controller ones). The `LARGE_PRUNE_THRESHOLD` guard
caught this one before it could do damage (11 resources, over threshold,
refused) - purely incidental, not something to rely on for correctness,
which is why the ownerReference check itself got fixed too rather than
left to the threshold alone.

Verified end-to-end, both directions, for real: toggled
`monitoringLogging.enabled` true → `deploy.sh --full` (correctly refused
at 11 resources, `prometheus-operated` no longer among them; confirmed
Grafana/Loki/Alloy/Prometheus/Tempo all `Running` and `grafana.local`
serving 200s through the new implementation) → toggled back to false →
`deploy.sh --full` (refused again, ~60 resources this time; `--force-prune`
cleaned every one of them, including the `Prometheus` CR whose deletion
correctly cascades `prometheus-operated` via Kubernetes' own garbage
collection - not this script). Raw-templates Grafana confirmed back,
single Ingress, zero `podiumd-minikube-*` leftovers, 15/15 requests
returning 200. Found and manually cleaned up ~9 real ConfigMap stragglers
along the way (the one kind this fix doesn't cover) - ordinary `tempo`/
`tempo-config` ConfigMaps from the currently-active raw-templates
Deployment were correctly left alone, confirmed by checking the
Deployment's own age against the ConfigMap's.

Full suite re-run clean: 51 passed, 3 skipped, 0 failed - the Grafana
503s are gone for real this time, not by luck.

## Always-on openzaak/openklant workers - a real Celery queue collision found live

Asked to always enable `worker.replicaCount` for openzaak and openklant
(both were `0`, matching compose's own topology - openzaak's celery only
ever runs under other profiles in compose, openklant never runs one at
all). Flipped both to `1` and redeployed - pods came up `1/1 Running`
immediately, looked done.

Checked the workers' own logs anyway before calling it finished (habit
that paid off): openklant-worker was logging `Received unregistered task
of type 'openforms.forms.tasks.activate_forms'` - it was consuming and
silently discarding openformulieren's own scheduled tasks. Root cause:
openklant's `settings.celery.brokerUrl` and openformulieren's both point
at the same `redis://redis:6379/2` - harmless while openklant's worker
was disabled, but Celery workers sharing a broker are *competing
consumers* on the same default `celery` queue, not independent - once
both are active, each one can pop the *other's* messages off the queue,
log "unregistered task", and drop them. Checked whether enabling
openzaak's worker had the identical problem with objecten (both configured
on db1) - no visible errors yet in either's logs at the time, but the
absence of a log line doesn't mean the collision isn't live; competing
consumers only clash on whichever task actually gets round-robined to the
"wrong" one first, so a clean-looking log at one point in time proves
nothing here. Reasoned about it from the shared-DB fact instead of waiting
for it to eventually happen to manifest.

Fixed by giving each newly-active worker its own DB no other app brokers
on - openzaak → db3, openklant → db4 (audited every `redis:6379/N`
occurrence in values.yaml first to confirm both were genuinely unused,
not just "not obviously used"). `opennotificaties`'s own db1 assignment
was deliberately left alone - confirmed it's only ever used as a
result-backend for that app (its real broker is RabbitMQ), and a shared
result-backend DB doesn't have the competing-consumer problem a shared
*broker* DB does - results are looked up by unique task UUID, not
consumed off a shared queue.

Verified live, not just "no errors this time": openklant-worker's own
`mingle` log line flipped from `sync with 1 nodes` (finding
openformulieren-worker as a queue-neighbor) to `all alone` (genuinely
isolated) after the DB reassignment - the clearest possible confirmation
the collision is actually gone, not just quiet. Added
`openzaak-worker`/`openklant-worker` to `test_pods.py`'s
`test_core_profile_pod_present` list, matching their new always-on
status. Full suite: 51 passed, 3 skipped, 0 failed.

## Moving podiumd/monitoring-logging version selection out of Chart.yaml

Asked to store both dependencies' versions in a separate, gitignored YAML
file instead of `Chart.yaml`, with `deploy.sh` reading from it and
`Chart.yaml` never changing when the version does.

Verified the one fact this whole design rests on before writing any code:
does `helm template`/`install` re-validate a loaded subchart's version
against the parent `Chart.yaml`'s own declared dependency constraint?
Tested directly - hand-edited `Chart.yaml`'s podiumd version to a
nonsense "9.9.9" with the real fetched dependency still at 4.8.3 in
`charts/`, and `helm template` rendered clean using the physically-present
4.8.3 chart regardless. Confirmed: that field is consulted by `helm
dependency update`/`build` only, never at render time. This makes
temporarily rewriting `Chart.yaml` to the real desired version, running
`helm dependency update`, then restoring `Chart.yaml`'s original content
completely safe - the already-fetched `charts/*.tgz` stays exactly as
fetched either way.

Initial design kept `Chart.yaml`'s existing committed version as a
"shared default, used when no override exists" - the user redirected mid-
implementation: `Chart.yaml` should hold no real version at all, ever;
`.podiumd-versions.yaml` should be the *only* source, and every entry
point should refuse with a clear "run set-podiumd-version.sh" message if
it's missing, rather than silently falling back to anything. Simpler, and
avoids a subtler problem the fallback design had: `Chart.lock` is also
git-tracked, and `helm dependency update` always rewrites it to reflect
whatever was *actually* resolved - meaning even with `Chart.yaml` itself
reverted after every sync, a local override would still leak into
`Chart.lock` as an uncommitted diff unless that's reverted too. Both
`Chart.yaml` and `Chart.lock` get backed up and restored around every
`helm dependency update` call now.

`Chart.yaml`'s two dependency `version:` fields are now literal
placeholders (`"0.0.0-set-via-podiumd-versions-yaml"`) - a plain `helm
dependency update` run by someone who bypasses this project's scripts
entirely fails loudly against that placeholder instead of silently
fetching some unrelated real release.

monitoring-logging still needs a real, fetchable version in
`.podiumd-versions.yaml` even when `--disable-monitoring-logging` is
chosen - Helm fetches every declared dependency regardless of its
`condition:` value (already known from this project's earlier
`set-podiumd-version.sh` work), so there's no way to skip recording a
real version for it. Added a guard in `set-podiumd-version.sh`: the very
first time someone chooses `--disable-monitoring-logging` before any
monitoring-logging version has ever been recorded, it refuses with the
exact command to run first, rather than either silently picking something
or letting the generic sync-time error surface confusingly from inside
the same command that's supposed to be setting things up.

A second real bug surfaced while writing `sync_podiumd_dependencies`,
caught before it could ship: calling the per-dependency fetch function
sequentially (edit podiumd's block, fetch, revert; then edit monitoring-
logging's block, fetch, revert) is wrong - `helm dependency update`
always re-resolves *every* declared dependency in one pass, so the
second call's own edit-then-revert cycle would transiently put
`Chart.yaml` back to podiumd's *placeholder* value while fetching
monitoring-logging, silently re-fetching (and clobbering) podiumd at the
wrong version. Fixed by editing both dependencies' blocks together before
a single combined `helm dependency update` call, then one combined revert
- not one edit/fetch/revert cycle per dependency.

Verified end-to-end, live, not just read through: (1) no
`.podiumd-versions.yaml` at all - `show-podiumd-version.sh`/`deploy.sh`
both refuse with the expected message; (2) registry mode
(`set-podiumd-version.sh 4.8.3 1.0.14`) - `charts/podiumd-4.8.3.tgz`
fetched, `Chart.yaml`/`Chart.lock` show zero diff from their committed
baseline afterward, `helm template` renders using the 4.8.3 chart
(confirmed via its own `helm.sh/chart` label); (3) re-running `deploy.sh
--full` immediately after skipped the network round-trip entirely (no
`helm dependency update` output at all) since the target tarball was
already present; (4) `--path` mode against a real local podiumd/
monitoring-logging checkout - correctly re-packaged fresh, `Chart.yaml`/
`Chart.lock` still showed zero diff afterward. Along the way, confirmed
(the hard way, via a genuine mistake mid-session) that this project's
existing `podiumd` version alone doesn't explain the `opennotificaties`
`ImagePullBackOff` gap found earlier - checked the actually-fetched
4.8.3 tarball's own bundled `opennotificaties` chart directly and found
it *also* pins `image.tag: "1.16.1"`, not the older cached 1.15.0 - this
is a pre-existing, version-independent image-cache gap (this minikube's
local cache predates whatever podiumd version first introduced that
pin), not something introduced by or fixable via this dependency-version
work. Left unfixed for now, flagged separately - fixing it means either
re-running `provision-cluster.sh`'s image pre-pull step or a manual
`docker pull` + `minikube image load` for that one image.

Full suite: 53 passed, 3 skipped, 2 failed (both the known
`opennotificaties` image-pull gap above) - the one additional failure
seen mid-session (`test_prometheus_scrape_targets_healthy`) reconfirmed
as transient by hand immediately after (pods healthy, a fresh curl
against the same endpoint returned 200), not a regression from this
work.

## The productaanvraag flow: a form submission creating a zaak automatically

Asked to set up "test zaaktype 1" in ZAC and Open Formulieren so a case can
be created via a form - specifically via the *productaanvraag* flow
(Open Formulieren's `objects_api` registration backend writing a
Productaanvraag-Dimpact object to the Objects API, not the more direct
`zgw-create-zaak` backend), so `objecten`/`objecttypen`/`opennotificaties`
all have to talk to each other correctly. First built and verified live
by hand end to end (`kubectl exec`/`curl` against every piece), then made
fully declarative so a fresh `provision-cluster.sh` + `deploy.sh --full`
reproduces it with no manual step at all.

**What's now declarative:**

- `podiumd.opennotificaties.configuration.data` - the `objecten` kanaal, an
  Autorisaties API link back to openzaak (its own abonnement-authorization
  check defaults to the public `https://autorisaties-api.vng.cloud` and
  403s every publish otherwise - confirmed live), the `objectsapi` client
  credential, and a ZAC abonnement on that kanaal.
- `podiumd.objecten.configuration.data` - its own links to Objecttypen API
  and Open Notificaties, a *reference* to the productaanvraag objecttype
  (not the schema itself - see below), and read/write tokens for ZAC and
  Open Formulieren.
- `podiumd.objecttypen.configuration.data` - read tokens for Objects API
  and Open Formulieren.
- `podiumd.openformulieren.configuration.data` - openzaak's
  zaken/documenten/catalogi services, Objects/Objecttypen services, and
  the `local-objects-api` Objects API group.

**Two custom Jobs fill two of the gaps none of the above cover** (both
idempotent, safe in the unguarded `kubectl apply` flow, same as every
other Job in this project). A third gap - the productaanvraag
objecttype/version schema itself has no setup_configuration step anywhere
(confirmed by reading `objecttypes/setup_configuration/steps/` directly -
only tokens are supported) - was *not* filled with a third custom Job:
mid-build, a teammate's own concurrent work
(`scripts/lib/seed-fixtures.sh`, now auto-run by `deploy.sh` whenever the
`objecten` profile is deployed) turned out to already `loaddata` the exact
same vendored fixture
(`vendor/dimpact-zaakafhandelcomponent/objecttypen/demodata.json`, 6
objecttypes including the real Productaanvraag-Dimpact schema - it was
sitting in this repo unwired to anything before either piece of work
used it) for its own, unrelated reason. Found this via a real rebase
conflict (both branches touched `plan.md`'s own tail) while pushing this
work, not before - a first draft of this feature *did* add a third,
separately-loaddata-ing Job, which would have raced the other script for
control of the same `ObjectVersion.status` field (the fixture ships every
version as `status: draft`; whichever of the two loaddata calls happened
to run last would silently win, and only one of them - this feature's own
first draft - ever flipped `draft` to `published`, which Objects API's own
object-create validation requires). Reconciled by deleting that Job
entirely and instead adding the "flip every version to published" fixup as
one extra step inside `seed-fixtures.sh` itself, immediately after its own
existing `objecttypen` `loaddata` call - a single authoritative place for
this fixture to be loaded, no ordering race possible between two
mechanisms doing the same thing.

- `templates/zac/productaanvraag-zaakafhandelparameters-job.yaml` - ZAC
  has no setup_configuration-equivalent at all (a WildFly/Kotlin app, not
  Django). Calls ZAC's own `/rest/zaakafhandelparameters` REST API
  directly (GET the generated default, patch in a case definition/default
  group/niet-ontvankelijk resultaat/productaanvraagtype, PUT it back) as a
  real user (`beheerder1newiam`, direct Keycloak grant) - every endpoint
  asserts a real PABC beheerder role, a client_credentials service account
  doesn't satisfy that.
- `templates/openformulieren/productaanvraag-form-job.yaml` - forms aren't
  configurable through setup_configuration at all. Creates the
  Form/FormDefinition/FormStep/FormRegistrationBackend via
  `manage.py shell`, using the `objects_api` backend (not `zgw-create-zaak`)
  so it round-trips through the same Objects API -> Open Notificaties ->
  ZAC chain a real productaanvraag does.

`podiumd.zac.productaanvraag.productaanvraagtype` is the single shared
value both the ZAC job and the form-import job read - can't drift between
the two sides of the match.

**Two real bugs found live, both fixed properly rather than worked around:**

1. Django's `URLValidator` rejects single-label hostnames (`openzaak`,
   `objecttypen`, ...) - fine for a straight HTTP connection, but breaks
   any self-referencing resource URL that gets round-tripped through a
   validated field later (e.g. `/catalogi/api/v1/zaaktypen?catalogus=<url>`).
   Every internal service-to-service URL added for this flow uses the
   dotted `<service>.podiumd-minikube` Service DNS form instead of the
   bare name this file's own naming-convention comment would otherwise
   suggest - `openzaak.podiumd-minikube`, `objecten.podiumd-minikube`,
   `objecttypen.podiumd-minikube`, `opennotificaties.podiumd-minikube`,
   `zac.podiumd-minikube`. Confirmed live: each one's own ALLOWED_HOSTS
   already includes this dotted form as a podiumd chart default -
   deliberately unused until now.
2. A genuine, reproducible-but-not-on-demand caching bug: django-solo's
   own cache (`SOLO_CACHE="default"`, `SOLO_CACHE_TIMEOUT=300`, set in the
   shared `open_api_framework` library and never overridden anywhere in
   these images) for `notifications_api_common.NotificationsConfig`
   intermittently returns a stale `notifications_api_service=None` from
   Redis while the database row is, every time checked directly, correct.
   Hit this twice in real live testing (Objects API once, then openzaak
   itself once, both raising "Not notifying, Notifications API
   configuration is broken or absent." as a 500 on the exact create
   request the whole flow depends on) but couldn't nail a single
   deterministic reproduction afterward despite trying sequential,
   concurrent, direct-to-pod, and through-Traefik requests. Fixed by
   disabling the cache entirely for both apps rather than depending on
   correctly diagnosing one specific third-party-library race:
   `vendor/dimpact-zaakafhandelcomponent/objecten/docker_no_solo_cache.py`
   (a new settings shim, same ConfigMap+extraVolumes+extraVolumeMounts
   pattern as every existing `docker_no2fa.py`) and `SOLO_CACHE = None`
   bundled into openzaak's *existing* `docker_no2fa.py` shim rather than
   adding a second one. The extra DB round trip this adds is a single
   indexed PK lookup - negligible. Only fixed for the two apps confirmed
   to actually hit it (both squarely in this flow's critical path,
   openzaak's also affecting core zaak creation generally, not just this
   feature) - not spread speculatively to every other app using the same
   library without confirmed need.

**Verification:** `tests/test_productaanvraag_flow.py` (new) - checks the
two custom Jobs succeeded, the opennotificaties kanaal/abonnement exist
(the four bundled config Jobs all self-delete within seconds via their own
`ttlSecondsAfterFinished: 0` default, so their *effects* are checked
instead of the Jobs themselves), the productaanvraag objecttype is
registered and published, ZAC's zaakafhandelparameters are valide, Open
Formulieren's registration backend validates live against the real
Catalogi/Objecttypen APIs, and - the real thing, not a proxy for it - POSTs
an actual productaanvraag object and polls until a matching zaak appears.
Also extended `test_pods.py`'s one-shot-Job allowlist for the two new
custom Jobs. Rebuilt entirely from a fresh `.podiumd-versions.yaml` +
`deploy.sh --full` after rebasing onto the teammate's concurrent
`seed-fixtures.sh`/Chart.yaml-version-selection work above, to confirm the
reconciled version (not just the pre-reconciliation one) actually works.
Full suite: 63 passed, 3 skipped, 1 pre-existing failure unrelated to this
work (`zac-sig-del`/`zac-signaleren` CronJob pods already failing before
this work started).

## PodiumD 4.9 release-notes catch-up

Asked to check PodiumD 4.9's own release notes (Dimpact Confluence, still
"IN VOORBEREIDING"/"NIET BEGONNEN" as a real release) and update components
to the versions listed there, altering values where the release notes
themselves call for it. Confirmed via `helm search repo dimpact/podiumd -l`
that only up to 4.8.4 is actually published - nothing bundled *through*
the podiumd dependency (openklant's chart, objecten's chart, etc.) can be
version-bumped as a whole yet, only individual app image tags this
project already overrides independently of chart version.

**Deliberately scoped out, per explicit instruction and the release notes'
own warnings:**

- **Open Klant** (2.15.0 → 2.17.0 in the notes) - the notes themselves say
  *"LET OP: de update van OK naar 2.16 of hoger kan nog niet want er zitten
  breaking changes in"* - not touched at all.
- **Objecten API's 4.1.1** - not a patch, a full merge of Objecttypen API
  into Objecten API (data migration + a DNS CNAME requirement) - the
  classic→merged "Open Object" shape this project's own
  `detect-objecten-shape.sh`/`seed-fixtures.sh` already anticipate but
  haven't done. Bumped to the latest *3.x* patch instead (3.6.2 - the
  highest chart-published app version in that series; the chart itself
  stays at 2.12.1, no newer 3.x chart release exists) and objecttypen kept
  enabled, staying on the classic split shape.

**Four independent image-tag bumps** (all within podiumd 4.8.4's existing
bundled charts or this project's own raw templates - fully reproducible by
anyone via the normal `set-podiumd-version.sh` flow, no `--path` needed).
Each one's upstream CHANGELOG checked first for schema/migration risk
(this project's own vendored fixture SQL is schema-sensitive for
openzaak/objecten specifically) before bumping - all four turned out to be
bugfix/security-only releases:

- Open Formulieren 3.5.4 → 3.5.5 (one patch behind docker-compose.yaml's
  own, independently-newer 3.5.6 pin).
- Open Zaak 1.29.1 → 1.29.3.
- Objecten 3.6.1 → 3.6.2 (see above).
- Keycloak 26.6.4 → 26.7.1 (this project's own raw template pin, not a
  podiumd-bundled chart at all).

**ZAC 1.0.251 → 1.0.289 (app 5.0.1 → 5.4.2), the one genuinely experimental
piece** - unlike the four above, podiumd 4.8.4 doesn't bundle this newer
zac chart at all, and podiumd 4.9 (which would) isn't published. Reused
the exact same `--path` local-checkout technique as an earlier
now-reverted PKCE experiment mentioned above, but this time against *real,
published* versions instead of an interim unreleased state - cloned
`Dimpact-Samenwerking/helm-charts` fresh into a scratch dir (not the
existing local checkout at `~/IdeaProjects/helm-charts`, which was mid-use
on a teammate's own feature branch with its own uncommitted changes -
asked first, isolated clone was the answer), bumped just its zac dependency
version, `helm dependency update`d, then pointed this project's own
`--path` at it. Also needed an explicit `image.tag: "5.4.2"` override even
after the chart bump - confirmed via `docker manifest inspect` that
`ghcr.io/infonl/zaakafhandelcomponent:5.4` (the chart's own
`.Chart.AppVersion`-derived default) and `:5.4.2` are different digests,
the former frozen at the first 5.4.x patch.

This finally closes out the PKCE story from the "Self-referential URLs"/
NOTES.md entries above: PR #6490 landed in this exact chart bump, so
`auth.enablePkce` (previously a documented, harmless no-op - the old
chart's own `config.yaml` template had no `AUTH_ENABLE_PKCE` line at all)
is now genuinely active. Confirmed live: ZAC's own authorization redirect
now carries a real `code_challenge`/`code_challenge_method=S256`. Flipped
the vendored realm's own PKCE requirement for this client back to
`"S256"` to match - and, since Keycloak only imports a realm once (editing
the JSON file alone doesn't touch an already-existing realm, the same gap
the earlier "bad request connecting to zac.local" incident hit), patched
it into the *already-imported* live realm via the Admin API too. Full
login round trip (real credentials, code exchange, authenticated app
shell) still completes cleanly with PKCE now required.
`tests/test_pkce.py`'s own negative guard
(`test_zac_client_does_not_send_pkce_yet`) flipped to a positive
confirmation (`test_zac_client_now_sends_a_pkce_code_challenge`) to match.

Committed as clearly-marked EXPERIMENTAL (matching the pattern the earlier
PKCE attempt used) with the exact `--path` reproduction recipe in
`values.yaml`'s own comment: `.podiumd-versions.yaml` is gitignored/
personal by this project's own design, so nothing here is reproducible by
just cloning the repo and running the normal `set-podiumd-version.sh 4.8.4
<ml-version>` flow - a teammate who does that gets zac chart 1.0.251 (no
`AUTH_ENABLE_PKCE` support) forced to run image 5.4.2, against a realm that
now *requires* PKCE, which would break every login for them. Revert
`podiumd.zac.image.tag`'s override and the realm's PKCE requirement
together once a real podiumd release bundles zac 1.0.289 by default.

**A genuine, reproducible Apple-Silicon+colima environment bug found
along the way** (now documented in `mac.md`): `docker save --platform
linux/amd64 <ref> -o x.tar` silently produced a ~13KB stub tarball (just a
manifest/config blob, no layer data, exit code 0) for two of the six newly
pulled images specifically (`maykinmedia/objects-api:3.6.2`,
`openzaak/open-zaak:1.29.3` - the other four saved fine) - re-pulling,
re-tagging, and removing-then-re-pulling the image all reproduced the same
stub, ruling out a caching artifact. Worked around with `crane pull
--platform linux/amd64 <ref> x.tar` (bypasses Docker/containerd's own
export path entirely, fetching a proper OCI tarball straight from the
registry) - `minikube image load` accepts its output the same as a
`docker save` one.

Full suite (including `test_browser.py`): 65 passed, 3 skipped, 0 failed -
even the pre-existing `zac-sig-del`/`zac-signaleren` CronJob failure from
the previous entry cleared up on its own (old failed pod history aged out).

## Pointing podiumd at a local `dimpact-samenwerking/alt_helm-charts` checkout surfaced three more real bugs (merged objecten shape)

Testing an unreleased podiumd checkout via `set-podiumd-version.sh --path
~/development/werk/infonl-dimpact/dimpact-samenwerking/alt_helm-charts/charts/podiumd
--disable-monitoring-logging` (that checkout declares podiumd 4.9.0) moved
this cluster from the classic objecten/objecttypen shape to the merged
`openobject` shape for the first time since the productaanvraag flow above
was built - `deploy.sh --full` on that shape surfaced three real, distinct
bugs, none of them latent in the classic shape:

1. **`objecttypes.items[].service_identifier` is `extra_forbidden` on
   merged.** open-object >=4.0.0 merged Objects and Objecttypes into one
   API - its own `ObjectTypesConfigurationStep` dropped the field
   entirely and now rejects it outright instead of ignoring it (confirmed
   against that version's own
   `setup_configuration/models/objecttypes.py`), so the whole
   `objecten-config` Job failed at validation, before any step ran -
   silently skipping the rest of the productaanvraag wiring in that same
   Job (zgw_consumers services, notifications_config, tokenauth) too.
   values.yaml's own block still has to satisfy classic shape (that step's
   model there makes the field mandatory) - fixed by leaving it in
   values.yaml and stripping it back out of the rendered
   `objecten-configuration` ConfigMap post-render, merged-shape-only, via
   the new `scripts/lib/fixup-merged-objecten-shape.py` (wired
   into `deploy.sh`'s `render()` pipeline, gated on a new `OBJECTEN_MERGED`
   env var `detect-objecten-shape.sh` now exports).
2. **The dropped `objecttypen` subchart leaves its own Service name
   dangling.** Merged shape has no separate objecttypen subchart at all
   (per `detect-objecten-shape.sh`'s own existing comment), so
   `prune-orphaned-workloads.py` correctly deletes its `objecttypen`
   Service on the first `--full` deploy after switching - but every
   existing `http://objecttypen.podiumd-minikube/...` reference (this
   chart's own `objecten.configuration.data`, and potentially other apps'
   zgw_consumers entries) is left pointing at a name that no longer
   resolves. Fixed with a plain DNS CNAME, not a config-value chase: new
   `templates/objecten/service-objecttypen-alias.yaml`, an `ExternalName`
   Service named `objecttypen` pointing at `objecten.<namespace>.svc.cluster.local`,
   rendered only when merged (`objecten.merged=true`, also set by
   `detect-objecten-shape.sh`) - every existing reference keeps working
   unchanged, on either shape.
3. **Unrelated to the shape switch, but blocked by it in the same Job:**
   the `token_auth` step's `update_or_create(identifier=...)` failed on a
   `UniqueViolation` on the `token` column itself for both the `zac` and
   `open-formulieren` tokens. Root cause: stale rows already in this
   cluster's `objects` Postgres DB from *before* those two identifiers
   were renamed from `zaakafhandelcomponent`/`openformulieren` to
   `zac`/`open-formulieren` in an earlier commit - the rename was never
   accompanied by a DB fixup, so `update_or_create` couldn't find the old
   row by the new identifier and collided inserting a "new" one with the
   same token value instead. Fixed once, live, with a plain `UPDATE
   token_tokenauth SET identifier=... WHERE identifier=...` for both rows
   (this cluster's own disposable fixture data, not a code change - a
   fresh `objects` DB would never hit this).

All three fixed and reverified end to end: `objecten-config` Job
completes cleanly (`Successfully executed step` for all four steps),
`getent hosts objecttypen.podiumd-minikube` resolves to the `objecten`
Service's ClusterIP from inside the cluster, and a full `deploy.sh --full`
rerun afterward needed zero further fixes. Not yet re-verified against
classic shape after these changes (no classic-shape podiumd version was
deployed live this session) - `objecten.merged` defaults to `false` and
`fixup-merged-objecten-shape.py` no-ops unless `OBJECTEN_MERGED=true`,
so classic should be unaffected, but worth a real deploy against a
published (non-merged) podiumd version before trusting that blindly.

**Also found, not fixed (pre-existing, unrelated to the shape switch):**
the minikube node has no general internet egress to Docker Hub
(`registry-1.docker.io` times out - `curl` exit 28 - confirmed via
`minikube ssh`; `registry.k8s.io` fails the same way on `minikube start`).
`templates/zac/productaanvraag-zaakafhandelparameters-job.yaml`'s
`python:3.13-alpine` init container had never been pulled on this node
before and sits in permanent `ImagePullBackOff` as a result - every other
image already cached from earlier pulls is unaffected. Worth revisiting
(e.g. an image already known-cached, or pre-pulling it in
`provision-cluster.sh`'s own image-list step) if this keeps biting.

## Extending the test suite to actually cover merged shape surfaced three more real bugs

Asked directly whether DNS names (including `objecttypen`) were actually
tested. Answer at the time: only partially -
`tests/test_zgw_service_reachability.py` checked `objecttypen-api`'s
reachability, but only via `objecten`'s *own* zgw_consumers rows - it
never queried `openformulieren`'s separate `objecttypes-api` row pointing
at the same hostname, and `tests/test_productaanvraag_flow.py` required
the classic-only `objecttypen` profile flag to even run at all, so it
silently skipped every one of its 7 tests under merged shape without
anyone noticing - the exact flow this session had just been fixing was
never actually re-verified end to end.

Generalized both:

- `test_zgw_service_reachability.py` now parametrizes over every app that
  registers its own `zgw_consumers.Service` rows (`objecten`,
  `opennotificaties`, `openarchiefbeheer`, `openformulieren`), not just
  `objecten`. Doing so surfaced a *different*, pre-existing, unrelated gap:
  `opennotificaties`/`openarchiefbeheer` both register genuinely external
  reference APIs (`autorisaties-api.vng.cloud`, `selectielijst.openzaak.nl`)
  that this offline minikube box was never going to reach regardless of
  any in-cluster DNS wiring - added `_is_in_cluster_hostname()` to skip
  those specifically (single-label or `*.podiumd-minikube` hosts only get
  checked), rather than either failing on them or dropping reachability
  checking entirely.
- `test_productaanvraag_flow.py`'s `REQUIRED_PROFILES` dropped
  `"objecttypen"` (merged shape's own flow works fully without that
  profile existing at all), and
  `test_productaanvraag_objecttype_is_registered_and_published` now picks
  its Ingress host and auth token per shape instead of hardcoding
  classic's.

Actually running the productaanvraag flow suite against merged shape for
the first time (it had only ever run against classic before, per this same
file's "productaanvraag flow" entry) found two more real, merged-only bugs
beyond the three already fixed above:

1. **openformulieren's own `objecttypes-api` zgw_consumers entry
   authenticates with a token that never existed outside classic shape.**
   `openFormulierenToObjecttypenToken` was only ever registered in
   classic's separate objecttypen app's own token table
   (`podiumd.objecttypen.configuration.data`, itself only rendered on
   classic shape) - merged shape's unified Objects/Objecttypes token table
   only ever gets `fakeOpenFormulierenObjectsToken`. Every read against
   the (now-working, DNS-alias-resolved) `objecttypen.podiumd-minikube`
   host 401'd as a result. Fixed in the same
   `scripts/lib/fixup-merged-objecten-shape.py` post-renderer (renamed
   from `fixup-merged-objecten-configuration.py` now that it patches a
   second ConfigMap too) - rewrites that one service entry's
   `header_value` to the token that actually exists, merged-only.
2. **The DNS alias resolves, but Django's `ALLOWED_HOSTS` still rejects
   the Host header.** Confirmed live: `objecten`'s own `ALLOWED_HOSTS`
   env var (`podiumd.objecten.settings.allowedHosts` in values.yaml,
   comma-joined with the chart's own auto-added bare-name/FQDN forms) only
   ever listed `objecten`'s own names - a request with Host header
   `objecttypen.podiumd-minikube` got Django's generic `Bad Request (400)`
   DisallowedHost page even though the CNAME resolved fine and routed to
   the right pod. A DNS alias alone was never going to be enough for an
   app that validates its own Host header. Fixed in
   `scripts/lib/detect-objecten-shape.sh`'s merged branch: overrides
   `podiumd.objecten.settings.allowedHosts` to values.yaml's own value plus
   `objecttypen,objecttypen.podiumd-minikube` - commas need `\,` escaping
   in a Helm `--set` value (bare commas split into separate key=value
   pairs instead - confirmed live, first attempt errored with `key
   "objecttypen" has no value`), and the whole `--set arg=val` has to be
   single-quoted in the bash array literal too, or bash strips the
   backslash before helm ever sees it.
3. **seed-fixtures.sh's merged branch never ran the
   draft-to-published fixup at all.** Classic's branch runs an
   unconditional `ObjectVersion.objects.exclude(status="published").update(...)`
   fixup after seeding (see this file's own "productaanvraag flow" entry
   for why - Objects API's create-validation only resolves a *published*
   version) - the merged branch's `if OBJECTEN_MERGED` block only ever
   called `seed objecten .../openobject/demodata.json core Object` and
   skipped that fixup entirely. `openobject/demodata.json` ships the exact
   same problem under merged's own renamed model
   (`core.objecttypeversion`, not `core.objectversion`) - confirmed live,
   the Productaanvraag-Dimpact version (pk=4/object_type=4) was seeded
   `status: draft`, so its own `/versions` endpoint never showed a
   published one. Added the equivalent fixup to the merged branch, against
   `objecten`'s own pod (merged has no separate objecttypen pod to exec
   into) and the renamed model.

All three re-verified live: `openformulieren`'s objecttypes-api reachability
check now returns 200 instead of 401, `objecten`'s `ALLOWED_HOSTS` env var
includes `objecttypen`/`objecttypen.podiumd-minikube` and the same request
that 400'd now 200s, and re-running `seed-fixtures.sh` published 3
objecttype versions. Full suite after all fixes: 62 passed, 5 skipped
(3 monitoringLogging-off skips, 1 objecttypen-profile-off skip in
test_django_admin_login.py, 1 same in test_reachability.py - all expected
on this shape), 4 failed - all four tracing to the same single,
already-documented, pre-existing cause: this minikube node currently has
no outbound DNS resolution at all (`minikube ssh -- curl
https://registry-1.docker.io/...` *and* `https://infonl.github.io` both
now fail to resolve, not just Docker Hub specifically as first suspected -
broader than initially scoped, still a node/environment characteristic
unrelated to any podiumd-shape work here, not something fixed this
session).

## Fixing the outbound DNS/egress gap for real, on the host

The pre-existing "minikube node has no outbound DNS resolution" issue
flagged above was not actually a minikube/Docker networking bug at all -
it was this host's own hand-written `/etc/nftables.conf` (Docker's
`firewall-backend: nftables` setting, per `/etc/docker/daemon.json`, means
Docker relies entirely on this file's own rules rather than injecting its
own iptables NAT chains). Diagnosed and fixed live, two separate gaps in
that one file:

1. The `forward` chain's `policy drop` only ever allowed
   `iifname "docker0" oifname "docker0"` and `iifname "br-*" oifname
   "br-*"` (container-to-container on the *same* bridge, explicitly
   commented "Docker ICC") - nothing let a container reach *out* through
   the real interface at all. Added `iifname { "docker0", "br-*" } accept`.
2. The `postrouting` NAT table's masquerade rule was entirely commented
   out, and once restored, only matched `ip saddr 172.17.0.1/16` -
   `docker0`'s own subnet specifically, not minikube's own custom bridge
   subnet (`192.168.49.0/24`) or any other user-defined bridge network.
   Needed `iifname "br-*" oifname != "br-*" counter masquerade` alongside
   the existing `docker0` line - first attempt used `oifname "br-*"`
   (same shape as the ICC-only forward rule, matching same-bridge traffic,
   a no-op for actual egress) before landing on the right one.

Kees applied both edits directly (root-owned system file, out of scope
for this project's own repo) via `sudo nft -f /etc/nftables.conf` -
reloads the ruleset in place, doesn't restart Docker (`docker.service` is
`PartOf=nftables.service`, which a full `systemctl restart nftables`
would cascade into, disrupting every running container needlessly).
Confirmed live end to end: `python:3.13-alpine` (previously stuck in
permanent `ImagePullBackOff`, the "found, not fixed" item above) now
pulls cleanly, and the previously-skipped-by-necessity seed Job that
needs it completes.

## Wiring openzaak's own outbound notifications - the last real gap

With DNS fixed, the productaanvraag flow's own full end-to-end test
(`test_full_productaanvraag_flow_creates_a_zaak`) still failed - a
completely different, unrelated bug surfaced only once ZAC's own
`createZaak` call could actually complete for the first time: OpenZaak's
own `notifications_api_common.NotificationsConfig.notifications_api_service`
was `None` - never wired declaratively anywhere in this chart at all
(compose itself doesn't use django-setup-configuration for openzaak - see
this block's own `job.enabled` comment predating this fix). OpenZaak's
own post-create notification hook raises "Not notifying, Notifications
API configuration is broken or absent" as an *uncaught 500 on the whole
create-zaak request* when this is unset - the zaak row still gets
written, but ZAC sees the 500 and aborts, even though nothing in the
productaanvraag flow actually depends on this notification being
delivered anywhere. This is a real, general gap - `openzaak`'s own
`POST /zaken/api/v1/zaken` (or any besluit/document creation) has
presumably *always* 500'd this way via its REST API; nothing before today
had ever exercised that path live, since the vendored SQL fixture seeds
zaken directly into Postgres, bypassing the hook entirely.

Fixed declaratively in two places:

- `values.yaml`'s `podiumd.openzaak.configuration.data`: added the
  `zgw_consumers` "notifications-api" Service (pointing at opennotificaties,
  `client_id: openzaak`) and `notifications_config_enable`/
  `notifications_config` - following the exact commented-out example
  already present in podiumd's own upstream chart values (openzaak
  supports this out of the box, it just had never been turned on here).
- `values.yaml`'s `podiumd.opennotificaties...vng_api_common_credentials`:
  added the matching `identifier: openzaak` credential, and
  `notifications_kanalen_config`: registered all six of openzaak's own
  kanalen (`zaken`, `besluittypen`, `zaaktypen`, `informatieobjecttypen`,
  `documenten`, `autorisaties` - confirmed live against
  `notifications_api_common.kanalen.KANAAL_REGISTRY` in the running pod),
  not just the one ("zaken") today's bug needed - every other resource
  type's own create/update hook hits the identical "kanaal missing"
  failure the moment `notifications_config` exists at all, and none of
  them had ever been exercised via openzaak's REST API before either.
  Tried `openzaak`'s own `manage.py register_kanalen` management command
  first (an authenticated HTTP call *against* opennotificaties) - 403'd
  live, since the plain credential above has no Autorisatie granting
  kanaal-management scope. Registering kanalen is really an
  opennotificaties-side action anyway (that's where the `Kanaal` resource
  actually lives, on the receiving side, not the publisher's) - the
  declarative `notifications_kanalen_config` route sidesteps the whole
  permission question entirely.

### A second, genuinely nasty bug found chasing this down: django-solo's cache going stale

Even with the database row correctly configured (confirmed repeatedly via
direct `psql`), `get_solo()` kept intermittently returning
`notifications_api_service=None` anyway - the exact same class of bug
`vendor/dimpact-zaakafhandelcomponent/objecten/docker_no_solo_cache.py`
already documents fixing for Objects API during this same flow's original
build (django-solo's own `SOLO_CACHE="default"`/`SOLO_CACHE_TIMEOUT=300`
defaults, from `open_api_framework.conf.base`, never overridden anywhere
in the base image). Wasted real effort re-diagnosing this from scratch
(flushing Redis, writing a whole poll-and-clear provisioning script) before
discovering **openzaak's own vendored `docker_no2fa.py` already had
`SOLO_CACHE = None` appended** - a teammate had already found and fixed
this exact bug for openzaak specifically, concurrently, and it was already
sitting in both the vendor file and the live ConfigMap (confirmed via
`kubectl get configmap openzaak-no2fa-settings`, last updated 7 days
before this session).

The gap was never the fix itself - it was that the fix never reached the
*running* pod: that ConfigMap is mounted via `subPath`
(`extraVolumeMounts` in values.yaml), and **`subPath` ConfigMap mounts
never live-update in Kubernetes**, regardless of how long the ConfigMap
itself has held the correct content - only a pod recreation re-mounts the
current file. This specific openzaak pod had been running since long
before that ConfigMap update and was simply never restarted. One
`kubectl delete pod` (Deployment recreated it immediately) picked up the
already-correct mounted file, confirmed via
`settings.SOLO_CACHE == None` inside the fresh pod - fully resolved, no
code change needed at all. Deleted the poll-and-clear script + its
deploy.sh wiring written while chasing this the hard way - dead weight
now that the real fix (already-committed, just needed a restart) is in
effect.

**Lesson for next time hitting an unexplained stale-singleton-config bug
on any of these apps**: check `vendor/.../<app>/docker_no2fa.py` for an
existing `SOLO_CACHE = None` fix and whether the *running pod* actually
postdates the ConfigMap's last change, before re-diagnosing from
scratch - `subPath` mounts silently going stale after a values.yaml/vendor
edit, with no error or warning anywhere, is easy to miss.

**Full suite after all of the above: 66 passed, 5 skipped (all
expected - monitoringLogging off, objecttypen profile off on merged
shape), 0 failed.**

## Making the zac 5.4.2/PKCE experiment switchable (off by default), and what verifying that on a real fresh deploy turned up

Asked to gate the teammate's zac 5.4.2/PKCE experiment (from the PodiumD
4.9 catch-up entry above) behind an explicit, off-by-default switch,
rather than it silently applying just because values.yaml happened to
carry the override. Landed on `zac.experimentalPkce` (top-level, next to
the existing `zac.enabled`) as the one flag, with three things keyed off
it:

- `scripts/lib/zac-experimental-pkce.sh` - reads the flag, and refuses
  deploy.sh outright (clear message, not a silent misconfiguration) if
  it's on without the currently-selected podiumd version's zac chart
  actually supporting `AUTH_ENABLE_PKCE` - checked by inspecting the
  vendored podiumd tarball directly (same trick as
  `detect-objecten-shape.sh`), since this only ever runs against an
  unpublished/hand-bumped local `--path` checkout with no real version to
  key off. Produces the `--set podiumd.zac.image.tag=5.4.2` override only
  when on (values.yaml's own hardcoded copy of that override removed).
- `scripts/lib/fixup-zac-pkce-realm.py` - new post-renderer, patches the
  vendored realm's own "zaakafhandelcomponent" client
  `pkce.code.challenge.method` back to `""` when the switch is off (the
  checked-in realm.json keeps `"S256"` unconditionally - same
  "one file, patched post-render for the other state" pattern as
  `fixup-merged-objecten-shape.py`).
- `scripts/lib/sync-zac-pkce-realm.sh` - new, runs on every deploy.sh
  unconditionally (zac/keycloak are both core). Reconciles that same
  attribute into the *live*, already-imported Keycloak realm via
  `kcadm.sh` - necessary because Keycloak's `--import-realm` only ever
  imports a realm that doesn't already exist yet, and this project's
  Keycloak persists to the shared Postgres instance (not ephemeral), so
  that's true indefinitely after the first import. Without this, flipping
  the switch on an already-provisioned cluster would silently do nothing
  to the running realm - the exact gap that produced today's earlier
  manual `kcadm.sh` fix in the first place.

`tests/test_pkce.py`'s own `test_zac_client_now_sends_a_pkce_code_challenge`
now skips (rather than failing) when the switch is off, checked against
the live zac ConfigMap's `AUTH_ENABLE_PKCE` presence - the same signal
`zac-experimental-pkce.sh` uses - not against local values.yaml, matching
this suite's own "assert against deployed state" convention.

### Verifying the "off" default on a genuinely fresh deploy surfaced two more real, unrelated bugs

Rather than trust the switch from source-reading alone, verified it end
to end - which meant a real fresh deploy, since this cluster's zac had
already run the 5.4.2 experiment for a while under the previous session.
That surfaced two separate, pre-existing problems neither related to the
switch itself:

1. **Flowable's own schema migration is one-way, and the experiment had
   already crossed that line.** The 5.4.2 pod's newer Flowable engine had
   upgraded `zac`'s own Postgres schema from `7.2.0.2` to `8.0.0.0` sometime
   during the prior session - confirmed via `flowable.act_ge_property`'s
   own `schema.version`/`schema.history` rows. Once that happens, an older
   zac image (what the switch now correctly reverts to) can never start
   again against that same database (`Could not update Flowable database
   schema: unknown version from database: '8.0.0.0'`) - Flowable has no
   downgrade path. Kubernetes' own rollout safety net kept the old,
   working 5.4.2 pod serving traffic throughout (the new 5.1.0 pod just
   never became ready, rather than causing an outage), but the rollback
   itself was permanently stuck. Resolved by asking Kees, who chose a full
   `reset-namespace.sh` + fresh `deploy.sh --full` over a narrower
   schema-only wipe - confirmed clean afterward (fresh Flyway/Flowable
   bootstrap, zac starts on 5.1.0 with no schema conflict).
2. **A latent seed-order race in `openobject/demodata.json`, never
   exercised before because this project's own dev cluster had never done
   a truly fresh `objecten` deploy since the token-identifier rename
   (`zaakafhandelcomponent`->`zac`, `openformulieren`->`open-formulieren`)
   landed.** The vendored fixture still had its own `token.tokenauth` rows
   (pk=2/3, old identifiers) creating the *same token values*
   (`fakeZacObjectsToken`, `fakeOpenFormulierenObjectsToken`) that
   values.yaml's own declarative `objecten.configuration.data` tokenauth
   items already create under the renamed identifiers - `objecten-config`'s
   Job (running first) created them declaratively, then
   `seed-fixtures.sh`'s own `loaddata` immediately hit `IntegrityError:
   ... duplicate key value violates unique constraint
   "token_tokenauth_token_d0421f81_uniq"` trying to insert its own,
   now-fully-redundant copies. Every earlier deploy in this whole session
   skipped this exact code path (`seed()`'s own idempotency check: skip
   `loaddata` entirely once `core.Object` already has *any* data - true
   on every reused cluster this session touched, never true on a truly
   fresh one). Fixed by deleting the two dead rows (and their five
   `token.permission` grants, `token_auth` 2/3) from the vendored fixture
   directly - confirmed nothing else in this project references the old
   identifiers, and the declarative tokens are `is_superuser: true`
   already, making the fixture's own fine-grained per-object-type grants
   redundant on top of being duplicate. A first attempt at this edit via
   `json.dump()` reformatted the *entire* file's array indentation as a
   side effect (every compact `["x"]` became one-item-per-line) - reverted
   and redid it as a surgical text edit of just the seven rows instead, to
   keep the vendored file's own diff legible.

**Full suite after all of the above, on the freshly reset namespace: 65
passed, 6 skipped (all expected - monitoringLogging off, objecttypen
profile off on merged shape, PKCE switch off), 0 failed.**

**Known gap, told directly rather than discovered live: the switch's
*on* state can't currently be tested at all** - the local podiumd chart
checkout with zac bumped to 1.0.289 that the original PodiumD 4.9
catch-up entry verified against isn't reachable right now, and (checked
live) the zac chart repo's own git history has no branch with that bump
either, only the published chart artifact itself. Only the *off* default
is verified end to end here; `zac-experimental-pkce.sh`,
`fixup-zac-pkce-realm.py`, and `sync-zac-pkce-realm.sh` are each correct
in isolation (read the flag correctly, patch the right field, target the
right value) but the full on-path integration is unverified until a real
PKCE-capable zac chart checkout exists to test against again - see
values.yaml's own podiumd.zac.image.tag comment and NOTES.md's PKCE
entry, both updated to say so explicitly rather than carry the earlier,
now-stale "confirmed live" claim forward unqualified.

## Does PKCE work for the Django-based ZGW components? (No, and it's not close)

Asked, as a follow-up to ZAC's own PKCE story above, to check/document
whether PKCE works for the seven Django-based components too
(`openzaak`/`openklant`/`objecten`/`objecttypen`/`opennotificaties`/
`openformulieren`/`openarchiefbeheer`) - they all share the same
`mozilla-django-oidc-db` library for admin OIDC login, so the natural
question after ZAC's own version-bump-unlocks-PKCE story is whether the
same applies here, especially having just bumped `objecten` and
`openformulieren` themselves.

Checked live, not assumed from a changelog: `pip show
mozilla-django-oidc-db` inside each app's own running pod
(`openzaak`/`openklant`/`objecten`/`openformulieren`/`openarchiefbeheer`
bundle `1.1.1`; `objecttypen`/`opennotificaties` bundle `2.0.1` - openzaak
itself is `2.0.1` too, confirmed unchanged across this session's own
1.29.1→1.29.3 bump: that upgrade's own upstream CHANGELOG.rst never
mentions bumping this dependency, and re-checking live after the bump
confirms it didn't). For every one of these seven: no `OIDCProvider`
Django model field has "pkce" anywhere in its name, `grep -ri pkce`
across the entire installed `mozilla_django_oidc_db` package tree finds
nothing, and neither does the upstream project's own `CHANGELOG.rst` - a
GitHub search across every issue/PR in `maykinmedia/mozilla-django-oidc-db`
for "pkce" returns zero results too. Unlike ZAC (a genuinely different
codebase, unrelated to this library, which *did* gain PKCE support via a
real merged PR), this looks like a permanent gap in the shared library
itself with no visible sign it's even proposed upstream, not something a
future version bump would likely fix on its own.

This also caught a real, stale inaccuracy in an earlier version of this
same file's own PKCE entry (further up, from step 4's original Keycloak
work): it had claimed `openzaak`'s Keycloak client was already set to
`pkce.code.challenge.method: "S256"`, backed by a `mozilla_django_oidc`
"5.0.2" - neither of which checks out live (the client is `""`, the
bundled library is `2.0.1` with no PKCE support at all). Corrected
directly in that entry rather than left to contradict this one.

All seven Keycloak clients' `pkce.code.challenge.method` confirmed to
already correctly be `""` (matching this finding) - no values.yaml/realm
change needed, just documentation. Added
`tests/test_pkce.py::test_django_app_client_does_not_require_pkce`
(parametrized over all seven, checked against the *live* realm via the
Keycloak Admin API, not just the vendored JSON - Keycloak only imports a
realm once, so the two can drift after a manual live fix, confirmed
happen twice already this project) as a permanent guard: if any of these
seven ever start requiring PKCE without the specific app's own
mozilla-django-oidc-db actually having grown support for it first, every
login for that app breaks outright, the exact failure mode already hit
twice for ZAC before its own chart bump.

Full suite: 72 passed, 3 skipped, 0 failed.

## Adding ITA/KISS to extend the PKCE investigation - both confirmed PKCE-on-by-source, both permanently unrunnable here

Asked to add two more PodiumD components neither running here nor part of
`dimpact-zaakafhandelcomponent`'s docker-compose stack at all - `ita`
(`internetaakafhandeling`) and `kiss` (`kiss-chart`) - and test PKCE for
them the same way pabc/zac/the Django apps already were, plus a "also test
pabc with pkce" follow-up that turned out to already be fully covered
(`test_pabc_challenge_always_sends_a_pkce_code_challenge` +
`test_pabc_pkce_login_accepted_by_keycloak`, both already passing).

Getting either component rendering at all surfaced several real, distinct
bugs, each fixed in turn:
- `kiss-chart` ships its own `values.schema.json` requiring ~15 settings
  fields non-blank (elastic/enterpriseSearch/haalCentraal/groepen/
  afdelingen/logboek/kvk/feedback/managementInformatie/email/
  organisatieIds/registers) *regardless* of whether the templates
  themselves ever use them - `helm template` failed outright on the
  chart's own default blank strings once `kiss.enabled` flipped true
  (never surfaced before since Helm skips validating a condition-disabled
  subchart's values entirely). Fixed with placeholder-but-schema-valid
  values throughout - none of it functionally exercised, this task's scope
  was login/PKCE only.
- `kennisbank`/`vac` sync CronJobs: setting their sub-object to a literal
  `null` in values.yaml to exploit their own schema's `type: [object,
  null]` doesn't work - Helm's own values-merging treats an override of
  `null` as "delete this key", bringing back the chart's *default* object
  (blank strings) and the exact same schema failure. Fixed by giving them
  real placeholder `baseUrl`/`objectTypeUrl`/`token` (satisfies the
  schema) plus an explicit `schedule: ""` (not schema-required, unlike the
  other three fields) to keep their own CronJob template's `if and ...
  .schedule` guard falsy.
- `ita`'s own connection-string helper
  (`internetaakafhandeling.databaseConnectionString`) hardcodes the DB
  host as `<ita's own fullname>-postgresql` whenever `postgresql.enabled`
  is true - never reads `database.host` in that branch at all. Left at
  the bundled bitnami subchart's own default naming (which follows the
  *release* name three levels up, `podiumd-minikube-postgresql`, not
  `ita`'s own `fullnameOverride: "ita"`), the connection string pointed at
  a Service that didn't exist. Fixed by setting
  `postgresql.fullnameOverride: "ita-postgresql"` to match what the
  helper expects.
- The podiumd aggregator's own default `ita.database.password` is a
  literal, never-filled `REP_ITA_DATABASE_PASSWORD_REP` placeholder token
  (meant for their own production "Replacementscripts" tooling this
  project doesn't have) - carried straight into the connection string
  otherwise. Fixed by overriding `database.password` to match
  `postgresql.auth.password`.
- KISS's chart default nameOverride/fullnameOverride is `"contact"` (its
  own internal product name), not `"kiss"` - every resource rendered under
  that name until overridden explicitly.
- A values.yaml indentation slip put `kiss.aspnetcore` as a sibling of
  `kiss.settings` instead of nested inside it - silently produced no
  `ASPNETCORE_ENVIRONMENT` override at all (the chart's own schema doesn't
  define `kiss.aspnetcore` as a key, so nothing caught this at render
  time). Found only by checking the *live* ConfigMap directly and seeing
  it still said `"Production"` after a deploy that should have changed it.

Both images (`ghcr.io/interne-taak-afhandeling/internetaakafhandeling.web:3.2.0`,
`.poller:3.2.0`, `ghcr.io/klantinteractie-servicesysteem/kiss-frontend:2.2.4`)
needed the same `crane pull`+`minikube image load` workaround as every
other image this session (see mac.md) - all three public, no ACR-remap
story like pabc's own.

Once actually running, both `ita-web` and `kiss-web` crash-looped
unconditionally - confirmed, after trying an `ASPNETCORE_ENVIRONMENT:
Development` override that turned out to have zero effect (verified via
`kubectl exec ... printenv` that the env var really was set, and the app
still failed identically), that this isn't fixable via values.yaml at
all. Cloned both apps' own public source
(`Interne-Taak-Afhandeling/ITA`, `Klantinteractie-Servicesysteem/KISS-frontend`)
to find out why: both hardcode `options.UsePkce = true` in their own
`AddOpenIdConnect` setup (`InterneTaakAfhandeling.Web.Server.Authentication.AuthenticationExtensions.cs`,
`Kiss.Bff/Config/AuthenticationSetup.cs` - nearly the same file as pabc's
own `AuthenticationExtensions.cs`, same author/pattern) - so PKCE itself
*is* unconditionally on for both, confirmed from source, same category of
finding as pabc. But neither app ever sets `RequireHttpsMetadata`
anywhere in its own source either (`grep -rn RequireHttpsMetadata` across
full checkouts of both repos: zero matches) - it stays at the OpenIdConnect
middleware's own default of `true`, and both apps' authentication
middleware evidently resolves the OIDC handler's options eagerly on
*every* request, even the chart's own `/healthz` probe (confirmed live: a
500 citing exactly `InvalidOperationException: The MetadataAddress or
Authority must use HTTPS unless disabled for development by setting
RequireHttpsMetadata=false`). Every single request against this project's
`http://` Keycloak authority throws before ever reaching a redirect - the
pod never becomes Ready, restart-looping forever. No config-level fix
exists (confirmed: neither app ever reads this setting from configuration
at all, only ever hardcodes it), so the only real fix would be actual TLS
termination in front of Keycloak - deliberately out of scope for this
HTTP-only-by-design project (see CLAUDE.md).

Mid-investigation, kubectl's current-context silently switched to a real
Azure AKS cluster (`podiumd-johnb00-aks`) partway through a `deploy.sh`
run - `scripts/lib/require-minikube-context.sh`'s own guard caught it and
refused before the riskier `apply-pabc-migrations` step, so nothing ran
against that cluster, but worth remembering this can happen mid-session on
a machine with many other kubeconfig contexts (see CLAUDE.md's Azure CLI
note) - always worth a `kubectl config current-context` sanity check after
any unexplained deploy hiccup.

Also asked, separately, to disable this project's own `metrics`
profile (grafana/prometheus/tempo/otel-collector) - unrelated to ITA/KISS,
raised because of the load all this generated on one machine. Simple
`--set metrics.enabled=false` on top of `--full`; pruned cleanly. While
untangling the resulting prune-safety-threshold refusal (15 resources over
the limit of 10), also found and removed two pieces of unrelated dead
cruft that weren't part of any current render either: a `podiumd-adapter`
Deployment with a literal `:0.6.6` image (no repository at all - `InvalidImageName`,
never going to run) and its own orphaned Secret.

Given both apps are confirmed permanently crash-looping here with no fix
available, and the PKCE question is already conclusively answered from
their own source without needing a live pod for it, both
`podiumd.ita.enabled`/`podiumd.kiss.enabled` were left `false` (config
kept fully wired for whoever revisits this) rather than leave two
Deployments burning CPU restart-looping forever for no further signal.
Their Keycloak clients (`ita`, `kiss`) stay provisioned regardless
(`pkce.code.challenge.method: ""`), guarded by the new
`tests/test_pkce.py::test_ita_and_kiss_clients_do_not_require_pkce`
(parametrized over both) so that re-enabling either without re-reading
this finding first fails safe rather than hard.

Disabling ita/kiss and re-running the full suite surfaced three more real
bugs, all pre-existing and unrelated to ita/kiss themselves:

- ZAC had a stuck rollout: the teammate's own zac 5.4.2/PKCE-experiment
  revert (image tag back to the chart default, 5.0.1) meant the live
  Keycloak realm's `zaakafhandelcomponent` client - still left requiring
  PKCE from earlier session experimentation - now mismatched a version
  that can't send one, the exact "invalid_request: Missing parameter:
  code_challenge_method" incident this project has now hit three times.
  Compounding this, ZAC's shared Postgres database still carried a
  Flowable schema from that same earlier 5.4.2 experiment ("unknown
  version from database: '8.0.0.0'") - the identical DB-mismatch bug fixed
  once already this session, recurred because the experimental image had
  been deployed against this database again in between. Fixed both: reset
  (drop/recreate) the `zac` database/schemas the same way as before, then
  manually patched the Keycloak client's `pkce.code.challenge.method` back
  to `""` via the Admin REST API (port-forward + curl, not `kcadm.sh`).
- That manual patch was necessary because the teammate's own new
  `scripts/lib/sync-zac-pkce-realm.sh` - meant to do exactly this
  reconciliation automatically on every `deploy.sh` run - calls
  `kcadm.sh` directly via `kubectl exec`, which OOM-kills the Keycloak
  pod outright (exit 137, confirmed live) under this project's 768Mi
  limit - the exact `kcadm.sh` OOM limitation already documented earlier
  this session as the reason the live realm fixes here use a port-forward
  + raw Admin API curl instead. Worth flagging upstream: this script will
  silently fail to reconcile (and periodically OOM-restart Keycloak) on
  every single `deploy.sh --full` run until it's changed to the same
  curl-based approach, not something this session fixed in the script
  itself (out of scope for the ita/kiss task at hand).
- `tests/test_pkce.py::_zac_experimental_pkce_live` (the teammate's own
  skip-condition helper for `test_zac_client_now_sends_a_pkce_code_challenge`)
  checked the zac ConfigMap's `AUTH_ENABLE_PKCE` key as its signal - but
  that key is *always* `"true"` regardless of `zac.experimentalPkce`,
  documented in values.yaml's own `podiumd.zac.auth.enablePkce` comment as
  "a silent no-op on any zac chart without AUTH_ENABLE_PKCE support" -
  so the test never actually skipped, it just happened not to fail before
  because the realm and the deployed zac version happened to already
  agree. Fixed to check what that same comment says actually gates real
  PKCE - the *realm client's own* `pkce.code.challenge.method` - matching
  the live-signal pattern already used by the Django-apps and ita/kiss
  guard tests.
- Also found and reset the same `zac-productaanvraag-zaakafhandelparameters`
  seed Job's own data (wiped along with the rest of the `zac` database) -
  re-ran it (delete + `deploy.sh`) to restore
  `test_zac_zaaktype_test_1_zaakafhandelparameters_is_valide`/
  `test_full_productaanvraag_flow_creates_a_zaak`.

Also, mid-session, `kubectl`'s current-context briefly became a real Azure
AKS cluster (`podiumd-johnb00-aks`) - `require-minikube-context.sh`'s own
guard caught it before anything ran against it, but worth a
`kubectl config current-context` sanity check on this machine after any
unexplained deploy hiccup (many other kubeconfig contexts present, see
CLAUDE.md's Azure CLI note).

Full suite (including `test_browser.py`): 76 passed, 7 skipped, 0 failed.

## Fresh cluster never went Ready: node DNS via the bridge gateway had no listener

`./scripts/deploy.sh --full` timed out at "Waiting for the
storage-permissions-fix Job to complete". The Job itself was fine - its pod
sat `Pending` on `node.kubernetes.io/not-ready:NoSchedule`, because the
minikube node (recreated 2026-10-05) had been `NotReady` since creation:
`cni plugin not initialized`, since `kindnet` was in permanent
`ImagePullBackOff` on `lookup registry-1.docker.io: Temporary failure in
name resolution`. CoreDNS and storage-provisioner were `Pending` with it.

Not the egress gap fixed earlier ("Fixing the outbound DNS/egress gap for
real, on the host") - egress from the node was fine (`nslookup ... 8.8.8.8`
and `curl https://1.1.1.1` both worked, so did Docker's embedded resolver
at `127.0.0.11` from inside the node). Only the node's configured resolver
was dead: kicbase writes `nameserver 192.168.49.1` (the minikube bridge's
gateway) into the node's `/etc/resolv.conf`, and normally pairs it with a
DNAT inside the node from `192.168.49.1:53` to Docker's embedded DNS. That
DNAT was absent. Most likely cause: with `firewall-backend: nftables` in
`/etc/docker/daemon.json`, Docker's embedded-DNS rules in the node netns
are nft rules, not the iptables `DOCKER_OUTPUT` chain kicbase's entrypoint
looks for, so it finds nothing to copy (inferred, not verified against
kicbase source). Meanwhile host dnsmasq only listened on `lo`
(`interface=lo` + `bind-interfaces`), so nothing answered on
`192.168.49.1:53`.

Fixed on the host (root-owned system files, outside this repo; originals
kept as `*.bak`):

- `/etc/dnsmasq.conf`: added `interface=br-*` and `no-dhcp-interface=br-*`,
  and switched `bind-interfaces` to `bind-dynamic` so dnsmasq picks up
  Docker bridges created after it starts (a recreated minikube network
  gets a new `br-<id>`). DNS only, never DHCP, on those bridges.
- `/etc/nftables.conf`: `input` chain (IPv4 `filter`) gets
  `iifname "br-*" meta l4proto { udp, tcp } th dport 53 accept`, since
  its default is `counter log drop`.

Applied with `nft -f /etc/nftables.conf` (in-place reload, no Docker
restart - same reasoning as the earlier egress fix) and
`systemctl restart dnsmasq`. Verified live: dnsmasq now listening on
`192.168.49.1:53`, `minikube ssh -- nslookup registry-1.docker.io`
resolves, deleting the stuck `kindnet` pod let its replacement pull and
run, node went `Ready`, and the waiting `storage-permissions-fix` Job
completed. Host-side DNS unaffected.

## scripts/ converted from bash to Python, with lint/type/test tooling for all Python code

Every `scripts/*.sh` and `scripts/lib/*.sh` is now Python, following the
helm-charts `charts/podiumd/bin/` conventions (copied from there:
`run_python_checks`, `pyproject.toml`, `.jscpd.json`, now at the repo root):

- Extensionless, kebab-case entry scripts (`scripts/deploy`,
  `scripts/provision-cluster`, ...) that only parse arguments; the logic is
  the `scripts/lib/` package (`process`, `kube`, `chart`, `values`,
  `dependency`, `manifests`, `deploy`, `provision`, `prune`, `pabc`, `seed`,
  `keycloak`, `crds`, `tunnel`, `ports`, `services`, `teardown`, `versions`,
  `hosts`, `polling`). The two lib scripts that were also run by hand became
  `scripts/apply-pabc-migrations` and `scripts/seed-fixtures`.
- The nine post-render filters that `deploy.sh` piped through separate
  `python3` processes are one in-process pipeline, `manifests.fix_up`.
  Verified equal to the old pipeline by rendering both and comparing the
  parsed documents: core, `--full`, `--full` + monitoringLogging,
  `--full` + PKCE, and the storage-hooks render were all identical. The
  provision image list was the same set too.
- `scripts/tests/` holds 62 offline unit tests (fake `kubectl`/`helm`
  through a patched `lib.process.run`). One caught a real difference before
  it shipped: an empty pod spec `{}` skipped `enableServiceLinks: false`,
  which the old filter did set.
- `./run_python_checks` (ruff, shellcheck, jscpd, pymarkdown, vulture,
  bandit, basedpyright strict, pylint, pytest) passes on `scripts/` and on the
  live suite in `tests/`, which needed only small lint fixes. `vendor/` is
  upstream's and not checked. pylint runs the two test directories
  separately: each imports its own `conftest`.
- Python output is line-buffered (`process.main`): found live that, with
  stdout redirected to a file, `print` output landed after kubectl's own.

Verified live against the cluster (safe scripts only, as agreed):
`show-podiumd-version`, `show-port-mappings`, `setup-tunnel` (tunnel
already up), `expose-postgres` (spare port, stopped afterwards),
`apply-pabc-migrations` (no `--force`: left the succeeded Job alone),
`seed-fixtures`, and `deploy --full` twice (12 expected immutable PV/PVC
errors, PKCE sync, pabc guard, no prune, seeding skipped). Not run live:
`provision-cluster`, `teardown-cluster`, `reset-namespace`, `flush-redis`,
`update-hosts` (destructive or sudo); unit tests only.

Live suite: 78 passed, 4 skipped, 1 failed. The failure is not from the
conversion; found while checking it:

- `zac-productaanvraag-zaakafhandelparameters` had failed on the fresh
  cluster (2026-10-06): ZAC was not up yet (the start-order problem in
  podiumd-tests' handoff, section 4). Recovered the documented way: delete
  the Job, `scripts/deploy --full`.
- `test_full_productaanvraag_flow_creates_a_zaak` gets 403 from Objecten.
  The `objecten-config` Job (`ttlSecondsAfterFinished: 600`) is deleted
  after it succeeds, so every later deploy recreates it. The re-run fails in
  the TokenAuth step: `duplicate key value violates unique constraint
  "token_tokenauth_token_..." Key (token)=(fakeZacObjectsToken) already
  exists`, and setup_configuration rolls back the whole run. Whether this
  causes the 403 is not confirmed yet. The old bash deploy recreates the Job
  the same way (identical render); not fixed yet.

## SITE_DOMAIN for the Maykin apps (podiumd-tests handoff section 5)

None of the Maykin apps set `SITE_DOMAIN`, so Open Zaak built every URL
outside a request from Django's default Site, `example.com`. Found by
podiumd-tests: notifications carried `http://example.com/...` URLs, and
creating a zaaktype (API or ORM) in a catalogus with a
`CatalogusAutorisatie` returned 500 - the autorisaties sync
(`send_applicatie_changed_notification` -> `build_absolute_url`) builds a
dummy request on that host, which `ALLOWED_HOSTS` rejects (`DisallowedHost`).

Set `settings.siteDomain` to `<app>.podiumd-minikube` for openzaak,
openklant, objecten and opennotificaties (objecttypen, openforms and
openarchiefbeheer's charts have no such setting). The in-cluster name, not
`<app>.local`: the consumers of these URLs (ZAC, Open Notificaties) are
in-cluster, and the name is already in each chart's default `ALLOWED_HOSTS`.
Verified live: `SITE_DOMAIN` set in all four pods, and
`build_absolute_url("/x")` in Open Zaak returns
`http://openzaak.podiumd-minikube/x`.

Found while applying it: `scripts/deploy` updates the ConfigMaps, but these
Deployments do not restart on a ConfigMap change (no checksum annotation),
so the pods kept the old env until `kubectl rollout restart` of the apps
and their worker/beat Deployments. Any future `settings.*` change needs the
same restart; not automated yet.

## Sequences behind after the fixture SQL (podiumd-tests handoff section 5b)

The fixture SQL in `vendor/.../postgres/fixtures/` inserts rows with
explicit ids and never advances the sequences, so the app's next insert
collides. Found by podiumd-tests: Open Archiefbeheer's first `create_user`
(`Key (id)=(1) already exists`) and Open Zaak's informatieobjecttype create.
Live before the fix: five Open Zaak sequences behind (e.g.
`catalogi_informatieobjecttype` 17 vs max 28,
`documenten_enkelvoudiginformatieobject` 1 vs 1001); Open Klant and Open
Archiefbeheer already caught up by earlier failed inserts.

`01-seed-fixtures.sh` now runs `reset_sequences <user> <db>` after each
app's fixture SQL: one `DO` block that sets every column-owned sequence
(serial `deptype 'a'` and identity `deptype 'i'`) to
`GREATEST(max(col), last_value)`. It only runs on a fresh Postgres init, so
the live cluster was repaired once by piping that same function from the
script into `kubectl exec deploy/postgres -- bash`; afterwards 0 sequences
behind in all three databases. Tested in a throwaway `postgis/postgis:17-3.4`
container: serial and identity columns continue after their max, an empty
table's next id becomes 2 (harmless), and a second run changes nothing.

## One Redis DB per app cache (podiumd-tests handoff section 5e)

Six apps (openzaak, openklant, objecten, objecttypen, opennotificaties,
openarchiefbeheer) had `settings.cache.default`/`axes` (and `oidc`/`choices`)
on `redis:6379/0`. django-solo caches singletons under the same key in every
app, so they overwrote each other's `NotificationsConfig`. Found by
podiumd-tests: Open Notificaties cached `None` (it has no notifications
service), Open Klant then read that and answered every API write with 500
("Notifications API configuration is broken or absent") after saving the
object. Axes lockouts were shared too.

Each app's cache now has its own DB: openzaak 6, openklant 7, objecten 8,
objecttypen 9, opennotificaties 10, openarchiefbeheer 11 (Celery URLs
unchanged; DB 0 is now only openarchiefbeheer's Celery broker).
`scripts/flush-redis` covers DBs 0-11. No flush was needed: every cache
starts on an empty DB, and DB 0's leftover cache keys are no longer read.

Verified live, after the restart these settings need (see the SITE_DOMAIN
entry): with Open Notificaties caching `None` and Open Zaak its own service,
Open Klant's `NotificationsConfig.get_solo()` equals `objects.first()`, and
three `POST /klantinteracties/api/v1/partijen` answered 201 (the test
partijen were deleted again).

Side effect, found live: the 5b change to `01-seed-fixtures.sh` changed the
`postgres-init-scripts` ConfigMap, and the postgres Deployment restarts on
that change. The `openzaak-config` Job, recreated by the same deploy (its
TTL had removed it), hit "Connection refused" once and succeeded on retry;
its failed pod made `test_pods.py::test_no_pods_in_bad_phase` fail until
deleted. Data and sequences were intact after the restart.

## The productaanvraag 403: objecten config vs. demo fixture; config Jobs re-run every deploy

`test_full_productaanvraag_flow_creates_a_zaak` got 403 from Objecten (and
so would Open Formulieren's real productaanvraag registration). Chain, found
live:

1. `objecten-config` (setup_configuration) created service `objecttypen-api`
   at `http://objecttypen.podiumd-minikube/api/v2/` and superuser tokens
   `zac` / `open-formulieren`.
2. `scripts/seed-fixtures` then loaded `objecten/demodata.json`, whose rows
   (same pks) overwrote them: service `objecttypes-api` at
   `http://objecttypen:80/api/v2/`, tokens `zaakafhandelcomponent` /
   `openformulieren` with `is_superuser: false`.
3. Every later re-run of `objecten-config` (TTL 600s, recreated by the next
   deploy) looked up token `zac`, did not find it, tried to create it and hit
   `duplicate key ... (fakeZacObjectsToken)`; setup_configuration rolled back
   the whole run.
4. The objecttype was only known under `objecttypen:80`, and the token had no
   superuser: a request naming `objecttypen.podiumd-minikube` matched no
   permission. Proved with one token and body: 403 with the configured host,
   201 with the fixture's.

Compared with the reference environments: ExternalsPodiumD's pipeline
deletes every `*-config` Job (and a few other one-shot Jobs) before each
deploy, so they re-run every time; podiumd-infra re-runs them when the TTL
has expired. ExternalsPodiumD avoids duplicate keys by choosing identifiers
that match the existing rows.

Fix, in that style: the objecten `configuration.data` identifiers now equal
the fixture's (`objecttypes-api`, `open-notificaties`,
`zaakafhandelcomponent`, `openformulieren`), so a re-run updates the
fixture's rows; and `scripts/deploy` deletes every `<app>-config` Job in the
render before applying (`deploy.config_jobs`). Verified live: all six config
Jobs succeeded, objecten's tokens are superusers again and its services carry
the configured `*.podiumd-minikube` api_roots; live suite 79 passed, 0 failed.

## Redis DBs renumbered to the podiumd chart's defaults

The 5e fix gave each app its own cache DB, but numbered 6-11. The podiumd
chart's own defaults already separate the apps, and ExternalsPodiumD and
podiumd-infra keep those numbers (podiumd-infra restates them explicitly):
openzaak 4/5, opennotificaties 3/6, objecten 1/2, objecttypen 0,
openklant 7/8, openformulieren 9/10, openarchiefbeheer 13 (cache) / 14
(choices and Celery). `values.yaml` now uses exactly those; only the host
differs (one `redis` Deployment instead of the redis-operator HA cluster).
`flush-redis` covers DBs 0-14.

The renumbering reuses DBs that held other apps' keys, so Redis was flushed
once (`scripts/flush-redis`, which also cleared pending Celery tasks) before
restarting every Redis-using Deployment. Verified live: env in all seven
apps matches, Open Klant's `get_solo()` still equals its database row, live
suite 79 passed.

## Open Zaak's notifications reach Open Notificaties (podiumd-tests handoff section 5c)

Open Zaak sent as client `openzaak`, but Open Notificaties checks a sender's
authorization through Open Zaak's Autorisaties API, where only Applicaties
`open-zaak` / `open-notificaties` (fixture SQL) existed: every Open Zaak
notification got 403, so nothing reached ZAC.

Now as ExternalsPodiumD (podiumd-infra uses the same ids): Open Zaak's
`configuration.data` has service `notificaties-api` with client `zaak`,
credentials `zaak` and `notificaties`, and Applicaties `zaak` /
`notificaties` (ExternalsPodiumD's uuids, all autorisaties); Open
Notificaties checks authorizations as `notificaties` and accepts JWTs from
`zaak` and `notificaties`. Not changed: Objecten still notifies as
`objectsapi` (ExternalsPodiumD: `objecten`).

Found live on the way: the first re-run failed with
`zgw_consumers_service_api_root_key` (the existing row kept the old
identifier `notifications-api` with the same api_root; the trap
ExternalsPodiumD's icat values document). Fresh clusters do not have that
row; this cluster's row was renamed once in Open Zaak's shell, then the Job
succeeded. Verified: as `zaak` and `notificaties` `GET /api/v1/kanaal` on
Open Notificaties 200, as `openzaak` 403; Open Zaak's own configured client
gets 200.

## Open Klant notifies Open Notificaties (podiumd-tests handoff section 5d); prune keeps foreign objects

Open Klant had no notifications service: its config Job was disabled. Now
enabled with podiumd-infra kees00's configuration: service
`notificaties-api`, client `zaak` (Open Zaak's), and its retry settings.
ExternalsPodiumD has none yet; included as optional functionality per the
reference-environments rule. podiumd-tests' bootstrap wired its own
service (`ptest-bootstrap-nrc`, same api_root) and removed it first, so the
`zgw_consumers_service_api_root_key` constraint did not hit. Redis DB 7
flushed afterwards. Verified live: `get_solo()` equals the database row,
`GET kanaal` via Open Klant's client 200, two `POST partijen` 201,
openklant-worker without 401/403.

Before that, the prune was fixed: it deleted every unowned object missing
from the render, which twice removed podiumd-tests' Secret
`podiumd-tests-credentials`. It now only deletes objects carrying this
chart's labels (`app.kubernetes.io/instance=podiumd-minikube` or
`app.kubernetes.io/managed-by=Helm`); a live dry run selected nothing.

`tests/test_pods.py` recognised one-shot Job pods by a hard-coded name
list, which missed the new `openklant-config`; it now uses the pod's
ownerReference (kind Job).

Coordination with podiumd-tests on this shared cluster: lock file
`infonl/.minikube-lock` plus messages before and after disruptive actions.

## The ZAC seed Job waits for ZAC (podiumd-tests handoff section 4)

On a fresh start `zac-productaanvraag-zaakafhandelparameters` failed for
good because ZAC was not up yet. ExternalsPodiumD and podiumd-infra make
ZAC wait for nothing (its liveness probe restarts it), and neither has this
Job (podiumd-infra seeds zaakafhandelparameters from outside the cluster),
so ZAC is unchanged and only our Job waits: a `wait-for-zac` init container
(same `python:3.13-alpine` image) polls `http://zac/rest/` until any answer
below 500, and the Job gets `activeDeadlineSeconds: 1800`.

Found live: the first version followed ZAC's 302 to
`http://keycloak.local/...`, which does not resolve in the cluster, so it
waited forever (242 polls while ZAC was Ready); it no longer follows
redirects. Verified with ZAC scaled to 0: the Job waited (20 polls), ZAC
started, the seed succeeded on its first attempt with 0 restarts.
A rolling restart is no test of this: the old ZAC pod keeps serving.

## TLS step (a): local CA and cert-manager (podiumd-tests handoff section 2)

How the reference environments do TLS (checked first): both terminate it
with one cert-manager `Certificate` holding every host
(ExternalsPodiumD: `global-tls` on an NGINX Gateway Fabric Gateway;
podiumd-infra: secret `podiumd-tls` on every Traefik Ingress), issued by a
Let's Encrypt ClusterIssuer; every backend calls Keycloak and the other apps
on their public `https://` hosts and trusts public CAs; ExternalsPodiumD
serves HTTP and HTTPS without redirect, podiumd-infra HTTPS only.

Step (a): `scripts/lib/pki.py` creates a local CA once per checkout in
`.pki/` (gitignored; `ca.key` 0600, 10 years) and, from
`provision-cluster`, installs cert-manager v1.12.2 (podiumd-infra v1.13.2;
ExternalsPodiumD has run chart v1.20.3 since 2026-09-14, see "NGF edge
aligned with ExternalsPodiumD" below) and a CA ClusterIssuer `podiumd-local-ca`
from that CA. Deviation: a local CA instead of Let's Encrypt, because
minikube has no public DNS. Verified live on Kubernetes 1.37: cert-manager
pods Running, ClusterIssuer Ready.

## TLS step (b): one certificate on Traefik, HTTP unchanged

`scripts/deploy` applies a cert-manager `Certificate` `podiumd-tls`
(podiumd-infra's name) in namespace `traefik` with every ingress host, from
ClusterIssuer `podiumd-local-ca`, and a Traefik `TLSStore` `default` that
serves it on `websecure` (which already had TLS on, with Traefik's own
self-signed certificate). The subcharts' Ingresses need no `tls:` section.
HTTP keeps working, as in ExternalsPodiumD (no redirect).

The hosts come from one place: `hosts.chart_hosts()` renders with every
profile and monitoring-logging on (`chart.everything_args`, also used for
provision's image list) and collects the Ingress hosts. It replaces the
hand-kept list in `lib/hosts.py`, which had drifted (it still listed
ita/kiss, which are disabled), and also feeds `update-hosts`.

Verified live: all 15 hosts answer over HTTPS with `--cacert .pki/ca.crt`,
with the same status as over HTTP; live suite 79 passed.

## TLS step (c): in-cluster DNS for the ingress hosts, CA trust in every pod

The reference environments call each other on public `https://` hosts,
through public DNS and with publicly trusted certificates. Minikube has
neither, so `scripts/deploy` now:

- adds a CoreDNS server block (`lib/dns.py`) answering every ingress host
  with Traefik's ClusterIP;
- applies ConfigMap `podiumd-ca` (`lib/pki.py`: the CA, certifi's public CAs
  plus ours, and a Java PKCS12 truststore made with `openssl pkcs12
  -jdktrust`) server-side, and mounts it via `manifests.trust_ca` in every
  workload and config Job with `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`,
  `NODE_EXTRA_CA_CERTS` and `JAVA_TOOL_OPTIONS` (not overriding a value a
  container sets itself). Other bare Jobs are skipped (immutable spec).

Incident, found live: the first version used the CoreDNS zone `local`. A
query goes to the most specific matching zone, so `*.cluster.local`
landed in that block and got SERVFAIL: for about 15 minutes
(11:57-12:12 UTC) new in-cluster lookups failed, objecttypen could not reach
Postgres and ZAC was restarted by its probes. Fixed by using the exact host
names as the block's zones; podiumd-tests was told.

Verified live: cluster names and `zac.local` resolve from a fresh pod;
Open Zaak's Python reaches `https://keycloak.local` with verification (200);
ZAC starts with the truststore (`Picked up JAVA_TOOL_OPTIONS`) and becomes
Ready; every pod Ready; live suite 79 passed. Java's HTTPS trust itself is
exercised in step (d), when ZAC's URLs switch to https.

## Open Notificaties kanalen with the reference filters

Since every deploy re-runs `opennotificaties-config`, its kanalen step
(`update_or_create`, never deletes) reset kanalen to what `values.yaml`
listed: `zaken` and `documenten` without filters, which stripped the filters
podiumd-tests' bootstrap had set (its filtered abonnementen broke after each
deploy). Both reference environments configure the kanalen themselves, with
filters. `values.yaml` now lists exactly ExternalsPodiumD's eight
(autorisaties, besluittypen, informatieobjecttypen, zaaktypen, zaken,
documenten, besluiten, objecten) plus podiumd-infra's internetaken,
klantcontacten and partijen, with their filters. `statussen` is in neither
and stays podiumd-tests'. Verified live: all eleven kanalen carry the
reference filters after the deploy; live suite 79 passed.

## TLS step (d1): login over HTTPS

As ExternalsPodiumD (backends call Keycloak on its public https host):

- Keycloak `KC_HOSTNAME=https://keycloak.local` with `KC_PROXY_HEADERS=xforwarded`
  (Traefik terminates TLS); `KC_HOSTNAME_BACKCHANNEL_DYNAMIC` removed.
- ZAC `contextUrl: https://zac.local`, `auth.server: https://keycloak.local`;
  PABC, ITA and KISS `authority` and Open Zaak's admin OIDC on
  `https://keycloak.local` (Open Zaak now via `oidc_op_discovery_endpoint`,
  as ExternalsPodiumD).
- The realm: `manifests.with_https` adds an `https://` twin of every
  `http://*.local` redirect URI and web origin (HTTP keeps working), applied
  to the rendered realm (`fix_realm`, which also does the PKCE switch) and
  to the live clients (`keycloak.sync_realm`, replacing the PKCE-only sync).
- Every deploy re-runs all Jobs in the render (all idempotent), and all of
  them get the CA: the ZAC seed Job's token URL is now https, and a changed
  Job spec cannot be applied over the existing Job.
- Tests: `tests/conftest.py`'s `traefik_ip` fixture resolves `*.local` to
  Traefik inside the test process, so `test_login_flow.py` uses the real
  `https://` URLs verified against `.pki/ca.crt` (its IP-plus-Host-header
  helper is gone); Playwright ignores certificate errors (Chromium would need
  the CA in an NSS database).

Found live, all fixed:

1. The realm sync's `kcadm` login and updates ran via `deploy/keycloak` while
   Keycloak was rolling out a new pod (KC_HOSTNAME changed): the update hit
   the other pod, which had no `kcadm` session, and failed. `sync_realm` now
   waits for the rollout and runs every `kcadm` call in one pod.
2. While reproducing that by hand I overwrote the ZAC client's redirect URIs
   with two entries; restored from the vendored realm plus https twins.
3. musl (the Alpine `python:3.13-alpine` seed Job) could not resolve
   `keycloak.local`: with `ndots:5` it first tries the host's search domain
   (`keycloak.local.info.local`), the host's DNS answers "no data", and musl
   gives up there (glibc continues). The CoreDNS block now also answers
   `<host>.<search domain>` for every non-cluster search domain with
   NXDOMAIN (`template` plugin; the `hosts` plugin answered SERVFAIL, which
   musl also gives up on), read from a pod's `resolv.conf`.
4. The seed Job had exhausted its retries during 3 and was recreated.

Verified live: realm clients in sync; seed Job succeeds against
`https://keycloak.local`; live suite 79 passed, including the HTTPS login
flow and the browser test.

## TLS step (d2): app-to-app over HTTPS

As ExternalsPodiumD, every app calls the others on their public https host:
all `http://<app>.podiumd-minikube` and bare `http://openzaak`,
`http://openklant`, `http://objecten` URLs in `values.yaml` (zgw_consumers
api_roots, ZAC's API URLs, objecttype URLs, notification callbacks) and the
`http://*.local` URLs (oidcUrl, CORS/trusted origins, Grafana root_url) are
now `https://<app>.local`; the ZAC seed Job calls Open Zaak on
`https://openzaak.local`. In-cluster http stays where ExternalsPodiumD keeps
it: PABC, the WireMock mocks (its api-proxy), Solr, metrics. (Corrected in
alignment round 3: KISS calls Objecten on its internal Service in
ExternalsPodiumD too, `http://objecten.podiumd.svc.cluster.local`.)

- `isHttps: true` for openzaak, openklant, objecten, opennotificaties,
  openformulieren and openarchiefbeheer; objecttypen's `IS_HTTPS=False`
  extraEnvVar and openarchiefbeheer's insecure-cookie override are gone
  (both chart defaults, as ExternalsPodiumD).
- Domains: `sites_config` with the public host in openzaak, objecten,
  objecttypen and opennotificaties `configuration.data`; Open Klant
  `siteDomain: openklant.local` (ExternalsPodiumD sets it there). This
  replaces the in-cluster `SITE_DOMAIN` from handoff 5: Open Zaak now builds
  `https://openzaak.local/...`.
- Tests: `host_url(hostname, path)` gives the real `https://` URL,
  `host_headers` is gone, and `REQUESTS_CA_BUNDLE` points at `.pki/ca.crt`;
  `test_zgw_service_reachability` treats `*.local` api_roots as in-cluster
  (pods resolve them to Traefik).

Verified live: every Deployment Ready, every Job Complete; Open Zaak's
`build_absolute_url` gives `https://openzaak.local/x`; Open Zaak and
Objecten services and the abonnement callback are https; live suite 79
passed (Django admin logins, productaanvraag flow and service reachability
all over https).

Known gaps: Open Zaak's fixture SQL keeps a compose-era service
`objects-api` at `http://objecten-api.local:8000` (unused); the merged
objecten shape has no `objecttypen.local` Ingress, so
`https://objecttypen.local` only works on the classic shape (the one
deployed here).

## Open Inwoner (podiumd-tests handoff 1)

New `openinwoner` profile (in `--full`): `podiumd.openinwoner` with
`podiumd.eck-operator` for its Elasticsearch, configured as
ExternalsPodiumD and podiumd-infra: Keycloak OIDC (realm client
`openinwoner`, vendored as a textual insert), Open Zaak services with
client `openinwoner` (new Open Zaak credential and Applicatie), selectielijst,
BRP/KvK/BAG on WireMock (ExternalsPodiumD's api-proxy paths), Open
Notificaties, `sites_config` `openinwoner.local`, digidMock, one replica.
Own Postgres DB `openinwoner` with postgis, Redis DBs 11/12 (chart
defaults), Ingress `https://openinwoner.local`.

- `keycloak.sync_realm` now also creates vendored clients missing from the
  live realm (`missing_clients`): the realm import only runs on an empty
  realm, so a new client would otherwise never reach a running cluster.
- Found live: podiumd's root `eck-operator` has
  `managedNamespaces: [podiumd]`, which renders its Role/RoleBinding in
  namespace `podiumd` (apply error "namespace from the provided object
  "podiumd" does not match"). Overridden to `podiumd-minikube`.
- Found live: without a nodeSet override the subchart's Elasticsearch
  requires credentials, and Open Inwoner sends none (search-index init
  container: `AuthenticationException(401 ... missing authentication
  credentials)`). Took ExternalsPodiumD's nodeSet: one node, anonymous
  superuser, 1g heap, 8Gi volume (without Azure nodeSelector/storage
  class). The volume size change needed a one-off delete of the
  Elasticsearch CR and its (empty) PVC: minikube's hostpath storage cannot
  expand.

Verified live: Elasticsearch green, every openinwoner Deployment Ready,
`openinwoner-config` Job Complete, `https://openinwoner.local/` 200, login
page carries `openinwoner-theme`, live Keycloak client `openinwoner`
present; suite 80 passed. Not verified: that a deploy without `--full`
prunes Open Inwoner (would take it away from podiumd-tests mid-run).

Follow-up: `eherkenningMock: true` next to `digidMock`, as every
ExternalsPodiumD environment (podiumd-infra sets digidMock only): the real
DigiD and eHerkenning are never reachable from minikube. The DigiD/
eHerkenning OIDC mock providers (Keycloak bsn/kvk scopes, OI
OIDCProvider rows, test inwoners/bedrijf) are not deployed config in
either reference project: ExternalsPodiumD seeds them with
`smoke-tests/scripts/seed-identities.sh`, so they belong to podiumd-tests'
seeding.

PABC login (podiumd-tests report): not a minikube bug. PABC 1.1.1 answers a
non-navigation request (no `Sec-Fetch-Dest: document`) with a 401 whose
Location has no `state`, so following it ends in "message.State is null or
empty" and a silent redirect to `/`. Logging in through `/api/challenge` as
a document navigation works (verified in-cluster).

## KISS and ITA (podiumd-tests handoff 3)

Profiles `kiss` and `ita` (both in `--full`), configured as ExternalsPodiumD
(choices confirmed by the user):

- KISS keeps the chart name `contact`, as ExternalsPodiumD: Deployment
  `contact-web`, host `https://contact.local`, database `contact`. Its
  register calls Open Zaak (JWT client `contact`, Applicatie `ebd9f2c0…`)
  and Open Klant (token) directly, as ExternalsPodiumD's icat/mayk; dim1 and
  podiumd-infra route every register through the podiumd-adapter to an
  e-Suite, which minikube does not have. The adapter still runs, for the
  medewerkers sync from Objecten. kiss-eck: one node with 2Gi, as
  podiumd-infra (ExternalsPodiumD runs three), plus Kibana.
  `templates/kiss/elastic-user-secret.yaml` creates `kiss-es-elastic-user`
  before ECK does, as podiumd-infra's ensure-kiss-elastic-secret.sh, so
  `settings.elastic.password` is the real password.
- ITA: database `ita` on the shared Postgres (it had its own bundled
  Postgres in the PKCE-only setup), `ita.ita.baseUrl`, Open Klant/Objecten
  tokens, Open Zaak client `ita` (Applicatie `86499f7a…`).
- Objecttypes: the podiumd chart's `create-required-objecttypen` Job, with
  an Objecttypen token `integratieteam`. It downloads each schema from
  GitHub only when it creates that objecttype, so later deploys need no
  internet. Objecten registers the seven objecttypes and gives tokens
  `contact` and `ita` the permissions of ExternalsPodiumD (icat). Known
  gap, as ExternalsPodiumD: KISS's logboek uses the `contact` token, which
  has no permission on Activiteitenlog.
- Keycloak: the vendored `kiss`/`ita` clients get https redirect URIs and
  the chart's client roles and mappers (roles claim, samaccountname).
  `keycloak.sync_realm` now adds vendored redirect URIs, protocol mappers
  and client roles to live clients, and declares the user attribute
  `samaccountname` as the chart's realm config.

Found live:

- Helm ignores eck-stack's own `enabled: false` defaults one chart level
  deeper (our umbrella over podiumd) and renders eck-fleet-server, which
  fails the render ("At least one of statefulSet or deployment is
  required"). Set explicitly in `podiumd.kiss-eck`.
- The Job takes the next objecttype primary keys; `seed-fixtures` loads
  the objecttypen fixture by primary key and would overwrite them on a
  fresh cluster. `manifests.AFTER_SEED_JOBS` makes deploy apply it after
  seeding.
- The Job lists existing objecttypes with `dataClassification=open` only;
  the fixture's Productaanvraag-Dimpact is `intern`, so the Job creates a
  second one (`11a5f7fd…`, as in the reference environments). Left as is.
- New databases never reached a running Postgres (I created Open Inwoner's
  by hand). `postgres.create_missing_databases` now runs the init SQL's
  statements for missing databases on every deploy.
- kcadm `--fields protocolMappers` returns mapper objects without their
  fields; `protocolMappers(name)` is needed (the first deploy failed with
  "Protocol mapper exists with same name").
- The minikube container was capped at 16 GiB while the node reports the
  host's memory, so the scheduler overcommitted and the node swapped until
  etcd/apiserver restarted (load 150+). The user raised it to 32 GiB live.
  `lib.memory`: provision sizes the node at half the memory Docker sees,
  and deploy/provision warn when the cap is smaller or below ~24 GiB for
  `--full` (measured: 18.4 GiB settled).
- After the thrash ZAC answered 500 (OPA "JSON Binding deserialization
  error" on RuleResponse) until a restart of the zac pod.
- `https://ita.local/` answers 401 to a non-navigation request, like PABC
  (302 to Keycloak as a page navigation).

Verified live: contact-web, ita-web, podiumd-minikube-adapter Ready; kiss
Elasticsearch and Kibana green; the seven objecttypes published with the
chart's UUIDs; `https://contact.local/healthz` and `/api/healthcheck` 200;
`https://ita.local/api/kanalen` 401; suite 93 passed. Not covered here: a
login with role Klantcontactmedewerker (needs a seeded user, podiumd-tests).

## Open Zaak's Objecten service

Open Zaak had only the vendored fixtures' service `objects-api` at
`http://objecten-api.local:8000` (a docker-compose host), so it validated
zaakobject URLs on `https://objecten.local` without credentials and got 401
(ZAC: "Failed to create a zaak ... HTTP 401"). Added ExternalsPodiumD's
zgw_consumers service `objecten-api` (`https://objecten.local/api/v2/`) to
Open Zaak's setup_configuration, with the fixtures' Objecten token
`openzaak` (read_and_write on Productaanvraag-Dimpact). The vendored rows
stay as ZAC ships them. Verified live: `Service.get_service` resolves an
object URL to `objecten-api` and GETs it with 200; suite 93 passed.

Also: the memory check warned against the user's deliberate 32 GiB cap
(below half the host). A running node is now only checked against the
measured `--full` need; half the host only sizes a new node.

## Edge request buffering (ITA logboek 403)

podiumd-tests: ITA's claim and add-klantcontact failed. ITA's logboek POST
to Objecten got 403. Cause: .NET `PostAsJsonAsync` sends the body chunked;
Traefik passes it through, and Objecten's uWSGI gives Django an empty body,
so ObjectTypeBasedPermission finds no `type` and denies. Reproduced: the same
POST with Content-Length got 400 (schema), chunked got 403.

ExternalsPodiumD's edge is Azure Application Gateway plus NGINX Gateway
Fabric (`pipelines/values/ngf.yml`); its `objecten-nginx` is only an
ExternalName to `objecten`. nginx buffers request bodies and forwards them
with a Content-Length, so ITA works there (TA's ITA tests pass on QA, says
the user). I first claimed ExternalsPodiumD runs Traefik; it does not
(`traefikMonitor.enabled: false`).

Fix: Traefik Middleware `buffering` (`templates/traefik/buffering.yaml`),
attached by `manifests.buffer_requests` to the Ingresses of the Django apps
Traefik reaches on uWSGI directly (objecten, objecttypen,
opennotificaties); the others have their own nginx or a Java/.NET server.
Found live: on every Ingress it broke Solr: Traefik's buffer also buffers
responses and answers an empty chunked response (Solr's 302) with 500
("vulcand/oxy/buffer: failed to read response, err: no data ready").

Verified live: `test_chunked_post_reaches_objecten` (chunked POST with
ITA's token gets 400, not 403); suite 94 passed.

## api-proxy for BRP, KvK and BAG (podiumd-tests handoff 6)

The handoff asked for hosts brp.local/kvk.local/bag.local. ExternalsPodiumD
instead runs podiumd's `apiproxy` (nginx, Service `api-proxy`), which every
app calls at `http://api-proxy/...`, with no public host. Per the user,
minikube follows ExternalsPodiumD:

- `podiumd.apiproxy` on (core), with ExternalsPodiumD's locations: BRP to
  brp-personen-mock (as there), KvK and BAG to WireMock instead of the real
  APIs. `resolverIp: 10.96.0.10` (minikube's kube-dns; the chart default is
  AKS's).
- ZAC, Open Inwoner, KISS and Open Formulieren (new brp-api/kvk-api/bag-api
  services, as ExternalsPodiumD) call A's exact `http://api-proxy/...` URLs.
- `https://api-proxy.local` serves the same paths to the tests;
  `templates/_helpers.tpl`'s `podiumd-minikube.ingress` now renders it and
  Open Inwoner's Ingress.
- WireMock: the KvK and BAG mappings load always (the api-proxy's targets;
  its nginx also needs the `wiremock` Service to exist at start); the
  `wiremock` profile is SmartDocuments only. WireMock's compose-era BRP proxy
  mapping (`brp-personen-wiremock`) had no caller left and is removed. The
  pod's checksum now hashes every mapping file: `AsConfig` returns nothing
  for SmartDocuments' binary `__files`.

Frank!Gateway: chart 4.9.3 and 4.10.0 still ship `apiproxy`; `frankgateway`
is opt-in ("none of the gemeenten today"). podiumd-infra ran it once on
johnb00 (outway only, no routes; `4.9.0-to-4.9.1-johnb00-validation.md`).
It requires OpenBao and etcd and has no `api-proxy` alias: apps are
repointed to `http://frankgateway-outway:9080/...` with the same paths.
Parked as its own optional step.

Verified live: `tests/test_api_proxy.py` (BRP person 999993653, KvK search
and basisprofiel with ZAC's Accept header, BAG address); suite 99 passed.

## OMC, Referentielijsten, Open Beheer (podiumd-tests handoff 7)

Optional profiles `omc`, `referentielijsten`, `openbeheer` (in `--full`),
configured as ExternalsPodiumD (dim1; OMC as icat, where it is enabled):

- Referentielijsten: Keycloak admin login (client `referentielijsten`),
  database on the shared Postgres, Redis DB 15. Image 0.7.4 as
  ExternalsPodiumD; podiumd-infra pins 0.7.3 because 0.7.4's probes failed
  there, which is the `REFERENTIELIJSTEN_PORT` service-link variable;
  minikube strips service links, and 0.7.4 runs. Bare uWSGI behind
  Traefik, so in `manifests.UWSGI_SERVICES`.
- Open Beheer: client `openbeheer`; Catalogi on Open Zaak (JWT client
  `openbeheer`, Applicatie `3690fccd…`), Objecttypen and Objecten token
  `openbeheer-token`, selectielijst. `apiDomain` set as ExternalsPodiumD's
  icat and podiumd-infra (dim1 leaves it empty, which renders the SPA's API
  URL as `https://`). Ingress to `openbeheer-nginx` (the SPA), as
  ExternalsPodiumD; the subchart's Ingress targets the Django Service.
  Redis DB 17.
- OMC: Notify URL `podiumd.omc.settings.notify.api.baseUrl`
  (`https://notify.invalid` until podiumd-tests' mock), ExternalsPodiumD's
  NotifyNL test key and template ids, Open Zaak client `omc` (Applicatie
  `746c65d7…`), tokens `omc` in Open Klant, Objecten (Afdeling, Groep,
  Activiteitenlog) and Objecttypen. No abonnement, as both reference
  environments (user's choice): podiumd-tests subscribes OMC.
- Keycloak: vendored clients `referentielijsten` and `openbeheer`, and the
  chart's client role `administrators` for them and for `openinwoner`
  (missed when Open Inwoner was added).
- Redis gets `--databases 32`, so the chart's default DBs (15, 17) exist.
- Storage hooks cover both Django apps (their podiumd PVs are Azure CSI).

Found live: the Keycloak sync gave up after 90s while Keycloak restarted
during a `--full` deploy that also started three new apps; raised to 180s.
OMC's `/Events/Version` needs a token too (ExternalsPodiumD's smoke test
signs one); `tests/test_omc.py` signs an HS256 JWT with OMC's secret.

Verified live: the four Deployments Ready, both config Jobs Complete (all
steps executed), live Keycloak clients created; suite 103 passed. Memory:
22 GiB of the 32 GiB cap.

## Frank!Gateway with OpenBao (profile frankgateway)

As ExternalsPodiumD's branch `feature/ontw-dim1-podiumd-4.9.3-frankgateway`
(podiumd-infra's johnb00 committed no values): OpenBao with a static seal on
Postgres and Keycloak login (openbao-config Job), Frank!Gateway outway only.
One replica each. Beyond the reference (user's choice, the chart runbook's
step 6): the outway carries the api-proxy's paths to the same mocks (the
chart's reference routes without their OpenBao API-key functions), and
`manifests.route_outbound` points the apps' `http://api-proxy/` ConfigMap
values at `http://frankgateway-outway:9080/` when the outway is rendered.
api-proxy stays for `https://api-proxy.local`.

- Seal key: generated once into `.openbao/seal-key` (gitignored, like
  `.pki/`; user's choice) and passed with `--set-file` on every render.
- `lib.openbao.bootstrap` after the Keycloak sync: initialises OpenBao once
  (`operator init`, recovery key and root token into `.openbao/`), waits
  until it holds the active lock, mints the config token into Secret
  `openbao-bootstrap-token` once (port of the chart's
  `scripts/openbao-mint-config-token.sh`, which the tarball does not ship),
  and re-runs the `openbao-config` Job.
- Keycloak: client `openbao` (role `uploaders`), group `vault-uploaders`;
  `keycloak.sync_realm` now also creates missing top-level groups with
  their client roles. `templates/openbao/keycloak-secret.yaml` rendered the
  Secret the config Job reads, which the chart only renders with its
  Keycloak operator (removed 2026-10-28: minikube runs that operator now).
- Fixed gateway admin keys: the chart's `lookup` never finds the Secret
  under `helm template` and would regenerate them on every render.

Found live:
- The `-active` Service has no endpoints until OpenBao is unsealed, so the
  bootstrap talks to pod 0's own listener (127.0.0.1:8200).
- Right after init, writes failed with "local node not active but active
  cluster node not found": with HA storage a node takes writes only once it
  holds the lock; the bootstrap waits for `is_self`.
- A failing `kubectl exec ... env BAO_TOKEN=...` printed the root token in
  the error (the command line). The token now travels on stdin.
- The Keycloak sync timed out (180s) once more while Keycloak restarted
  with a changed realm ConfigMap during a `--full` deploy; the next deploy
  synced. Not understood yet.

Verified live: OpenBao initialised, unsealed, configured (OIDC, uploader
policy, group alias); seed Job applied 5 routes; BRP, KvK and BAG answer
200 through the outway; ZAC's ConfigMap points at it; suite 108 passed.

## Keycloak sync timeout: the terminating pod

The realm sync timed out exactly on deploys where Keycloak rolled out ("1 old
replicas are pending termination"). `rollout status` reports success while
the old pod is still listed (Running, Ready, with a `deletionTimestamp`);
the sync pinned `items[0]` of `-l app=keycloak`, which is by name, so the
ReplicaSet hash decided whether it took the old pod. kcadm against a pod
that terminates and then is gone fails every time, and `_clients` treats a
failure as "still starting" until the timeout. Reproduced live: right after
`rollout status`, both pods listed, the old one deleting.

Fix: `kube.first_pod(selector)` returns a Ready pod without a
`deletionTimestamp` (`kube.serving_pod`); the Keycloak sync and seeding use
it (seeding had the same flaw). The timeout raise to 180s (a wrong guess at
slow starts) is reverted to 90s. Verified live: a sync right after a
Keycloak restart took 23s.

## OMC out of --full

OMC 1.17.19 answers every notification from Open Notificaties 1.16.2 /
Open Zaak 1.29.3 with 206 (inner 422): their root property `source` is not
in its model, and it rejects unknown root properties. Reproduced live: the
same event without `source` passes deserialisation and reaches Open Zaak;
with it, OMC reports "more root 'notification' properties than expected by
the POCO model", cases `source`. Every reference environment runs these
versions; no project sets an option for it, and TA's OMC test accepts 206
as a pass. Per the user, OMC is out of `--full` (values kept, `omc.enabled`
plus `podiumd.omc.enabled` still turn it on) and podiumd-tests disables its
OMC tests, until a fixed OMC exists.

## Deploy waits for readiness

`scripts/deploy` printed "Done." without waiting for rollouts other than
Keycloak's or for the config Jobs (only the storage Job, CRDs, Keycloak,
seeding's objecten/objecttypen `available` and OpenBao were waited on), and a
failed config Job went unnoticed. It now ends with `_wait_ready`: `rollout
status` for every rendered Deployment and StatefulSet, then every rendered
Job complete, failing with the names of failed Jobs (900s limit).
Investigated after a transient podiumd-tests failure right after a deploy,
which turned out to be podiumd-tests' own CA-bundle race, not a rollout gap.
Verified live: a `--full` deploy passed the wait; suite 106 passed
immediately after.

## Postgres max_connections 500

podiumd-tests ran out of Postgres connections in a full run ("remaining
connection slots are reserved for roles with the SUPERUSER attribute"). At
rest 78 of the default 100 were held, all idle Django persistent
connections (opennotificaties 24, openformulieren 12, openzaak 12, ...).
`max_connections=500` as podiumd-infra sets on its Azure Postgres
(`scripts/create-postgresql-databases.sh`; its PgBouncer is off by
default). Verified live: `show max_connections` 500; suite 106 passed.

Found while verifying: the Postgres restart failed the first attempt of
two config Jobs (connection refused); their retries completed, and the
deploy's readiness wait passed. `test_no_pods_in_bad_phase` now accepts a
failed pod of a Job that completed. The failed-Job stop of the readiness
wait was tested with a throwaway Job that exits 1: it stopped after 5s,
naming the Job.

## NGINX Gateway Fabric, build phase (next to Traefik)

ExternalsPodiumD's edge is NGINX Gateway Fabric 2.6.7 (behind Azure's
Application Gateway), not Traefik; podiumd-infra runs Traefik. Per the user,
minikube switches to NGF, built next to Traefik first so podiumd-tests is
not disturbed, and switched at a moment agreed with podiumd-tests.

- `lib.gateway.install` (also in provision-cluster): Gateway API CRDs
  v1.5.1 standard and NGF 2.6.7 in `ingress-basic`, with ExternalsPodiumD's
  ngf.yml minus AKS parts (one replica each, dnsResolver = kube-dns for
  ExternalName backends, LoadBalancer Service).
- `lib.gateway.apply` (deploy, when NGF is installed): Certificate
  `podiumd-tls` in `ingress-basic` (`tls.certificate`, shared with Traefik's),
  Gateway `public-gateway` with A's listeners, and per rendered Ingress host
  an HTTPRoute in A's shape (URLRewrite hostname, X-Forwarded-Host/Proto
  https/Port 443) to an ExternalName Service named after the app's Service,
  as A's services-gateway.yml; named ports resolved from the render; routes
  no longer rendered are deleted.
- No ClientSettingsPolicy, as ExternalsPodiumD (user's choice): nginx's 1 MB
  request-body limit applies. No test in podiumd-tests, TA or
  ExternalsPodiumD uploads more than a few bytes, so nobody knows whether
  uploads above 1 MB work in ExternalsPodiumD. `tests/test_edge.py` posts
  2 MB to Open Zaak and expects 413 on the Gateway (skipped on Traefik).
- Tests: `PODIUMD_EDGE=gateway` points the suite at
  `ingress-basic/public-gateway-nginx`.

Found live: test_pkce used plain `http://<edge ip>` with a Host header.
Through the Gateway, which sets X-Forwarded-Proto https on every listener
as ExternalsPodiumD does, Keycloak sets Secure cookies and the plain-http
form post got 400. The test now uses the https host URLs like the rest of
the suite.

Verified live: Gateway Programmed, all 22 HTTPRoutes accepted; suite 107
passed on the Gateway, 106 on Traefik (the 2 MB test skips there).

NGF follow-up: podiumd-tests' pre-switch run (209 passed) found the KISS
login failing on the Gateway: POST /signin-oidc → 502, nginx "upstream sent
too big header". KISS's answer carries a 3.4 KB session cookie, about 5 KB
of headers, over nginx's default 4 KB proxy_buffer_size. ExternalsPodiumD
configures no buffers and has no test that logs in to KISS behind NGF (TA's
active KISS login runs on QA's Traefik), so it most likely has the same 502.
Per the user: `gateway.proxy_settings_manifest`, a ProxySettingsPolicy on
public-gateway (proxy_buffer_size 16k, proxy_buffers 4 16k,
proxy_busy_buffers_size 32k), recorded as a deviation; writeup for
ExternalsPodiumD in the untracked `ngf-response-header-buffer-issue.md`.
Verified: policy Accepted, the directives in `nginx -T`.

## Switched to NGINX Gateway Fabric

After podiumd-tests' pre-switch run through the Gateway (227 passed, KISS,
ITA, PABC, OI and ZAC logins included):
- `paths.EDGE_NAMESPACE`/`EDGE_SERVICE` (ingress-basic/public-gateway-nginx)
  replace Traefik's; `kube.edge_ip`, CoreDNS (`dns.apply_hosts`), tunnel,
  update-hosts and show-port-mappings use them; tests' fixture `edge_ip`.
- Gone: Traefik's install (provision), its TLSStore and Certificate
  (`tls.certificate` is now only the Gateway's), the `buffering` Middleware
  and `manifests.buffer_requests` (nginx buffers request bodies itself), and
  every `className: traefik` (the Ingresses only feed `lib.gateway` now).
  `gateway.apply` fails when NGF is missing.
- Live: deploy moved CoreDNS to the Gateway; then `helm uninstall traefik`,
  namespace `traefik` and its 21 CRDs deleted.

Verified live: suite 107 passed through the Gateway alone, ITA's chunked
logboek POST included (no middleware), and the 2 MB request rejected.

## Fresh rebuild (teardown, provision, deploy --full)

First build from empty since the TLS, Gateway, OpenBao and database-step
work, agreed with podiumd-tests. Found and fixed (all invisible on the
long-lived cluster):
- `teardown-cluster`/`reset-namespace` delete the vault with Postgres; the
  stale `.openbao/root-token` made the bootstrap refuse. Now moved aside
  (`openbao.forget_vault`); the seal key stays.
- `manifests.images` took the line after a bare `image:` key (a CRD schema),
  so provision tried to pull "description:".
- minikube now defaults to containerd (the old profile ran Docker); six
  parallel `minikube image load`s into containerd lost 23 images without an
  error. Loads are sequential and verified against `minikube image ls`.
- The storage Job mounts the CA trust ConfigMap, which deploy created only
  after the storage hooks: the Job waited forever. Trust comes first now.
- CoreDNS read the Gateway's Service before the Gateway existed (NGF creates
  it asynchronously). Gateway first, then wait for the Service, then DNS.
- `create_missing_databases` exec'd into a Postgres pod still starting; it
  waits for the rollout.
- The readiness wait used `rollout status`, which gives up at the 600s
  progress deadline; Open Inwoner passes it on a first deploy while its
  search-index init waits for Elasticsearch, yet converges. It polls
  updated/ready replicas now (`deploy.rolled_out`).

Result: deploy --full green from empty; OpenBao initialised and unsealed,
6 profile databases created by the init SQL, objecttypes created after the
fixtures, Postgres max_connections 500; node at 46.8 GiB (half the host),
20.6 GiB used.

Fresh rebuild, continued: `scripts/setup-tunnel` does not work on this host.
It caches sudo credentials up front and then starts `minikube tunnel`
detached, but Debian's sudo caches per terminal (timestamp_type=tty), so the
detached tunnel could not add its route ("sudo: a terminal is required") and
the Gateway stayed `<pending>`. Running `minikube tunnel --cleanup` and then
`minikube tunnel` in a terminal of its own (as the user, not root) works.
Open: rework setup-tunnel (user's choice pending). Suite on the fresh
cluster: 107 passed.

setup-tunnel reworked (user's design): it adds the route `10.96.0.0/12 via
<minikube ip>` with `sudo ip route replace` in the foreground (password asked
in the user's terminal), then starts `minikube tunnel` detached; the tunnel
finds the route present and needs no sudo ("router: no errors"). `setup-tunnel
stop` stops the tunnel and removes the route. Found live: it first also ran
`minikube tunnel --cleanup`, which after cleaning starts a new tunnel and
keeps running, so stop hung; dropped. Verified live: stop removed the route
and the IP, start brought both back (zac.local 302), the tunnel in the
background without sudo.

## Memory baseline and budget test

`tests/test_memory.py` records and checks memory (user's request: a reference
to check improvements and regressions against). It reads the node's use from
`docker stats` and each container's working set from `crictl stats` in the
node, keyed `namespace/workload/container`, and fails when the node is over
the laptop budget (16 GiB default, 20 GiB with any optional profile) or a
container is more than 20% + 64 MiB above `tests/memory-baseline.json`.
`--update-memory-baseline` rewrites that file.

First baseline, 2026-10-08, `deploy --full` (OMC off) plus podiumd-tests'
bootstrap objects, right after its bootstrap: node 22.5 GiB, containers
19.9 GiB over 69 containers. The budget test fails: 2.5 GiB over the 20 GiB
budget. Largest: KISS Elasticsearch 1.8 GiB (heap sized from its 2Gi
limit), Open Inwoner Elasticsearch 1.5 GiB, Open Inwoner low-latency worker
1.2 GiB (Celery -c 8), ZAC 1.1 GiB, Open Inwoner 0.9 GiB (4 uWSGI processes),
Open Formulieren 0.9 GiB and its worker 0.8 GiB, Open Zaak worker 0.7 GiB
(Celery -c 4, the chart default; ExternalsPodiumD sets none), kube-apiserver
0.8 GiB, Kibana 0.6 GiB.
Per-process PSS: a Celery prefork child 100-195 MiB, a uWSGI process
160-240 MiB.

## Memory savings, first round

Capacity only, ranked by measured saving (user's choice of the proposals):
Celery `-c 1` for the openzaak, openformulieren and openinwoner workers and
the openinwoner low-latency worker (chart defaults 4 and 8; ExternalsPodiumD
and podiumd-infra set none); explicit 512m heaps for both Elasticsearch
clusters; KISS `contact-web` 1 replica (chart default 2). The openinwoner
chart ignores `worker.concurrency` (only the low-latency worker gets an env
var), so its image default `CELERY_WORKER_CONCURRENCY:-4` is set through
`extraEnvVars`.

Found live: a 1Gi limit OOMKilled the KISS Elasticsearch (8.19) with a 512m
heap; the Open Inwoner one ran at 943 of 1024 MiB. Both keep
ExternalsPodiumD's 1536Mi limit; the heap sets the usage. The deploy had said
"All workloads rolled out" while ECK was still restarting Elasticsearch: the
readiness wait covered only rendered Deployments/StatefulSets, and ECK's
StatefulSets are not rendered. `deploy.rolled_out` now also reads the
Elasticsearch and Kibana resources' own status (current generation, phase
Ready, health green or yellow).

Result, settled 3 minutes after the deploy: node 22.5 -> 19.3 GiB (budget
20 GiB, test_memory passes), containers 19.9 -> 16.5 GiB. Largest drops:
low-latency worker -983 MiB, KISS Elasticsearch -610, Open Inwoner
Elasticsearch -565, the three workers -414 to -501 each, contact-web -119.
Suite: 109 passed.

## Memory savings, second round: uWSGI

The user pointed out that every Maykin app runs uWSGI. Measured per app: five
ran 4 web processes (image default `UWSGI_PROCESSES:-4`: objecten,
opennotificaties, openarchiefbeheer, openformulieren, openinwoner), five
already 2 (chart values). Neither ExternalsPodiumD nor podiumd-infra sets
uWSGI values. All ten now run 2: `settings.uwsgi.processes: 2`, and for
openarchiefbeheer `extraEnvVars` `UWSGI_PROCESSES=2` (its chart has the key
but no template reads it). Result: node 19.3 -> 18.4 GiB, containers 16.5 ->
15.6 GiB (openinwoner -443 MiB, openformulieren -289, objecten -195,
openarchiefbeheer -179, opennotificaties -165). Suite: 109 passed.

The readiness wait still had a gap, found on the uWSGI deploy: it reported
"All workloads rolled out" while the new openinwoner pod was 0/1, because
`readyReplicas` also counts the old pod during a rolling update.
`deploy.rolled_out` now also requires that no old pods remain
(`status.replicas <= updatedReplicas`).

KISS `contact-smoelenboek-sync` failed on every run (found by podiumd-tests'
test_jobs_succeeded): the sync signs an HS256 token for the adapter with the
`contact_intern` client secret, and our 20-character dev value is below
HS256's 256-bit minimum (IDX10720). ExternalsPodiumD configures the same
keys with a generated secret. The dev value (`syncJobs.medewerkers.clientSecret`
and `adapter.secret`, which must match) is now 46 characters; a manual run
completes and indexes search-smoelenboek.

## Memory savings, third round (user: "do all 5")

The user corrected "under budget, so not needed": the budget is a ceiling,
usage stays minimal (laptop-resources.md updated). Applied:

- `manifests.limit_runtimes` adds `CAPACITY_ENV` to every container:
  `DOTNET_gcServer=0` (ASP.NET defaults to server GC, one heap per visible
  CPU; brp-personen-mock 900 -> 115 MiB, contact-web 197 -> 68) and
  `APISIX_WORKER_PROCESSES=2` (APISIX's `auto` started 25 nginx workers;
  Frank!Gateway outway 514 -> 60 MiB). Each runtime ignores the other's.
- Kibana off (`podiumd.kiss-eck.eck-kibana.enabled: false`, 711 MiB; no
  test in either repo uses it; ExternalsPodiumD runs it). prune now also
  covers the ECK kinds (`manifests.ECK_KINDS`), which removed the live Kibana.
- ZAC `-Xmx768m` (ExternalsPodiumD 1024m).
- The live node capped at 6 CPUs (`docker update --cpus=6 minikube`), the
  default `provision` already passes to `minikube start`; this node had been
  created without a cap and saw all 24 host CPUs.

Result, settled: node 18.4 -> 16.6 GiB, containers 15.6 -> 13.1 GiB.

Found live: the env change touched every pod template, so every pod
restarted at once, Postgres included. `dns.apply_hosts` then exec'd into
`deploy/postgres`, which picked the terminating pod ("container not found"),
and the deploy failed. Every exec into Postgres or Redis (dns, postgres,
services, pabc) now goes through `kube.first_pod`, which waits up to
`POD_TIMEOUT` for a serving pod. During that restart wave the liveness
probes restarted openklant and the openinwoner worker once; both recovered.
The first baseline of this round was taken too early (openinwoner-worker
before its Celery child forked: 106 instead of ~265 MiB), so
`--update-memory-baseline` now refuses while a container is younger than
5 minutes.

## ClamAV: measured cost (not enabled)

Both reference projects deploy ClamAV (podiumd-infra `clamav.enabled: true`;
ExternalsPodiumD sets no `enabled`, and podiumd's condition key is unset, so
it renders). minikube has `podiumd.clamav.enabled: false`. Measured with a
temporary `deploy --full --set podiumd.clamav.enabled=true`, then removed:

- clamd 973 MiB PSS (signature databases in memory: main.cvd 89 MB, daily.cvd
  23 MB, bytecode.cvd 0.3 MB on disk), freshclam 10 MiB; node 16.6 -> 17.7
  GiB. `ConcurrentDatabaseReload no` is already set (no 2x peak on reload).
- A second clamd in the same pod with daily + bytecode only (no main): 658
  MiB, EICAR still found.
- One-signature hash database (`44d88612...:68:Eicar-Test-Signature`, the
  daily.hdb line): 13 MiB, EICAR found as `Eicar-Test-Signature.UNOFFICIAL`.

Found live: podiumd's ClamAV PVC uses storage class `managed-csi` (Azure), so
the pod stays Pending on minikube (`persistentVolume.storageClass: standard`
fixes it); the chart enables an HPA (max 5 replicas). prune left the HPA, two
ConfigMaps and the ServiceAccount (kinds it does not cover); removed by hand.

ClamAV profile (user's choice: EICAR-only, opt-in, in `--full`): clamd loads
one hash signature from ConfigMap `clamav-signatures`, mounted at
/var/lib/clamav over the image's bundled official databases (podiumd's
`clamdConfig` text reads that directory and wins over `clamdConfigDict`;
the first try with a `/signatures` directory loaded the bundled databases and
was OOMKilled at 128Mi). `extraArgs: [--foreground]` makes the image exec
clamd directly, so freshclam never runs and no internet is needed. No PVC,
no HPA. Measured: clamd 19 MiB PSS, ready 6s after start;
`tests/test_clamav.py` finds EICAR and passes a clean file. Open Inwoner's
`enable_virus_scan` (clamav:3310) is podiumd-tests' wiring.
Found live: a StatefulSet does not replace a crash-looping pod when its spec
changes; `kubectl delete pod clamav-0` was needed once.

prune now also covers ConfigMaps, ServiceAccounts and HPAs (ClamAV's were
left behind), receives the whole render (large ConfigMaps and after-seed
Jobs included), and keeps `podiumd-ca` (`prune.SCRIPT_MADE`), which
`pki.apply_trust` creates outside the render with our labels.

## Known gaps, checked

- KISS logboek (user: option a, copy ExternalsPodiumD): both reference
  projects point `kiss.settings.logboek` at the Activiteitenlog objecttype
  with the `contact` token, which has no Activiteitenlog permission (only
  `ita` has). Objecten filters silently: `GET objects?type=<Activiteitenlog>`
  with KISS's LOGBOEK_TOKEN gives 200, count 0. Kept as the references;
  podiumd-tests pins it with a test; untracked writeup
  `kiss-logboek-activiteitenlog-permission-issue.md` for ExternalsPodiumD.
- BRP on the Frank!Gateway outway: not a gap. The chart's routes doc puts
  the real BRP on the outway and its in-cluster mock example on `internal`;
  the values comment said otherwise and is corrected.
- Productaanvraag-Dimpact: podiumd-infra (QA) has one objecttype, the chart
  Job's fixed `11a5f7fd-013e-4e29-9cd1-738249fc3479`, registered in Objecten
  with permissions for the `zaak` and `formulier` tokens; podiumd-testautomation
  seeds no productaanvraag objecttype. minikube also has ZAC's fixture
  objecttype `021f685e...`, which all of its own wiring uses (form Job, Open
  Zaak token, flow test); `11a5f7fd` is unused here.

## KvK through KvK's test API; one Productaanvraag-Dimpact (user's choices)

KvK (podiumd-tests asked; both reference projects do it): the api-proxy's
kvkSearch/kvkBasic/kvkBranch go to `https://api.kvk.nl/test/api/...` with
Host `api.kvk.nl` and KvK's public test-environment key (as podiumd-infra;
ExternalsPodiumD dim1 the same routes with a REP placeholder key). KvK calls
need internet. The KvK WireMock mappings are removed (vendored
`wiremocks/kvk-wiremock/` deleted); BAG stays on WireMock (Kadaster's key is
not public). Tests use KvK's test dataset (68750110 "Test BV Donald").
Frank!Gateway outway: the chart routes doc's KvK routes (`/test/` rewrite,
key read from OpenBao at request time by openbao-secret-header.lua).
`lib.openbao` now stores the key at `secret/frankgateway` field
`kvk_api_key` and mints the outway's scoped reader token (policy
`frankgateway-reader` on `secret/data/frankgateway` and `/*`) into Secret
`frankgateway-openbao-token`, which the chart expects but never creates; the
outway restarts once to read it (OPENBAO_TOKEN is an env var). The token
minting is shared with the config token (`_mint_token`), and the Secret now
goes over stdin; before, the config token was on kubectl's command line.

Productaanvraag-Dimpact as podiumd-infra: one objecttype, the chart Job's
`11a5f7fd-013e-4e29-9cd1-738249fc3479`; Objecten registers it; the ZAC and
Open Formulieren tokens get `read_and_write` on it only (were is_superuser;
podiumd-infra's `zaak` and `formulier`); Open Zaak's objecten-api service
uses Open Formulieren's token (podiumd-infra's Open Zaak uses `formulier`).
ZAC's fixture objecttype `021f685e...` is left out at seed time
(`seed.without_objecttype`, the vendored files unchanged).
Live: the deploy minted the outway's reader token and restarted it; the
existing `021f685e...` rows were deleted by hand (seeding skips existing
data): in Objecttypen the type and its version, in Objecten 20 objects with
20 records (the fixture's demo objects and earlier flow-test objects), the
type and its 5 permissions. Verified: KvK search and basisprofiel through the
api-proxy and the outway (key from OpenBao) answer for 68750110; the
productaanvraag flow passes on `11a5f7fd`; suite 111 passed.

## Restart after a reboot (scripts/start-cluster)

After the user's laptop reboot (`minikube start`, `setup-tunnel`) every pod
came back except ZAC: it booted while Open Zaak was still down, got a 502
from the Catalogi API, and WildFly gave up on the deployment
(`WFLYCTL0080`); its liveness probe (`/health/ready`, 16 x 30 s) restarts it
only after about 8 minutes. The user found that wait too long. New
`scripts/start-cluster` (`lib.restart`): `provision.start_node`, waits for
every workload except ZAC (`deploy.rolled_out`), restarts ZAC once when its
log shows the failed boot, then `tunnel.setup_tunnel`. ExternalsPodiumD sets
no other ZAC probes, so they stay; a manual `rollout restart deploy/zac` did
it this time, and the suite passed (111).

## Unused fixture rows removed

Open Zaak's fixture SQL (07-setup-zac-config-after.sql) inserts four
zgw_consumers services on docker-compose-only hosts: Objects API
(objecten-api.local:8000), Objects API IntelliJ, Open Notificaties and Open
Archiefbeheer (host.docker.internal). No Open Zaak configuration points at
them (checked every Service foreign key live; NotificationsConfig uses our
notificaties-api), so `templates/postgres/configmap-fixtures.yaml` filters
those INSERTs out; the vendored file stays as ZAC ships it. The Objecten
fixture token `openzaak` only served the compose Objects API row and is
left out at seed time (`seed.without_token`). Live: the 4 services and the
token (with its 2 permissions) deleted by hand; suite 111 passed.

## JVM and .NET memory tuning (user: "apply 1 and 2 and measure")

Only ZAC runs WildFly and only Keycloak runs Quarkus; .NET runs in five
apps. Measured after the suite and 5 idle minutes, against the same
containers before: Keycloak 592 -> 416 MiB and Solr 425 -> 214 MiB with
`-Xms64m` and the serial GC (Keycloak's kc.sh sets `-XX:+UseG1GC`, so
`JAVA_OPTS_APPEND` adds `-XX:-UseG1GC`; Solr's GC is `GC_TUNE`). The .NET
apps with `DOTNET_gcConcurrent=0` and `DOTNET_GCConserveMemory=7` in
`CAPACITY_ENV`: 475 -> 364 MiB together. ZAC: the serial GC grew it
(1056 -> 1189 MiB, heap committed near -Xmx); G1 with `-Xms64m` and a periodic
cycle stayed at 1051 (G1 keeps up to 70% free heap); G1 with
`MinHeapFreeRatio=10 MaxHeapFreeRatio=30` and the periodic cycle: 882 MiB
(heap 390 committed for 340 used). WireMock needs nothing: its 256Mi limit
gives a 64 MiB heap and the serial GC. Node 14.1 -> 13.7 GiB; suite 111
passed; baseline refreshed. All settings and their checks are listed in
`.claude/memory/memory-tuning.md` (new, imported in CLAUDE.md).

## ZAC's docker-compose demo data removed (user: remove A and B)

Read-only audit of the vendored files and fixture contents against this
repository and podiumd-tests: unused were ZAC's other zaaktypes
(test-zaaktype-2/-3, bpmn-test-zaaktype-1..5) with test-2/3's deelzaaktype
link, three demo documents (attachments of the removed productaanvraag demo
objects), Open Zaak's BAG service (no Open Zaak configuration uses it;
ExternalsPodiumD gives Open Zaak no BAG service), the five demo objecttypes
(Boom, Straatverlichting, Melding, Taak, FormIO) with their objects, and two
Objecttypen fixture tokens; plus `init-zac-database.sql` (a copy of
`00-create-databases.sql`), `openarchiefbeheer/data.yaml` (named only in a
comment) and the fake test PDF. podiumd-tests confirmed none is used there.

`templates/postgres/configmap-fixtures.yaml` loads only `01`, `05` and `07`
of Open Zaak's fixture SQL and filters `07` down to its sequence resets
(also the notifications UPDATE, which named a fixture service that no longer
exists and could have emptied Open Zaak's notification setting on a fresh
cluster). With every fixture objecttype gone, the Objecten/Objecttypen
fixtures held nothing used: the tokens, services and notifications setting
come from values.yaml, the admin users from `configuration.superuser`
(the images' start scripts), and the chart Job creates its objecttypes
published. So `lib.seed`, `scripts/seed-fixtures`, the three demodata
files, `manifests.AFTER_SEED_JOBS` (the objecttypen Job no longer has to
wait for loaddata) and `kube.django_shell` are removed. Found on the way:
the earlier `021f685e` seed filter missed the classic fixture's
`object_type_id` fields, so its objects would have failed loaddata on a fresh
cluster; moot now. NOTES.md rewritten as source, change and consumer per file.

Live: in Open Zaak 3 documents, 7 zaaktypes (126 dependent rows), 25 orphaned
informatieobjecttypen and 2 besluittypen in catalogus ALG (PTEST untouched),
the BAG service; in Objecttypen the 5 objecttypes and 2 tokens; in Objecten
the 5 objecttypes with 16 objects and 20 records. Suite: 110 passed, and the
memory test flagged Open Inwoner and Postgres, which had grown from
podiumd-tests' full tier (active page cache, warm workers, no leak); the
baseline is now refreshed after a full tier (memory-tuning.md).

## Fresh rebuild (2026-10-08) and the lock

Rebuild from empty with podiumd-tests' agreement: teardown -> provision ->
deploy --full, green; the fresh cluster has exactly the 8 reference
objecttypes, only zaaktype-test-1 and our own services in Open Zaak, the
outway's OpenBao reader token, ClamAV; suite 111 passed. Found:

- The CPU cap was never applied by provision: minikube's docker driver
  applies `--memory` but ignores `--cpus` on Linux (NanoCpus 0 on the fresh
  node; the earlier cap was a manual `docker update`). `provision.start_node`
  now runs `docker update --cpus` itself.
- My long background job (teardown + provision + deploy) hit the 10-minute
  limit of the agent's background shell and was killed during deploy (at
  the pabc-migrations wait); the deploy was rerun as a detached process and
  finished green. Long runs go into a detached process with a log file.
- The live test `test_pabc_migrations_guard` deletes the pabc-migrations Job
  and restores it with `apply-pabc-migrations --force`; with the cluster
  locked, the new lock refused the restore and the Job stayed deleted. The
  Job was restored inside the hold; the test now holds the lock itself or
  skips when someone else holds it (it deleted the Job without a lock).

The lock (user: "build the lock"): until now a convention between the two
agents (podiumd-tests' CLI took it atomically, I took it by hand, people did
not know it). `lib.lock` takes the same file in podiumd-tests' format
(O_EXCL); `lock.holding` makes deploy, reset-namespace, teardown-cluster,
start-cluster, provision, apply-pabc-migrations, flush-redis and
`setup-tunnel stop` take it themselves; a hold is marked in the environment
(`MINIKUBE_LOCK_HOLD`), so scripts started inside it (`cluster-lock run`,
deploy calling pabc) do not block on it. `scripts/cluster-lock`
status/take/release/run/break; a hold older than 2 hours is flagged as
possibly stale. README section "Shared cluster: the lock".

## show-cluster-status

`scripts/show-cluster-status` (`lib.status`, user's design approval): node
memory and CPU against the docker cap and the laptop budget, disk, running
profiles, how long ago the youngest container started (settled or not),
tunnel/edge/`/etc/hosts`, the lock, problems (pods not Ready, restarts in the
last hour, failed Jobs) and the containers by working set and CPU against
the baseline (`!` above the tolerance). The measuring moved out of
`tests/test_memory.py` and the profile detection out of `tests/conftest.py`
into `lib.status`, which both now import, so the script and the tests
measure and mark the same way. CPU per container comes from two `crictl
stats` samples a second apart. Runs in about 6 s.

## Fixed edge IP 10.96.0.200

The user asked why the edge IP kept changing: minikube tunnel exposes a
LoadBalancer Service at its ClusterIP, which Kubernetes picks at random per
Service; the Traefik Service was never recreated (10.111.241.129 for
months), the NGF switch (10.105.251.255) and today's rebuild (10.97.186.76)
each created a new one, and every change broke /etc/hosts. NGF's Helm
values now patch its Service with `spec.clusterIP: 10.96.0.200` (static
band of 10.96.0.0/12), `gateway.install` upgrades NGF on every provision
instead of skipping it, and `gateway.apply` recreates the Service once when
it lacks that IP (a ClusterIP is immutable). Verified: provision + deploy
recreated it once, edge and CoreDNS on 10.96.0.200, suite 111 passed.
Found on the way: `cluster-lock run` named its command argument `command`,
which overwrote argparse's subcommand dest, so `run` fell through and did
nothing; fixed, with a CLI test.

From podiumd-tests' full tier on the fresh cluster (265 passed): Tempo was
OOMKilled twice at its 256 MiB limit under the traces; next memory round.

## GOMEMLIMIT for Go runtimes (user: "go ahead with the Tempo memory round")

Tempo was OOMKilled twice at its 256 MiB limit under podiumd-tests' full
tier: the Go runtime only collects when its heap has doubled (GOGC=100) and
knows nothing of the cgroup limit. `manifests.limit_runtimes` now gives every
container with a memory limit `GOMEMLIMIT` from its own `limits.memory`
(downward API `resourceFieldRef`), so Go programs (Tempo, Grafana,
Prometheus, otel-collector, OpenBao, Mailpit, the ECK operator) collect
harder near their limit; other runtimes ignore the variable, and a value the
container sets itself wins. Raising Tempo's limit was the alternative; it
adds memory, this does not. Checked: Tempo's process env has
`GOMEMLIMIT=268435456`.

Measured during the next full tier (13:39-13:45 UTC, 266 passed): Tempo
peak 156 MiB, no restarts. The deploy that added the variable changed every
pod spec with a limit, Postgres included, so ita-web, contact-web and
Open Inwoner's worker and celery-monitor restarted once on the lost database
connection during that rollout (exit 139/1, not OOMKilled); not seen again.
Baseline refreshed after the tier: containers 13267 -> 12990 MiB (Postgres
-185, Tempo -73, Open Formulieren worker +82); the node figure (docker
stats, includes active page cache) 14817 -> 15903 MiB.

Next proposal, measured read-only during the tier: both Elasticsearch
nodes use under 100 MiB of old generation (KISS 80, Open Inwoner 94) with
36/34 documents; a 256m heap instead of 512m would save an estimated
0.5 GiB.

## Elasticsearch heap 256m (user: "go ahead with the Elasticsearch heap round")

Both Elasticsearch nodes (KISS 8.19, Open Inwoner 9.2) hold a few dozen
documents; under podiumd-tests' full tier their old generation peaked at 80
and 94 MiB of the 512m heap, and the young peak of about 300 MiB was G1
sizing the young generation in proportion to the heap. ExternalsPodiumD sets
1g; the heap is now 256m for both. After the next full tier (13:54-14:00
UTC, 269 passed): KISS 1143 -> 862 MiB, Open Inwoner 955 -> 669 MiB working
set, old generation peak 91/97 MiB, no full GCs, no circuit breaker trips,
no restarts. The limit stays 1536Mi: on a single node it caps, it saves
nothing, and KISS's Elasticsearch keeps 860 MiB anonymous memory (about 600
MiB outside the heap: direct memory, threads, metaspace), so 1Gi would leave
164 MiB of headroom. Baseline refreshed after the tier: containers 12990 ->
12884 MiB.

## MALLOC_ARENA_MAX=2 (user: "do MALLOC_ARENA_MAX after the Elasticsearch round")

glibc gives a threaded process up to 8 malloc arenas per CPU; podiumd runs
uWSGI with 2-4 threads, Celery workers and JVMs are threaded too, and the
fragmented arenas stay resident. `MALLOC_ARENA_MAX=2` is now one more entry
in `manifests.CAPACITY_ENV`, so every container gets it (musl images and
Go ignore it); no reference project and no podiumd chart sets it, and it
changes no behaviour. After the deploy and podiumd-tests' next full tier
(14:06-14:13 UTC, 274 passed), settled: containers 12884 -> 12466 MiB, node
15790 -> 15391 MiB; Open Formulieren worker -98, Open Zaak worker -83, the
23 Maykin containers 6306 -> 6012 MiB together. Caveat: the deploy restarted
every pod, while the baseline's pods had run longer; part of the drop may be
fragmentation that has not built up yet. The memory test against the
refreshed baseline will show any regrowth.

## Control plane GOGC=50 (user: "yes, do #1 and measure")

kube-apiserver was the third-largest container (848-913 MiB) with about
322 MiB live heap (heap profile: CRD schemas/OpenAPI/CEL 60-80 MiB, watch
decoding 50 MiB, nothing dominant); the rest was Go's GOGC=100 slack.
kube-apiserver and etcd are static pods without a memory limit, so the
GOMEMLIMIT fixup does not reach them, and `--extra-config` passes only flags.
`provision.tune_control_plane` adds `GOGC=50` to both files in
`/etc/kubernetes/manifests` on the node: it stages the file in
`/etc/kubernetes` (outside the directory the kubelet watches, same
filesystem; `/tmp` on the node is tmpfs) and renames it in, then waits until
both mirror pods are Ready with the variable. minikube start rewrites these
files, so `start_node` runs it, which covers provision-cluster and
start-cluster; a tuned file is left alone. `minikube ssh` forwards no stdin
(a piped command hung), hence `minikube cp`. `kube.node` is the one helper
for commands on the node now (status' crictl, teardown's hostPath cleanup).

The roughly 30 s API outage made cert-manager, cainjector, NGF,
storage-provisioner and the ECK operator exit once (lost leader election, by
design); all came back Ready. After podiumd-tests' next full tier
(14:42-14:49 UTC, 276 passed): kube-apiserver 913 -> 400 MiB (heap in use
293 MiB, RSS 448 MiB, `go_gc_gogc_percent` 50), etcd 159 -> 90 MiB,
containers 12692 -> 12156 MiB. Caveat: kube-apiserver had run for about two
hours before and grew over that time (848 -> 913 MiB); the memory test
against the refreshed baseline shows any regrowth.

## Elasticsearch: processors 1, capacity variables in ECK pods (user: "go ahead with 1")

KISS's Elasticsearch grew to 994 MiB with 36 documents: the server JVM had
909 MiB anonymous memory (heap 256 committed, non-heap 203, direct 25) and
186 threads, plus the 8.x launcher JVM (123 MiB RSS, already -Xmx64m serial).
`limit_runtimes` only walked workloads and Jobs, so MALLOC_ARENA_MAX and the
other capacity variables never reached the pods ECK builds from an
Elasticsearch or Kibana podTemplate; it now walks those templates too.
Both nodeSets set `node.processors: 1` (the JVM saw 6 CPUs; thread pools
are sized from it). After podiumd-tests' next full tier (15:00-15:08 UTC,
284 passed): KISS 994 -> 697 MiB, 186 -> 60 threads; Open Inwoner 679 -> 656
MiB; no restarts. Same tier: kube-apiserver 421 -> 577 MiB, regrowth after
its GOGC restart as expected; still well under the 913 MiB before GOGC.

## Open Formulieren BASE_URL (podiumd-tests' finding; user: "go do it")

minikube set no `openformulieren.settings.baseUrl`, so BASE_URL was the
chart default https://open-forms.test.maykin.opengem.nl. Open Formulieren
removes mail links whose host is neither BASE_URL's nor in the netloc
allowlist, so the pause mail's resume link arrived empty. ExternalsPodiumD
(every environment, e.g. dim1 https://ontw-formulier.dev.dimpact.nl) and
podiumd-infra (e.g. test00 https://formulier.test00.pd.test-rig.nl) set it
to the public form host; minikube now sets https://openformulieren-nginx.local.
Verified: ConfigMap, process env and `settings.BASE_URL` in the pod.

## Node pinned to CPUs 0-5 (user: "go ahead with the cpuset proposal")

`docker update --cpus=6` is a CPU quota: every host CPU stays visible, so
`nproc`, nginx's `worker_processes auto` and GOMAXPROCS saw all 24 of the
laptop's CPUs (the edge's nginx ran 24 workers; NGF's NginxProxy has no
worker setting). `start_node` now adds `--cpuset-cpus=0-<cpus-1>` to the
same docker update when the host has more CPUs. On the Ryzen AI 9 HX 370
CPUs 0-3 are the 5.2 GHz Zen 5 cores, 4-11 the 3.3 GHz Zen 5c cores (12-23
their SMT siblings), so 0-5 is four fast and two slow cores.

Applied by a node restart: the tunnel process stopped by `kill` (`setup-tunnel
stop` needs sudo for the route, which `start-cluster` replaces anyway),
`minikube stop` under the lock, then the user's `start-cluster`. Verified:
cpuset 0-5, nproc 6, nginx 6 workers, and the control plane's GOGC=50
applied again after a real `minikube start`. podiumd-tests' first run at
15:59:19 UTC stopped in its doctor on a 502 from ZAC, about a minute after
start-cluster had reported every workload ready (ZAC up at 15:59:58);
not investigated yet.

After the next full tier (16:00-16:06 UTC, 286 passed, 6:36 against 7:31
before): containers 12149 -> 11564 MiB, node 15227 -> 12595 MiB. Most of
that is the node restart itself (fresh page cache, kube-apiserver -125,
etcd -43 after their restart); attributable to the cpuset: the edge nginx
96 -> 54 MiB and a few MiB per Go component. Baseline refreshed.

## start-cluster waited on stale pod states (user: "go ahead")

After the cpuset restart podiumd-tests' doctor got a 502 from ZAC at 15:59:19
UTC, after start-cluster had reported every workload ready. ZAC's first
container failed its startup probe (503, Open Zaak not up yet) and was
restarted by the kubelet at 15:58:36; it was Ready at 15:59:45. Right after
`minikube start` the pods still report Ready from before the stop, so
`deploy.rolled_out` saw ready workloads before the kubelet had restarted
them. `restart.start` now first waits until every pod (not Jobs') has a
Ready condition that changed after the node container's start
(`docker inspect` State.StartedAt), then checks the workloads as before.
Checked live on the restarted cluster: no stale pods. The early "ready"
itself only shows on the next node restart.

## Open Archiefbeheer UI on one host (podiumd-tests' finding; user: "yes")

The SPA at openarchiefbeheer-ui.local failed with "Failed to fetch": its
calls to https://openarchiefbeheer-web.local/api/v1/ were refused by the
nginx sidecar's CSP (`default-src 'self'`, no connect-src). ExternalsPodiumD
(dim1: frontendUrl, frontend.apiUrl and oidcUrl all
https://ontw-abc.dev.dimpact.nl) and podiumd-infra (test00: all
https://abc.test00.pd.test-rig.nl) serve UI and API on one host;
`frontend.apiUrl` is now https://openarchiefbeheer-ui.local, the UI's own
host (the same nginx serves /api/ on both hosts, which stay reachable).
Verified: OAB_API_URL in the ConfigMap, the served bundle only names
openarchiefbeheer-ui.local, /api/v1/whoami/ on that host answers 403
(unauthenticated) instead of a CSP refusal. Checked on the way:
`resultBackendl` in the app blocks is not a typo of ours to remove; the
openforms, openarchiefbeheer and openklant charts' configmap.yaml read
that key.

## Open Archiefbeheer external registers (podiumd-tests' remark; user: "yes")

OAB's create page warned "We hebben problemen gevonden in je instellingen".
Its health checks (`openarchiefbeheer.config.health_checks`) failed on
archiveconfig (no bronorganisatie, zaaktype, resultaattype,
informatieobjecttype for the destruction report's zaak) and on the Open
Klant and Objecten plugins (no service). ExternalsPodiumD (dim1, info, icat,
mayk) configures the plugins through setup-configuration: services
objecten-api and openklant-klantinteracties with api_key auth, an
`openarchiefbeheer` token in Objecten (no object type permissions) and in
Open Klant, and `external_registers` openklant/objecten; podiumd-infra
configures none of it. minikube now does the same. Neither estate sets the
archive configuration in its values, so that check still fails, as there.
Verified after the deploy: services_presence, services_configuration
(connection checks with the new tokens), openklant and objecten pass.

## uWSGI 1 process (user: "yes", footprint ideas #1)

Every Maykin web app ran 2 uWSGI workers; the second cost 72-231 MiB PSS.
Now 1 process everywhere, with threads so requests stay concurrent: Open
Zaak and Open Klant keep podiumd's 4 threads, Objecttypen, Referentielijsten
and Open Beheer podiumd's 2, and Open Formulieren, Open Inwoner, Objecten,
Open Notificaties and Open Archiefbeheer (1 thread before) get 2, so their
concurrency stays 2. Never 1 x 1: an app that calls itself during a request
would block. After podiumd-tests' full tier (17:47-17:55 UTC, 288 passed, no
timeouts, 7:20 against 6:56/7:31 earlier) and a perf tier (averages equal
within noise, p95 swinging per run both before and after; single slow
requests up to 800 ms p99 once): web pods 3243 -> 2225 MiB, containers
11452 -> 10841 MiB, node 12605 -> 12124 MiB (kube-apiserver +181 regrowth in
the same period). Baseline written from the measurement at 17:59 UTC, just
before podiumd-tests' perf seeding took the lock.

Considered and not done: Celery `--pool=threads` (#2). Only Open
Notificaties' start script supports it; the others would need their
`/celery_worker.sh` replaced, and a thread pool ignores the apps' Celery
time limits and `--max-tasks-per-child`. Behaviour, not capacity.

## ZAC and Keycloak C1 only (user: "do the JVM round after the uWSGI measurement")

`-XX:TieredStopAtLevel=1` for ZAC (`zac.javaOptions`) and Keycloak
(`JAVA_OPTS_APPEND`): only the C1 compiler, so less code cache and no C2
compiler arenas. ZAC's code cache was only 31 MiB (Metaspace 224 MiB is
most of its non-heap), so the expected gain was small. After podiumd-tests'
full tier (18:14-18:21 UTC, 287 passed, 1 Playwright wait flake on the new
volume data, fixed on their side) and a perf tier: ZAC 821 -> 737 MiB (code
cache 11 MiB, non-heap committed 296 -> 264), Keycloak 551 -> 409 MiB (20
more users since the measurement before). Cost: tier 7:20 -> 7:31 (within
today's 6:56-7:31), summed ZAC tests 2.9 -> 3.7 s, Keycloak 2.2 -> 2.6 s,
logins 26.4 -> 27.4 s, Keycloak discovery p95 4-5 -> 7 ms. Kept: a few
hundred ms per tier for about 0.2 GiB. Baseline refreshed; it now includes
podiumd-tests' perf volume data (2,000 zaken, 500 partijen, 300 objects),
which stays.

## Admin login through Keycloak for every Django app (podiumd-tests' question; user: "yes, go ahead")

`/oidc/authenticate/?next=/admin/` redirected to Keycloak only for Open
Zaak and Open Inwoner (and Referentielijsten, Open Beheer); Open Klant,
Objecten, Objecttypen, Open Notificaties, Open Formulieren and Open
Archiefbeheer answered 500 (`ImproperlyConfigured: Setting
OIDC_OP_AUTHORIZATION_ENDPOINT not found` from mozilla_django_oidc: without
a configuration the view crashes instead of declining, a small product
flaw). ExternalsPodiumD (dim1) enables `oidc_db_config_enable` for all ten
Django apps; podiumd-infra (test00) too, except Objecttypen ("objecttypes-api
3.4.x oidc_provider_identifier default "" fails own regex validation").
minikube had them unset or explicitly off, with no recorded reason (a
docker-compose leftover). The six apps now get the same setup-configuration
block as Open Zaak: provider on https://keycloak.local, their own realm
client and secret, username from `sub`, staff without group sync. Objecttypen
3.4.2 accepted it with an explicit `oidc_provider_identifier`. Verified: all
eight apps redirect to Keycloak; the login round trip is podiumd-tests'
test_sso (TA 92).

## Live suite scoped to this project's code (user: tests "should only cover everything for the code in this project")

podiumd-tests finished migrating the old suites and proposed (handoff
"Phase 8") dropping our application checks it covers. A per-test review
sorted each test into "guards our code" or "application behaviour". Five
application checks podiumd-tests did not have were handed over first and
ported there (c7b15a2): PABC's PKCE round trip, ita/kiss clients without
PKCE, Mailpit's web UI, Open Formulieren's Objects API registration (OMC
/Events/Version waits with their OMC tests).

Deleted: test_pods, test_browser, test_login_flow, test_mailpit, test_omc,
test_django_admin_login (the superuser Jobs are checked by deploy's Job
wait), test_api_proxy, test_productaanvraag_flow, plus pytest-playwright
and the browser fixtures. Trimmed to our code: test_reachability (every
Ingress host has an accepted HTTPRoute with resolved backends, lib.gateway),
test_pkce -> test_keycloak_realm (the live realm has no pending
client_changes and no missing clients; PKCE per client), test_monitoring_logging
(only the scrape jobs values.yaml adds), test_zgw_service_reachability (one
test; the seeded check folded in), test_kiss_ita (Elasticsearch green, the
edge's chunked forwarding), test_database (gains Open Notificaties'
kanaal/abonnement from the productaanvraag file). test_frankgateway keeps
the outway routes: the routes are values.yaml's. Result: 31 passed, 1
skipped in 20 s (was about 110 tests); podiumd-tests' smoke tier 50 passed.

## ZAC's abonnement and zaaktype-test-1's informatieobjecttypen (podiumd-tests' findings; user: "yes, do both")

ZAC's search and work lists were empty: its abonnement in Open
Notificaties listened to kanaal objecten only, so no zaken notification
reached ZAC's Solr indexing. ExternalsPodiumD (dim1) subscribes ZAC to
objecten, zaken, documenten, besluiten and zaaktypen; minikube now does the
same (verified in opennotificaties' datamodel_filtergroup). The old
"deliberately narrow scope" comment went with it. Zaken made before the
change stay out of the index until a reindex in ZAC's admin; podiumd-tests
does not need one (its tests make their own zaken).

zaaktype-test-1 had no informatieobjecttypen in Open Zaak, so ZAC could not
file the ontvangstbevestiging ("e-mail", NoSuchElementException in
MailService.getEmailInformatieObjectType, then "Failed to create a zaak ...
for productaanvraag") nor any document. ZAC's own fixture 05 creates the
"e-mail" and "bijlage" types and their zaaktype links, but each link's
volgnummer is `(SELECT id ... ORDER BY volgnummer DESC LIMIT 1) + 1`, which
is NULL on an empty table: in docker-compose fixtures 02-04 filled it first,
and we leave those out. templates/postgres/configmap-fixtures.yaml now
replaces it with `COALESCE(MAX(volgnummer), 0) + 1`; the running database
got the two links once by hand (the same INSERTs, under the lock).

ZAC's inrichtingscheck also wants a besluittype, which ZAC's fixture does
not give zaaktype-test-1. Open Zaak 1.29.3's BesluitType serializer only
requires published informatieobjecttypen, not concept zaaktypen, so a
besluittype for the published zaaktype can be created and published through
the Catalogi API: podiumd-tests' test setup, not ours.

## Open Zaak's beat back to 1 replica (user: "yes")

`podiumd.openzaak.beat.replicaCount` was 0 ("compose never runs a separate
openzaak beat"), a docker-compose parity choice from before the reference
environment rule. ExternalsPodiumD (dim1, chart default) and podiumd-infra
(test00) run it with 1, so Open Zaak's periodic tasks (1.29.3:
`daily-remove-imports`) never ran here: a behaviour difference, not
capacity. Now 1; the beat started ("DatabaseScheduler: Schedule changed")
and uses 187 MiB right after start.

## Open Inwoner admin login: the options form (podiumd-tests' finding; user: "yes")

Open Inwoner's `/oidc/callback/` answered 500, `KeyError: 'groups_settings'`
in mozilla_django_oidc_db's `update_user`. Our config used ExternalsPodiumD's
deprecated flat fields (`make_users_staff`, `groups_claim`, ...);
mozilla-django-oidc-db 2.0.1 (in Open Inwoner 2.4.3) converts them into
`options.group_settings` (setup_configuration/steps.py:149) but reads
`options.groups_settings` (plugins.py:315). The same settings now go in as
`options.user_settings`/`options.groups_settings`, which the step stores as
given; the stored client now has `groups_settings`. Deviation in form only,
from ExternalsPodiumD; untracked writeup
`openinwoner-oidc-group-settings-issue.md`. An earlier report that the SSO
test passed for Open Inwoner was wrong: the test passed on the error page,
podiumd-tests has tightened it.

Also deleted: three objects and three zaken (kenmerk pytest-17914...) left
by the former test_productaanvraag_flow.py. The Open Zaak zaak DELETEs
answered 204 this time, not the 500 of openzaak-delete-zaak-500-issue.md.

## Admin OIDC claims as ExternalsPodiumD (podiumd-tests' finding; user: "yes")

Open Zaak's admin OIDC took the username from `sub` and had group sync off;
the blocks added for the other Django apps copied it. When podiumd-tests
recreated its Keycloak test admin (a new sub), six apps refused the login
because the old account with the same e-mail still existed. ExternalsPodiumD
(dim1) takes `preferred_username`, maps first and last name and the `groups`
claim, makes `administrators` superusers, staff for everyone, group sync on.
Open Zaak, Open Klant, Objecten, Objecttypen, Open Notificaties, Open
Formulieren and Open Archiefbeheer now have those settings (checked in each
app's stored OIDCClient). The only sub-named accounts were podiumd-tests'
test admin's; podiumd-tests removes them if the duplicate e-mail blocks the
new login.

## OMC 2.3.1 experiment (user: "yes, let's try this experiment")

podiumd-tests asked for an OMC that accepts Open Notificaties' notifications
(7 tests blocked). OMC's 2.x line (to v.2.3.1, 2026-10-08) is in no PodiumD
release (4.9.4 pins 1.17.19) nor in either estate. Tried on minikube with
`--set omc.enabled=true --set podiumd.omc.enabled=true --set
podiumd.omc.image.tag=2.3.1` (image loaded with provision.load_images),
podiumd's chart notifynl-omc-nodep 0.14.1. 2.x requires variables that chart
does not set (ZGW_AUTH_KEY_OPENVTB first; chart 0.17.4 has them): every
notification answered 500 until a ConfigMap with placeholders was added to
the Deployment by hand. Then a zaken notification without `source` was
processed, but with `"source": "openzaak"` (as Open Zaak 1.29.3 sends every
notification) it got 206 with inner 422 "Required properties are missing".
Negative: OMC stays off, podiumd-tests' OMC tests stay blocked upstream.
Cleaned up by a normal `deploy --full` (pruned OMC) and deleting the
ConfigMap; the 2.3.1 image stays on the node. Details in the untracked
`omc-source-property-issue.md`.

## Alignment round 1: Keycloak realm as podiumd's realm template (final comparison; user: "yes, go ahead in that order")

A final comparison with ExternalsPodiumD and podiumd-infra (three read-only
sub-agents, scaling out of scope) found the vendored realm behind
podiumd's realm template: no `username`/`client roles`→`groups` mappers and
no `administrators` role on the clients of Open Zaak, Open Klant, Objecten,
Objecttypen, Open Notificaties, Open Formulieren and Open Archiefbeheer (so
the superuser-by-group settings of 772c858 had nothing to act on), and the
realm at access token 300 s, brute-force protection off (failure factor 30),
refresh token revocation off, events off, no SMTP. podiumd's
keycloak-podiumd-realm-config.yaml sets 60 s (`accessTokenLifespan`
default, ExternalsPodiumD does not override it), brute force on with factor
5, revocation on, events and admin events on (30 days); ExternalsPodiumD's
SMTP is a real relay, here mailpit. Keycloak imports the realm file once,
so `keycloak.sync_realm` now also brings `REALM_SETTINGS` of a live realm in
line (`realm_changes`); mappers and roles already synced. Verified live
after the deploy. podiumd-tests checked beforehand: no test logs in with a
wrong password or reuses refresh tokens.

## Alignment round 2: app configuration as ExternalsPodiumD (final comparison)

As ExternalsPodiumD (dim1), verified in each app's database after the deploy:
- Open Formulieren: the ZGW registration backend `openzaak` (zgw_api group,
  A's json content template), `bijlage` as the Objects API group's document
  types, service `vng-selectielijst`, CORS only its own host, `numProxies`
  2 (edge and nginx), `csp.reportSave`. A's `pdok` service is left out:
  Open Formulieren's migrations already create a service with that api_root
  without an identifier, and a second one failed the config Job on
  `zgw_consumers_service_api_root_key`. The groups keep the RSIN 002564440
  of the catalogus in ZAC's fixtures (A: 856683164).
- Open Zaak: service `autorisaties-api` (client zaak), Applicaties and
  credentials `integratieteam` and `objecten` (A's uuids), its nginx
  Service in `allowedHosts`, `numProxies` 2.
- Open Notificaties: its own `notifications_config` through service
  `notificaties-api` as client `notificaties`, retries 5/3/48. Its
  `numProxies` stays 1: A puts an nginx in front, minikube only the edge,
  and 2 would trust a client-set X-Forwarded-For.
- Objecten: service `autorisaties-api` (client objecten), retries 5/3/48,
  token `integratieteam` (superuser). ITA's token keeps Medewerker: only
  dim1 leaves it out; A's test environment (dimp/test), icat, info and
  podiumd-infra have it, and ITA reads a user's groepen from it
  (podiumd-tests' ITA-035 depends on it, caught before its tier).
- Tokens: Open Klant `openinwoner`, Objecttypen `zaak`.
- `email.defaultFrom: noreply@dimpact.nl` on the mailpit apps;
  Referentielijsten `localhost` in `allowedHosts`.
- ZAC: BRP protocollering and its INFO log level removed (A: chart
  defaults, off).

## Alignment round 3: KISS, PABC, ZAC; what stays different and why

As ExternalsPodiumD: KISS calls Objecten (afdelingen, groepen, logboek,
kennisbank, vac, adapter.objecten) on its internal Service
`http://objecten.podiumd-minikube.svc.cluster.local`, which Objecten's
`allowedHosts` now lists; KISS `organisatieIds` 856683164 (both reference
projects). PABC `nameClaimType: preferred_username`; `requireHttps` and
`pkceEnabled` back to the chart defaults: their reasons assumed an
HTTP-only Keycloak, and the pabc chart does not read `pkceEnabled`. ZAC no
longer sets `auth.sslRequired: none`, so `AUTH_SSL_REQUIRED` is the chart
default `all`, as ExternalsPodiumD. Checked after the deploy: ZAC and PABC
still send to Keycloak, Objecten answers on the internal host.

What the final comparison found and is left as it is, with the reason:
- Client ids, service identifiers and names that come from ZAC's
  docker-compose fixtures (`zac_client`, `open-formulieren`, `objectsapi`,
  `objects-api`, `local-objects-api`, Open Archiefbeheer's `zaken-test`
  services with `zac_client`, the OIDC provider id `keycloak-provider`, the
  ZAC abonnement's uuid, the selectielijst id): renaming them changes
  fixture rows and zgw_consumers slugs, a service with the same api_root
  under a new identifier fails `zgw_consumers_service_api_root_key`; no
  behaviour depends on the name.
- ZAC's RSINs (123443210/316245124), gemeente code/naam/mail and the
  catalogus RSIN 002564440: ZAC's fixtures and every zaak made so far carry
  them; ExternalsPodiumD's 856683164 would need the fixtures rewritten. KISS
  alone moved to 856683164.
- Open Notificaties `numProxies` 1 (round 2), Open Formulieren without a
  second `pdok` service (round 2).
- ZAC's signaleringen schedules: ExternalsPodiumD's 09:00/09:30 on weekdays
  exist to give ZAC time after AKS' daily cluster restart (its own
  comment); the chart defaults stay.
- Frank!Gateway `accessLog.jsonFormat`: only on ExternalsPodiumD's
  frankgateway branch, not its main configuration.
- OMC's Sentry DSN (an external SaaS account), Keycloak's separate admin
  host with an IP allowlist on `/admin` (AKS-only addresses), e-Suite
  services, real DigiD metadata, the website crawler, Kibana, real SMTP:
  not available on a laptop.

## Keycloak realm policies as podiumd's templates (podiumd-tests' realm policy test; user: "yes, go ahead")

podiumd-tests' realm policy test compares the minikube realms with podiumd's
keycloak-podiumd-realm-config.yaml and keycloak-master-realm-config.yaml.
Realm zaakafhandelcomponent now has `sslRequired: external` (the template
leaves Keycloak's default; requests reach Keycloak from private addresses
through the edge) and the password policy `length(12) and
notUsername(undefined) and notEmail(undefined) and passwordHistory(5)`.
Realm master gets the template's brute-force protection (factor 5),
refresh token revocation, events and admin events (30 days) and
`length(14)` with the same rules: `keycloak.MASTER_REALM_SETTINGS`, synced
by `sync_realm` like the vendored realm's settings (there is no vendored
master file). A policy applies only when a password is set; existing
passwords (admin, the compose test users) stay. podiumd-tests' realm tests
pass (5/5).

That deploy's ZAC productaanvraag seed Job failed: since round 3 ZAC has
`AUTH_SSL_REQUIRED` "all" and answers plain `http://zac/rest` with 403
(`https://zac.local/rest`: 200). The round 3 tier had not caught it because
that Job ran against the old ZAC pod. The Job now calls
`https://zac.local/rest`; nothing else here calls ZAC over http
(podiumd-tests checked its side too).

## Open Inwoner back to 2 uWSGI processes (podiumd-tests' perf finding; user: "go with 2 processes for Open Inwoner")

With 1 uWSGI process, Open Inwoner's start script (`UWSGI_MAX_REQUESTS=100`,
`--lazy-apps`) restarted the only worker every 100 requests, and the app
init takes about 6 s: podiumd-tests measured 6 stalls of 5.9-6.6 s in 60 s
of single-client searches, and the init took CPU from Open Zaak. The other
apps load the app in the master and fork, so their restart is short.
Production's 4 processes hide it; a stalling app is a behaviour difference,
so Open Inwoner has 2 processes again (threads 2). Right after the deploy
the container used 446 MiB (258 before); the memory baseline is refreshed
after the next full tier.

## KISS's Elasticsearch CPU request (podiumd-tests' smoke warning; user: "yes")

podiumd-tests' `test_containers_request_cpu_and_memory` warns about three
containers without requests: Open Beheer and Referentielijsten (the podiumd
chart's `resources: {}`) and KISS's Elasticsearch, whose podTemplate here set
only memory. ExternalsPodiumD sets cpu 200m request and 1000m limit, as
Open Inwoner's Elasticsearch here already had; KISS's now has them too.

## ZAC's nginx on, as ExternalsPodiumD (podiumd-tests' header finding; user: "yes, switch ZAC's nginx on")

ZAC's responses had no HSTS and no nosniff header: WildFly sets neither,
ZAC's chart adds both in its optional nginx, and minikube had
`podiumd.zac.nginx.enabled: false` for parity with the single-container
docker-compose stack (a reason from before the reference-environment rule).
podiumd enables it and ExternalsPodiumD runs it (`useXForwardedHost`,
`allowedHosts`), routing its Gateway route to Service `zac-nginx`; ZAC's
chart itself still points its Ingress at `zac`. The nginx is on now
(`allowedHosts: zac.local,zac.podiumd-minikube`), and the render fixup
`manifests.route_through_nginx` points the Ingress of an app in
`NGINX_FRONTS` (zac → zac-nginx) at its nginx Service when the render has
it, so the edge's route follows ExternalsPodiumD's. Verified: the zac.local
route has backend zac-nginx (Accepted, ResolvedRefs), responses carry
`strict-transport-security` and `x-content-type-options: nosniff`, and the
login redirect keeps `redirect_uri=https://zac.local/`.

## Network policies: none, no Calico (podiumd-tests' question; user: "no Calico, report-only tests are fine")

Neither ExternalsPodiumD nor podiumd-infra deploys a NetworkPolicy: the
`networkPolicy` blocks in their values are Bitnami Keycloak's, all
`enabled: false`, and the podiumd chart's only policy template
(`frankgateway.networkPolicies`) is off everywhere. podiumd-infra's
Cyso/Gardener shoots use Calico; the AKS network plugin is in neither repo.
minikube's kindnet does not enforce NetworkPolicy; `--cni=calico` would
need a new cluster and memory for a model no reference environment has, so
minikube keeps kindnet and podiumd-tests' network isolation tests report
what is reachable instead of failing.

## SmartDocuments off, its WireMock removed (podiumd-tests' question; user: "do #1")

ZAC's SmartDocuments is off in every environment of ExternalsPodiumD (all 8)
and podiumd-infra, and off here. The `wiremock` profile only loaded ZAC's
docker-compose SmartDocuments mappings into WireMock, which nothing called:
removed with the vendored `smartdocuments-wiremock` directory, the profile
flag, its `--set` in `--full` and `deploy-extended`. WireMock keeps serving
BAG behind the api-proxy (checked: 200). podiumd-tests records its
SmartDocuments draaiboek cases as out of scope.

## scripts/ renamed to bin/ (user: "rename the subdir /scripts to /bin")

The cluster lifecycle and deploy tooling lives in `bin/`, as helm-charts'
`charts/podiumd/bin/`. Earlier entries in this log keep the old
`scripts/...` paths; read them as `bin/...`. ZAC's own
`scripts/docker-compose/imports` and the podiumd chart's `scripts/` are other
repositories' paths and keep their name. podiumd-tests only names the
directory in its docs (`docs/research/podiumd-minikube.md`).

## The podiumd-minikube command, as podiumd-tests (user: "model this project after -tests", with "small stubs for the old commands so that both work")

The Python code is the package `src/podiumd_minikube/` with one command,
`podiumd-minikube <command>` (`cli.py`), installed into `.venv` by
`pip install -e '.[dev]'`; `pyproject.toml` replaces `requirements.txt` and
now lists `certifi`, which `pki` imports directly (it only came in through
`requests`). The unit tests moved to `unit_tests/`. `bin/<command>` stays
as a symlink to `bin/.stub`, which runs `.venv/bin/podiumd-minikube
<command>` (or the one on PATH), so the old command names work without an
activated venv; `test_cli.py` keeps the symlinks and `cli.COMMANDS` equal.
`run_python_checks` upgrades `.venv` at most once a day and whenever
`pyproject.toml` changes, and `.github/workflows/checks.yml` runs it on
every push to main and every pull request, as podiumd-tests does.

## monitoring-logging footprint: plan (user: "keep tempo, budget 1 GiB, start after the tier")

monitoring-logging was never tuned or measured; its components run on the
chart's defaults apart from Loki SingleBinary, no caches and Prometheus 1d
retention. ExternalsPodiumD (`dimp/test/monitoring.yml`) runs less: no
node-exporter, kube-state-metrics, kubeApiServer/kubeDns scrapes,
pushgateway, Loki canary or Loki test, and no Tempo. Plan, in this order:
measure `--full` with monitoringLogging against `--full` with the plain
metrics profile (after a podiumd-tests full tier and 5 idle minutes); align
with ExternalsPodiumD; then capacity only: GOMEMLIMIT for every Go
container (the operator-built Prometheus StatefulSet is out of
`limit_runtimes`' reach, like ECK's pods), explicit requests and limits
from the measurements, Prometheus `retentionSize`, Loki's ingester and
gateway workers, Grafana without plugin downloads, Tempo's
`block_retention`. Decisions: Tempo stays on (ZAC's traces), a recorded
deviation; the monitoringLogging run may use at most 1 GiB more than the
metrics profile, guarded by test_memory.py. Starts after podiumd-tests'
tier on 4.9.4.

Tempo, checked 2026-10-12: ExternalsPodiumD has none (chart default; its
otel-collector exports metrics to Prometheus only) and podiumd-infra's
monitoring template turns Tempo and the otel-collector off (Loki-only
Grafana). Tempo comes from ZAC's docker-compose stack, which this project
reproduces: extra opt-in functionality (metrics and monitoringLogging
profiles), not a different setting for something the estates run. No
podiumd-tests test can depend on it.

## No Tempo, no ZAC OpenTelemetry export (user: "if no real env uses tempo then it should be disabled, we want to stay as similar as possible to A and B")

Neither reference environment runs Tempo, and in ExternalsPodiumD ZAC's OTel
SDK is off (the zac chart's `opentelemetry-collector.enabled` default). So
Tempo is gone from both metrics implementations (`templates/metrics/tempo.yaml`,
the monitoring-logging `tempo` subchart, the Grafana Tempo datasources, the
`tempo` scrape jobs, the collector's `otlp/tempo` traces pipeline), ZAC no
longer exports (`opentelemetry_zaakafhandelcomponent`, the deploy's endpoint
`--set` and the `zac-unused-otel-collector` render filter removed), and the
metrics profile's raw otel-collector, which only forwarded ZAC's traces, is
removed. Prometheus keeps scraping ZAC's WildFly metrics (`zac-admin`).
monitoring-logging's own collector keeps the chart's pipelines, as
ExternalsPodiumD.

Found while rendering: one chart level deeper than podiumd (podiumd-minikube
-> podiumd -> zac), Helm 4.3.0 renders zac's bundled opentelemetry-collector
subchart even though zac's own default is `enabled: false`; rendering the
podiumd chart directly with the same values does not. So values.yaml sets
`podiumd.zac.opentelemetry-collector.enabled: false` explicitly, which gives
what ExternalsPodiumD gets by default.

Next, agreed with the user: after the monitoring-logging tuning,
monitoring-logging becomes the only metrics implementation and
`templates/metrics/` goes, as both reference environments.

Found in the monitoring-logging measuring round (2026-10-12): `deploy --full`
with monitoringLogging failed "Job(s) still running after 900s" although
every Job had completed. The rollouts took over 600 s, the config Jobs'
`ttlSecondsAfterFinished: 600` (60 for kube-prometheus' admission Jobs)
had deleted them, and a missing Job counted as running. `_wait_ready` now
polls Jobs and workloads together and keeps each Job's outcome once seen.

monitoring-logging footprint, measured 2026-10-12 (podiumd 4.9.4, `--full`,
after podiumd-tests' full tier and 5 idle minutes): round 1, the plain
metrics profile: node 12687 MiB, Grafana 173 + Prometheus 56 = 229 MiB.
Round 2, monitoringLogging 1.0.15 on: node 14889 MiB (+2202). Its own
containers 1598 MiB: Prometheus 384, Loki 310 + loki-sc-rules 94,
otel-collector 173 (receives nothing since ZAC's export is off), Grafana 151 +
two sidecars 142, Alloy 84 + 33, kube-state-metrics 84, operator 64,
node-exporter 29, pushgateway 21, Loki gateway 16, Prometheus
config-reloader 13. kube-apiserver +457 MiB (watches of the operator,
kube-state-metrics, Alloy and the sidecars). Tier 11:00 instead of 9:22.
Budget: at most 1 GiB above round 1, so about 1.2 GiB to save.

monitoring-logging Phase 1, as ExternalsPodiumD: kube-state-metrics,
node-exporter, prometheus-pushgateway, the kube-apiserver and kube-dns
scrapes and the default PrometheusRules off; the operator's and
config-reloader's resources and Prometheus' logLevel and monitor selectors
copied; Loki SingleBinary gets podiumd-infra's requests and limits (its
SingleBinary Loki; ExternalsPodiumD runs Distributed). The ~100-line copy of
Alloy's River config differed from the chart's only in comments: replaced by
the chart's `logCollectionNamespaces` (in 1.0.14 and 1.0.15). Prometheus
keeps 1d retention (ExternalsPodiumD 7d), capacity only. The deploy pruned
41 objects (29 PrometheusRules, the three components with their Services,
ServiceMonitors and ServiceAccounts), with --force-prune.

Round 3 (Phase 1 deployed, same procedure): node 14838 MiB (round 2: 14889),
monitoring-logging's containers 1343 MiB (1598): Prometheus 345, Loki 217
(310 before its 1Gi limit gave it GOMEMLIMIT), Grafana 174, otel-collector
173, Alloy 84 + 33, loki-sc-rules 82, Grafana's two sidecars 71 each,
operator 64, Loki gateway 17, config-reloader 12. kube-apiserver stayed at
1146 MiB (round 1: 682): turning off kube-state-metrics did not lower it.
The 16 CRDs monitoring-logging adds (created at the round 2 deploy; 2.4 MB of
monitoring.coreos.com schemas) are the likely cause; ExternalsPodiumD applies
the same kube-prometheus-stack CRDs. Containers outside monitoring-logging
and the API server: 10801 MiB vs 10398 in round 1 (warm-up variation).
Tier 9:46.

Round 4 (Phase 2 deployed): monitoring-logging's containers 1065 MiB (round 3:
1343): Prometheus 345 -> 204 (its first GOMEMLIMIT), otel-collector 173 -> 43
(limit 256Mi), the rest unchanged; no restarts during the tier (451 passed,
10:28). kube-apiserver 1149. The node stayed at 14848 MiB because the other
containers keep growing round after round with the data each tier adds
(10398 -> 10947 MiB over four rounds), so per-component numbers are the
comparison, not the node. Measured cost of monitoring-logging against the
plain metrics profile: 1065 + 467 (API server) - 229 = about 1.3 GiB; the
user set that as the budget ("use the measured budget"). Guarded by the
refreshed memory baseline (each container at most 20% + 64 MiB above it)
and the --full node budget of 20 GiB. monitoringLogging is on by default
from here; templates/metrics/ goes next.

## monitoring-logging is the metrics profile (user: "yes go ahead", after the tuning)

As both reference environments: `templates/metrics/` (the docker-compose
Grafana and Prometheus) and its vendored config are gone, and so is the
`monitoringLogging.enabled` switch: Chart.yaml's monitoring-logging
dependency now has `condition: metrics.enabled`, the profile `--full` sets.
`deploy` applies monitoring-logging's CRDs when the render holds
monitoring.coreos.com objects, instead of reading the switch;
`set-podiumd-version` always takes both versions (no
`--disable-monitoring-logging`; Helm fetches the dependency even when the
profile is off); `values.set_flag` had no other caller and is removed.
`zac-admin` moved to `templates/zac/`. The raw Grafana's PVC `grafana` is
not pruned (no PVC is) and was deleted by hand on this cluster.

`setup-tunnel` (and `start-cluster`, which ends with it) skips `sudo ip route
replace` when `ip route show 10.96.0.0/12` already routes via the node: on
2026-10-12 a non-interactive start-cluster stopped there although the route
from before the restart was still in place. Verified live: setup-tunnel ran
without a password prompt.

## Open Formulieren's customer interactions, as ExternalsPodiumD's 4.9.4 rollout (user: "copy 1")

ExternalsPodiumD's 4.9.4 branches (dimp test, dim1 ontw; not yet on main)
give Open Formulieren Open Klant's Klantinteracties API: Open Klant token
`openformulieren`, service `openklant-api` (kc) and podiumd's
`customerInteractionsConfigJob` (podiumd 4.9.2+), which creates the customer
interactions API group `open-klant`. Copied with dimp test's naming;
podiumd-infra's kees00 4.9.4 values lack it (told its session). Verified:
the Job's log "Customer interactions API group 'open-klant' created
(service 'openklant-api')", and the group in Open Formulieren's database.
podiumd-tests configures no such group (no overlap).

PABC seeding compared (user: "compare 2"), not changed: ExternalsPodiumD
seeds PABC from podiumd's files/pabc-dataset.json on icat ontw (main) and
dim1 ontw (4.9.4 branch), "test environments only"; its test environment
dimp test and podiumd-infra do not. That dataset has one domain (e2e-test,
zaaktype-voor-e2e-testen) and the functional roles administrators,
behandelaars, beheerders, coordinators, raadplegers, recordmanagers, most
mapped across all domains; its second Job creates matching realm roles and
groups through the Keycloak operator's service account in realm podiumd.
Ours (ZAC's docker-compose mapping, pabc-migrations Job): three domains on
ZAC's fixture zaaktypes and ten functional roles such as
behandelaar_domein_test_1 and beheerder_elk_domein, which the vendored
realm's users carry and podiumd-tests' admin uses (realm role
beheerder_elk_domein, group beheerders-elk-domein). Switching would drop
those grants and needs a Keycloak side without the operator, so it stays.

## Aligned plan for podiumd-minikube, kees00 and podiumd-tests (user: "yes, send each session its part", 2026-10-12)

Goal: podiumd-tests runs on the same PABC data on minikube, kees00 and
ExternalsPodiumD's ontw environments. Order: (1) podiumd-tests' admin also
gets the chart dataset's realm role and group `beheerders` (mapped to every
application role in all domains); (2) kees00 seeds PABC from podiumd's
files/pabc-dataset.json and gets Open Formulieren <-> Open Klant (its
session, in progress) and adds the otel-collector; (3) minikube seeds PABC
from the same dataset through podiumd's seedJob (its Keycloak Job needs the
operator: the six realm roles and groups go into our realm instead) and
turns on create_required_catalogi_job with the e2e zaaktype, as
ExternalsPodiumD; (4) podiumd-tests moves productaanvraag_zaaktype to
zaaktype-voor-e2e-testen on both environments, sets its zaakafhandelparameters
in its bootstrap and drops beheerder_elk_domein; (5) minikube removes the
vendored PABC mapping and the pabc-migrations seeding (and probably the
zaaktype-test-1 zaakafhandelparameters seed) once nothing uses them. Open:
ExternalsPodiumD's dimp test curates PABC instead of seeding.

Step 3, PABC part (deployed 2026-10-12): PABC seeded by podiumd's
pabc-seed-job from files/pabc-dataset.json (mappings per functional role:
administrators 12, behandelaars 4, beheerders 9, coordinators 6, raadplegers
2, recordmanagers 8); the vendored realm and `keycloak.sync_realm` add the six
realm roles and groups (the chart's Keycloak Job needs the operator), and
the sync now also adds realm roles to existing groups: beheerders-elk-domein
carries `beheerders` too, so beheerder1newiam (ZAC's zaakafhandelparameters
seed) and podiumd-tests' admin keep ZAC rights. The vendored ZAC mapping,
its ConfigMap and the guarded pabc-migrations handling (pabc.py, the
apply-pabc-migrations command, its live test) are gone: pabc-migrations is
a normal rendered Job (schema only), rerun on every deploy as
ExternalsPodiumD's pipeline does. The e2e zaaktype is not on yet:
create_required_catalogi_job looks up catalogus ALG with ZAC's bron RSIN
123443210, but the fixture catalogus has 002564440 (recorded deviation), so
it would create a second ALG catalogus; waits for the user's decision.

Step 3, e2e zaaktype (user: "go with option 1 for the RSIN"): the fixture
catalogus (ALG) now carries ZAC's bron RSIN 123443210 instead of 002564440
(fixture transform in configmap-fixtures.yaml; live catalogus and
zaaktype-test-1's verantwoordelijke updated by hand; documents keep their
bronorganisatie), and Open Formulieren's groups and the two seed Jobs read
`podiumd.zac.organizations.bron.rsin`. podiumd's create_required_catalogi_job
(client integratieteam) then found that catalogus, as in ExternalsPodiumD,
but could not publish its bijlage and e-mail: ZAC's fixtures had published
types with those names in the same catalogus ("komt al voor binnen de
catalogus en opgegeven geldigheidsperiode"), so its zaaktype stayed concept
(the script ignores a failed publish). The fixture types became
"bijlage zaaktype-test-1" and "e-mail zaaktype-test-1" (transform plus live
rename); everything is published now. ZAC's zaakafhandelparameters seed
covers zaaktype-voor-e2e-testen (groep behandelaars, resultaat
"Geweigerd e2e", productaanvraagtype productaanvraag-zaaktype-voor-e2e-testen;
zaaktype-test-1 keeps productaanvraag-test-zaaktype-1): "valide".
Found along the way: `cluster-lock run` dropped every `--` from the command,
including those the command itself needs (kubectl exec); now only the
separator.

Step 5, zaaktype-test-1 (user: "yes, do both"): nothing uses it since
podiumd-tests moved to zaaktype-voor-e2e-testen, and ZAC's inrichtingscheck
failed on it (no besluittype, no informatieobjecttype "e-mail" after the
rename). Open Zaak's fixtures are now only 01 (Applicaties, catalogus):
05 (zaaktype-test-1) and 07 (sequence resets, already done by the seed
script) are removed, and with them the statement filter, the volgnummer
fix and the document type renames in configmap-fixtures.yaml. On this
cluster ZAC's zaakafhandelparameters for it were deleted by hand
(zaaktype_configuration 1 and its child rows) and ZAC restarted; the
zaaktype and its zaken stay in Open Zaak as data. Also found: ZAC's person
lookup needs PABC application role brp_zoeken, which podiumd's dataset
lacks (ZAC brp-rechten.rego); reported to helm-charts, podiumd-tests marks
the lookup's 403 as an expected failure; minikube does not patch the
dataset.

## Three-way comparison (ExternalsPodiumD dimp test 4.9.4, minikube, kees00; user: "yes, do both")

compare.py flattened the three podiumd value sets (hosts, secrets, images
and capacity masked), four sub-agents classified the 1637 differing keys.
minikube's gaps, now as ExternalsPodiumD: admin OIDC of Open Zaak, Open
Klant, Open Formulieren, Objecten, Objecttypen and Open Notificaties with
oidc_use_nonce false, oidc_token_use_basic_auth true and scope roles; Open
Archiefbeheer username_case_sensitive false and the default userinfo source;
Open Inwoner token basic auth off; ZAC AUTH_ENABLE_PKCE off (the old comment
called it a no-op; the zac chart renders it), turned on by
zac.experimentalPkce together with the realm requirement; Open Zaak without
Celery result backend; Open Formulieren without csrf.trustedOrigins (a
docker-compose leftover) and a duplicate defaultFrom; ExternalsPodiumD's
service labels; realm: offline sessions max lifespan on (7776000 s),
offline_access out of the default optional scopes and every client,
adminEventsExpiration 30 days, CONFIGURE_TOTP a default required action
(podiumd-tests clears it on the users it creates). `keycloak.sync_realm`
syncs all of it. Not copied: PABC functioneelBeheerderRole "administrators"
(dimp test): podiumd's realm template names the pabc client role
"administrator", as the chart default and dim1. kees00's gaps went to its
session. ExternalsPodiumD-only: e-Suite, Entra ID, ZGW Office Add-in, the
KISS website crawler, datamigratie, a pdok service that probably never
applied. Correction: ExternalsPodiumD's Objecten notifies as `notificaties`
on dimp test, not `objecten` as noted earlier in this file.

## Keycloak admin host for ITA (user: "yes, add the admin host for ITA now")

ExternalsPodiumD sets `keycloak.config.adminFrontendUrl` to a
`*-keycloak-admin.*` host (Keycloak's `hostname.admin`) and routes it to
`keycloak-nginx`; ITA's `web.oidc.authority` is that host in 7 of 8
environments (dimp/ontw uses the public host), KISS uses the public host
everywhere, PABC differs per environment. kees00 does the same for ITA. Only
dim1 and dimp/ontw put an IP allowlist on the admin host, so it is not a
security measure everywhere; the reason is asked in the untracked write-up
`keycloak-admin-host-oidc-authority-issue.md`. minikube now matches it:
`keycloak-admin.local` in the Keycloak Ingress (hence edge route, TLS
certificate, CoreDNS and /etc/hosts), `KC_HOSTNAME_ADMIN`, and ITA web's
authority on it. PABC stays on the public host, as kees00. Live: discovery through
the admin host gives issuer and login on keycloak.local (as
ExternalsPodiumD, whose realm frontendUrl is the public host); ITA's login
redirects there; the admin console moved to keycloak-admin.local
(keycloak.local/admin/ is 404); the admin REST API answers 401 anonymously
on both hosts. No allowlist: no
public access here. No memory cost.

## KISS sync failed after a network change: musl and the host's search domain

From 17:02 CEST the KISS Elasticsearch syncs (kiss-elastic-sync, Alpine)
crashed with exit code 139 after `Name does not resolve
(objecten.podiumd-minikube.svc.cluster.local:80)`, and podiumd-tests' KISS
search tests failed. The laptop had moved to a network whose search domain
is `home` (from the Wi-Fi's DHCP, since at least 09:32); pods inherit it.
With ndots:5, musl first tries
objecten.podiumd-minikube.svc.cluster.local.home. At 17:03 the VPN (tun0)
connected and NetworkManager put its DNS servers 192.168.10.3 and
192.168.10.10 first; they answer every such name with NOERROR and no data
(the home router 192.168.0.1 and 193.47.158.254/255 answer NXDOMAIN), so musl
stops there. The fix commit's message blames the home router; that is wrong. dns.py only covered
`<ingress host>.<search domain>`; CoreDNS now answers each outside search
domain as a whole with NXDOMAIN (never `local` or another parent of
cluster.local, whose zone would capture the cluster's own names). Applied with
dns.apply_hosts; a manual vac sync then finished.

## Pods without the laptop's search domains (user: "vpns come and go ... let's make the real / cleaner change")

The NXDOMAIN block for the host's search domains only helped for the domain
seen at the last deploy, read from an old pod; a VPN or network change in
between broke musl pods again. `provision.isolate_pod_dns`, run by
`start_node` after `tune_control_plane` (minikube start rewrites the kubelet
configuration too), writes the node's nameserver lines to
`/etc/kubernetes/pod-resolv.conf` and sets the kubelet's `resolvConf` to it,
then restarts the kubelet. Pods (ClusterFirst) then search only the cluster's
domains; CoreDNS (dnsPolicy Default) forwards to the same nameserver as
before. dns.py's search-domain block and `outside_search_domains` are gone.
Pods started before keep their search domains until they restart: applied
live by restarting CoreDNS and every running pod in podiumd-minikube.

## WireMock OOMKill (user: "here investigate wiremock")

WireMock was OOMKilled at 18:52 CEST (anon RSS 254 MiB, limit 256Mi). Two
causes. Its JVM (JDK 17.0.19) does not see the container limit:
`-XX:+PrintFlagsFinal` in the pod shows MaxHeapSize 23968 MiB and G1, while
Solr and Elasticsearch in the same node do see theirs; memory-tuning.md
wrongly said the limit gives a 64 MiB heap. And WireMock's request journal
keeps every request without a cap. A local copy of the image (256m, BAG
mappings) under 8000 requests: with -Xmx64m alone the heap ran out after
about 5900 requests; with `--max-request-journal-entries=1000` as well, RSS
stays at 123 MiB and 8000 requests take 5 s. Nothing reads the journal
(podiumd-tests and this repo checked). Now: explicit heap -Xmx64m, serial
GC, C1 only, journal capped at 1000. Deviation from the docker-compose
stack: capacity only.

## Why WireMock's JVM missed its memory limit (user: "4 ... do")

`java -Xlog:os+container=trace` in the pod: "controller memory is not
enabled ... One or more required controllers disabled at kernel level". The
laptop's kernel (7.2.6) lists only cgroup v1 controllers in /proc/cgroups,
no longer memory and cpuset, and JDK 17.0.19 reads that file to decide
whether container support works. Newer JDK builds no longer depend on it:
Solr (17.0.20.1), Keycloak (21.0.12), ZAC (25.0.3) and both Elasticsearch
JDKs (25, 26.0.1) detect their limits here. Only WireMock 3.13.2 (17.0.19,
pinned as in dimpact-zaakafhandelcomponent's docker-compose) is affected; its
explicit heap covers it. AKS nodes run older kernels, so this is
laptop-only.

## OMC in --full (user: "5 ... do")

OMC was left out of --full because 1.17.19 rejects every notification with
`source`. podiumd-tests now has a test for exactly that (bc683b6, strict
xfail), so OMC runs in --full as in ExternalsPodiumD and podiumd-infra, and
the test runs here too. Host omc.local; Notify goes to podiumd-tests' mock
server; podiumd-tests' bootstrap creates the abonnement.

## NGF edge aligned with ExternalsPodiumD (user: "yes, fix 2 and 3")

A comparison with ExternalsPodiumD main (made for kees00's NGF switch) found
these differences in this repo's edge. Each one is now fixed to match
ExternalsPodiumD:

- Keycloak's public host. dimp test's `hr-keycloak-nginx` (and dim1's and
  dimp/ontw's) rewrites Host and X-Forwarded-Host to the admin host for
  every path. Here keycloak.local forwarded its own host, so
  keycloak.local/admin gave 404. Now the Keycloak Ingress carries the
  annotation `podiumd-minikube/forwarded-host: keycloak-admin.local`, and
  `gateway.route_manifests` sends that host upstream for both of its hosts.
  Verified live: both hosts give issuer and login form on keycloak.local
  (KC_HOSTNAME is fixed). The admin console answers 200 on both hosts. An
  anonymous call to the admin API gets 401 on both hosts.
- NGF's CRDs. ExternalsPodiumD server-side applies the chart's `crds/`
  before every upgrade, because helm installs `crds/` only on the first
  install. `gateway.install` now does the same with `helm show crds`.
- NGF resources. ngf.yml's 50m/128Mi requests and 200m/256Mi limits now
  apply to the controller and to nginx.
- cert-manager. Here it was v1.12.2, wrongly recorded above as
  ExternalsPodiumD's version. ExternalsPodiumD runs chart v1.20.3 with the
  images pinned to v1.19.3 (PR 1647, 2026-09-14). `pki.install_cert_manager`
  now installs that, with ExternalsPodiumD's values minus the ACR images and
  the nodeSelector: crds.enabled, one replica each, its resources,
  `enableGatewayAPI`, and startupapicheck off. It upgrades when a different
  chart version runs; before, it skipped any installed cert-manager. The
  upgrade from v1.12.2 kept podiumd-tls Ready.
- ProxySettingsPolicy name. It was `public-gateway`; now it is
  `default-proxy-settings`, the name ExternalsPodiumD's
  `gateway_health_check.sh` requires. `gateway.apply` prunes the old one.

Still different, on purpose or open:

- That health check also requires a ClientSettingsPolicy
  `default-client-settings`. Neither policy is in ExternalsPodiumD's git, so
  their live values are unknown; until someone reads them, there is no
  ClientSettingsPolicy here (1 MB body limit).
- Route and alias names stay `hr-<host>` and the app's Service name;
  ExternalsPodiumD's are `hr-<app>-nginx` and `<app>-nginx`. The difference
  is cosmetic.

## cert-manager in ingress-basic (user: "move cert-manager to ingress-basic too")

cert-manager now runs in `ingress-basic`, as in ExternalsPodiumD, so the CA
Secret `podiumd-local-ca` lives there too. podiumd-infra's kees00 keeps
namespace `cert-manager`.
`pki.install_cert_manager` moves an existing release from the old namespace
`cert-manager`. It first annotates the cert-manager CRDs with
`helm.sh/resource-policy: keep` and the new release namespace; without that,
helm would refuse to adopt them. Then it uninstalls the old release and
deletes the namespace. The Certificates and their Secrets survive the move,
because the CRDs stay.

Found live: the new cainjector waited 75 s for the leader lease
`kube-system/cert-manager-cainjector-leader-election` of the uninstalled pod.
Until then the webhook had no CA, and `kubectl apply` of a Certificate failed
with "x509: certificate signed by unknown authority". So `pki.install_issuer`
now retries its apply for up to 180 s. Verified: a test Certificate became
Ready, podiumd-tls stayed Ready, and the live suite passes (28). The memory
baseline keys moved to `ingress-basic/cert-manager*`.

## ExternalsPodiumD's edge policies: git, not live (user: "yes, do 1 and 2")

The claims that ExternalsPodiumD sets no proxy buffers and no body limit hold
only for its git repo. Its `gateway_health_check.sh` requires
`default-proxy-settings` and `default-client-settings` live, so they most
likely exist there, with unknown values. `gateway.py`, `tests/test_edge.py`
and the untracked `ngf-response-header-buffer-issue.md` now say "in git",
and the write-up has the command to read the policies on dimp test. Until
someone reads them, nothing changes here: the 16k buffers and the 1 MB body
limit stay.

## ExternalsPodiumD's live edge policies, copied (user: "dimp test has kubeconfig t-dimp")

Read-only on dimp test (`t-dimp`) and dimp ontw (`o-dimp`), 2026-10-13. Both
environments are identical, the policies were created by hand (2026-04-07 and
04-09), are not in git, and are Accepted:

- ProxySettingsPolicy `default-proxy-settings`: bufferSize 128k, buffers
  8 x 128k, busyBuffersSize 256k.
- ClientSettingsPolicy `default-client-settings`: `body.maxSize: "0"`, so
  no request-body limit at the edge.

That corrects two assumptions from git above: ExternalsPodiumD has no KISS
/signin-oidc 502, and its edge does not reject uploads above 1 MB. minikube
now copies both policies (`gateway.proxy_settings_manifest`,
`gateway.client_settings_manifest`; the 16k buffers deviation is gone).
`tests/test_edge.py` now checks that a 2 MB POST passes the edge instead of
expecting 413. Verified live: both policies Accepted; `nginx -T` shows
`client_max_body_size 0`, `proxy_buffer_size 128k`, `proxy_buffers 8 128k`,
`proxy_busy_buffers_size 256k`; suite 28 passed. Memory: the buffers are
allocated per proxied response only, so idle usage does not change.
The untracked `ngf-response-header-buffer-issue.md` now only asks to put
both policies in git.

Reaching the clusters needed the INFO VPN plus a host route per API server
(`sudo ip route add <ip>/32 via 10.101.33.1 dev tun1`): the split tunnel does
not route the AKS API servers. kubelogin's devicecode login was swapped for
azurecli in a temporary copy of each kubeconfig.

## Loki levels off at GOGC 50

Measured on 2026-10-13, 2 h after the node started, after podiumd-tests' smoke
and core tiers: Loki uses 247 MiB. On 2026-10-12 it used 290 MiB after 1.3 h and
260 MiB after 2.3 h. It no longer grows as it did at GOGC 100 (202 -> 328 MiB
over a day), so the in-memory chunk settings stay as they are.

## Keycloak hostname as ExternalsPodiumD (user: "yes, align the Keycloak hostname")

Found while checking kees00's edge on 2026-10-13. ExternalsPodiumD (dimp test
`podiumd.yml`) and kees00 set `adminFrontendUrl` to the admin host and
`realmFrontendUrl` to the public host. podiumd's chart turns these into the
Keycloak CR's `hostname` and `admin` (both the admin host), the master realm's
`frontendUrl` (the admin host) and the app realm's `frontendUrl` (the public
host). minikube had `KC_HOSTNAME` on the public host and no realm
`frontendUrl`, so only the master realm's issuer differed.

minikube now does the same: `KC_HOSTNAME` is `https://keycloak-admin.local`,
and `keycloak.sync_realm` sets `frontendUrl` on both realms (`frontendUrl` is
added to `REALM_ATTRIBUTES`). The vendored realm file stays as copied.

Live after `deploy --full`, which matches kees00:

- zaakafhandelcomponent: the issuer is `https://keycloak.local/realms/zaakafhandelcomponent` on both hosts.
- master: the issuer is `https://keycloak-admin.local/realms/master` on both hosts.
- The login form posts to keycloak.local.
- The admin console answers 200 on both hosts.
- The live suite passes (28).

Found by podiumd-tests after this deploy: nobody could log in to the admins of
Open Zaak, Open Formulieren and Open Inwoner. Keycloak answered "Restart login
cookie not found". Their setup-configuration Jobs ran after Keycloak restarted
with the admin `KC_HOSTNAME` but before `sync_realm` set the realm's
`frontendUrl`. So discovery gave them `keycloak-admin.local` endpoints, which
they stored. Open Klant's Job ran later and stored `keycloak.local`. The login
then started on keycloak-admin.local, while the form posted to keycloak.local
without the login cookie.

Fix: `templates/keycloak/configmap-realm.yaml` imports the vendored realm with
`frontendUrl` added, so a new cluster has it from Keycloak's first start. The
rendered realm equals the vendored file plus that attribute. `sync_realm` still
sets it on realms that were imported earlier. A cluster from before de4f534
can still hit the same window once on its first deploy after it. A second
deploy repairs it, because every deploy reruns the Jobs.

## podiumd 4.10.0: Open Object (user: "yes, go with (a)")

4.10.0 is not published yet. helm-charts `main` is still on 4.9.4, so minikube
deploys `feature/podiumd-4.10.0` pinned at `d4d1b831`. It runs from a detached
worktree, `dimpact-samenwerking/helm-charts-podiumd-4.10.0`
(`helm dependency build` there once), through
`set-podiumd-version --path .../charts/podiumd`. monitoring-logging stays on
the published 1.0.15. `--path` also points monitoring-logging at the
checkout's 1.0.18, which drops the whole metrics stack from the render, so
`.podiumd-versions.yaml` gets `monitoringLogging: {version: 1.0.15}` back.

The chart's only dependency change from 4.9.4 is that `objecten` 2.12.1 and
`objecttypen` 1.6.1 become `openobject` 1.1.1, aliased `objecten` (Open
Object 4.1.0, which serves both APIs). `chart.objecten_shape` already
detected that from the tarball. The user's rule (2026-10-13) is that the
shape is always detected, so 4.9.* stays deployable. Everything below works on
both shapes; a render of 4.9.4 changed only SITE_DOMAIN, ALLOWED_HOSTS and one
config secret.

Changes:

- `values.yaml` `podiumd.objecten.image.tag: "3.6.2"` is removed. The chart
  already pins 3.6.2 (with a digest) on 4.9.4. On 4.10.0, the merged sets
  replaced it with `tag=null`, and that rendered `open-object:` in
  `create-required-catalogi`, which in 4.10.0 also uses the objecten image.
  That was a YAML parse error.
- KISS adapter: 4.10.0 reads `kiss.adapter.objecten.*` instead of
  `kiss.adapter.objecttypen.*`. Without our UUIDs,
  INTERNE_TAAK/SMOELENBOEK_OBJECT_TYPE_URL ended in `/objecttypes/`. Both keys
  now hold the same values through a YAML anchor.
- Objecten `allowedHosts` also lists `objecttypen`,
  `objecttypen.podiumd-minikube` and `objecttypen.local`, so the merged shape
  needs no `--set` for it. The KISS adapter's in-cluster
  `objecten.podiumd-minikube.svc.cluster.local` stayed allowed this way; the
  old merged `--set` had dropped it. `siteDomain: objecten.local`: the
  openobject chart requires it.
- `objecttypen.local`: `templates/objecten/ingress-objecttypen-alias.yaml`
  (merged only) routes it to `objecten`, as the upgrade guide describes. ITA,
  KISS and Open Formulieren keep their objecttypen.local URLs.
- podiumd's `create-required-objecttypen` Job now runs on the merged shape
  too. It was turned off there before. Open Object's `objecttypes_config` step
  creates the types without versions, and this Job adds the schema versions.
  It needs `objecten.configuration.oidcUrl`, and a superuser token in
  `configuration.secrets.create_required_objecttypen_token`, which
  `manifests.fixup_merged_objecten` adds as a `tokenauth` item (podiumd's own
  values.yaml example).

Live upgrade: before the deploy, `import_objecttypes objecttypes-api` ran on
Objecten 3.6.2 and imported 8 objecttypes and their versions. Without it, the
4.x container refuses to start (seen in an earlier merged test). After
`deploy --full`:
- the cluster runs `open-object:4.1.0`;
- the objecttypen Deployment is pruned;
- `check_for_external_objecttypes` prints OK;
- the 8 objecttypes each have 1 version;
- `objecten-config`, `create-required-objecttypen-job` and
  `create-required-catalogi-job` completed.

Objecttypes answer on objecttypen.local, on objecten.local and in-cluster on
`objecttypen.podiumd-minikube`. The live suite passes (28).
`objecttypen.podiumd-minikube.svc.cluster.local` answers 400; nothing uses
it, and classic objecttypen did not allow it either.

Memory on 4.10.0, settled, after podiumd-tests' smoke and core tiers:
- The objecttypen container (152 MiB in the baseline) is gone.
- Open Object's `objecten` is unchanged: 205 MiB, worker 167 MiB.
- Containers total 308 MiB less than the previous baseline. The node uses
  13.4 GiB.

The baseline was refreshed afterwards.

podiumd-tests found that the admin login on `objecttypen.local` fails.
Keycloak answers 400: podiumd 4.10.0 drops the `objecttypen` client, and the
`objecten` client registers only objecten's oidcUrl. Real 4.10 environments
behave the same way, so minikube keeps the chart's client. podiumd-tests now
logs in to the admin on the objecten host. The chart issue is kept locally
in `objecttypen-host-admin-login-issue.md`.

## The chart's operators instead of plain Deployments (2026-10-13)

podiumd-infra asked for this after kees00 hit four faults in the chart's
Keycloak wiring that minikube's plain Keycloak with ZAC's compose realm
cannot see. Kees decided: RabbitMQ goes completely, the external APIs stay as
they are, then Keycloak, Redis and Solr move to the chart's operators, in
that order. One replica each (laptop rule), capacity tuned like the rest.

### RabbitMQ removed

Open Notificaties 1.16.0 replaced RabbitMQ with Celery Beat; podiumd 4.8 and
later bundle 1.16.0 or newer. `templates/rabbitmq` and the
`opennotificaties.rabbitmqEnabled` flag only served podiumd 4.7.x, which is
no longer supported. Nothing ran it (the flag was false).

### Keycloak: podiumd's operator and realm `podiumd`

Replaces `templates/keycloak` (plain Keycloak 26.7.1 importing ZAC's compose
realm `zaakafhandelcomponent`), `podiumd_minikube.keycloak` (the live realm
sync) and `manifests.fix_realm`. podiumd's keycloak-operator (adfinis chart
1.13.0, operator and server 26.7.3) runs the server; the chart's Jobs
(`ensure-podiumd-admin-user`, `ensure-keycloak-operator-sa`, the
keycloak-config-cli imports of the master and `podiumd` realms, PABC's groups
Job) create the realms and clients on every deploy, as on kees00 and
ExternalsPodiumD. The Jobs carry no Helm hooks and wait for Keycloak in their
init containers, so `kubectl apply` suits them.

- CRDs: `helm template --include-crds` (in `manifests.helm_template`) renders
  the subchart's `crds/`; they equal keycloak-k8s-resources 26.7.3, including
  KeycloakOIDCClient and KeycloakSAMLClient, without which operator 26.7
  crashloops. `deploy._apply_crds` applies them first.
- Values as the reference environments: `instances: 1` (chart 2);
  `adminFrontendUrl` keycloak-admin.local, `realmFrontendUrl` keycloak.local;
  `skipRoles`/`skipGroups` false as podiumd-infra and ExternalsPodiumD's ontw
  environments icat, dim1 and mayk (ExternalsPodiumD's test environment keeps
  true): podiumd-tests' bootstrap assigns those roles and groups; the monitoring
  client on grafana.local (Grafana keeps anonymous access); no Datamigratie or
  Zaakbrug client (no such apps here); SMTP to mailpit; PABC's groups Job on
  (as icat).
- Apps: discovery on `/realms/podiumd/`; ZAC client `zac` and admin client
  `zac-admin-client` (chart defaults); Open Archiefbeheer's client `abc`. Each
  Django app's client secret moved to `configuration.secrets.keycloak_client_secret`:
  the chart's realm secrets read it, and without it `randAlphaNum` makes a new
  secret on every `helm template` (no `lookup`). `configuration.oidcUrl` added
  for Open Klant, Open Notificaties, Open Archiefbeheer (`-ui`), Open
  Formulieren (`-nginx`) and `pabc.settings.oidc.oidcUrl`: the chart builds each
  client's only redirect URI from it, so admin logins on the second host of Open
  Archiefbeheer and Open Formulieren stop working, as on the real environments.
- ZAC PKCE: `zac.experimentalPkce` now also sets `zac.auth.pkceEnabled`, which
  the chart's realm config turns into the client's S256.
- Laptop budget: Keycloak 512Mi/768Mi (chart 1700Mi/2Gi) with the old JVM
  flags, set by `manifests.tune_keycloak` in the Keycloak resource's
  podTemplate (server and its `keycloak-builder` init container); the
  podTemplate's container resources win over `spec.resources`, so the fixup
  copies them. The operator runs plain `java -jar quarkus-run.jar`, so its flags
  go in `JDK_JAVA_OPTIONS` (heap 192m, serial GC, C1), limit 384Mi (chart
  768Mi; IN-2233 OOMKilled at 256Mi with the default heap).

Found live on the first deploy, in this order:

- The operator could not write Keycloak's ServiceMonitor (403): the chart
  renders that Role only with `keycloak-operator.enableServiceMonitor` or when
  `.Capabilities` lists the ServiceMonitor CRD, which `helm template` never
  does. Set `enableServiceMonitor: true`, as ExternalsPodiumD.
- Then the ServiceMonitor patch failed with "spec.scrapeProtocols: field not
  declared in schema": `crds.crd_documents` applied two copies of each
  Prometheus operator CRD from monitoring-logging, and Loki's bundled
  grafana-agent-operator copy (no version annotation, years older) sorted after
  kube-prometheus-stack's 0.90.1 and replaced it. It now keeps the copy with the
  highest `operator.prometheus.io/version` per name, and parses only CRD files
  with a loader that reads a bare `=` enum value as a string.
- ZAC's productaanvraag seed Job logged in as the compose realm's
  `beheerder1newiam`. As podiumd-infra's seed-zac-zaakafhandelparameters.sh
  (podiumd-tests confirmed its bootstrap does not set these): its own user
  `podiumd-minikube-zac-seed` in group and realm role `beheerders`, required
  actions cleared, a new random password on every run, through the browser
  login (the chart's `zac` client has no direct access grants).
- Every chart client had no default client scopes, so ZAC saw no roles (403)
  and KISS would get invalid_scope: the chart lists only
  `optionalClientScopes`, and keycloak-config-cli then creates clients without
  the realm defaults. kees00 hit the same; podiumd-infra repairs it after the
  deploy (scripts/ensure-keycloak-default-client-scopes.sh). `deploy` does the
  same in `keycloak.repair_default_client_scopes`, once the realm import Job
  has completed: only clients without any default scope, Keycloak's own
  clients excluded.
- The old realm `zaakafhandelcomponent` stayed in Keycloak's database; deleted
  once by hand (kcadm).
- deploy's final wait reported the kube-prom admission Jobs as running for 900 s:
  their `ttlSecondsAfterFinished: 60` deleted them while the slower post-apply
  steps (the realm import wait, the first scope repair: about 100 kcadm runs)
  ran, so the wait never saw them finish. `manifests.keep_finished_jobs` drops
  the TTL from rendered Jobs (deploy deletes and re-runs them every time), and
  `deploy.unfinished_jobs` no longer remembers outcomes.

### Redis: podiumd's redis-operator

Replaces `templates/redis` (plain `redis:8.6.4`). podiumd's redis-operator
(opstree chart 0.26.1) runs RedisReplication `redis-ha`, as ExternalsPodiumD
and podiumd-infra; every app's DSN moved from `redis:6379` to
`redis-ha-master:6379` (the chart's default host carries namespace `podiumd`),
same DB numbers. `flush-redis` finds the master by `app=redis-ha,redis-role=master`.

- 32Mi/128Mi (chart 256Mi/512Mi), PVC on `standard`. Settled after the
  deploy: Redis 9 MiB, operator 25 MiB (old Redis 14 MiB).
- One pod, as Keycloak (chart: Redis 3, Keycloak 2; ExternalsPodiumD and
  podiumd-infra keep both defaults). The user (2026-10-22): no redundancy on
  a laptop, more pods only for a test that needs them, without a redeploy.
  Commit 2392e74 ran the chart's 3 for a few hours: redis-ha-1 and -2 each
  about 38 MiB (redis 23-26, exporter 12-14); podiumd-tests verified the
  #634 PDB `redis-ha-replication` with it.
- `podiumd-minikube replicas on|off` (`replicas.py`): renders with and
  without `replicas.SETS` (7 s each, identical between runs) and applies only
  the difference: a merge patch per changed object, objects one render lacks
  created or deleted. Live: `on` patches RedisReplication `clusterSize` and
  Keycloak `instances`, 79 s until redis-ha 3/3 (2 replicas connected) and
  keycloak 2/2 (Infinispan cluster view of 2, keycloak-0 not restarted);
  `off` 13 s, the master label stays on redis-ha-0. The scaled-down pods'
  PVCs `redis-ha-redis-ha-1`/`-2` stay (StatefulSet retention) and are reused
  by the next `on`. The Keycloak PDB stays off: `keycloak.podDisruptionBudget`
  is off in ExternalsPodiumD (on only in podiumd-infra kees00). After `off`,
  the command waits for a Ready pod with the master label: removing the
  master's pod leaves the label to the CronJob. Not seen live: podiumd-tests'
  failover test (podiumd-tests 229722a) deleted the master pod, and
  redis-operator 0.27 promoted no replica; the recreated redis-ha-0 was master
  again with its PVC's data within 25 s, so the master stays on redis-ha-0
  unless it is down longer.
- `off` with the master on redis-ha-1 (2026-10-26, promoted by hand with
  `REPLICAOF NO ONE`; the operator moved `status.masterNode` and the label
  within 30 s): scaling down left redis-ha-0 a replica of the removed pod,
  read-only (`READONLY You can't write against a read only replica`); the
  operator cleared `masterNode`, the label CronJob failed on it,
  `redis-ha-master` had no endpoints, and `off` failed after 5 minutes.
  redis-operator 0.27 promotes no replica. Fix: `off` runs `REPLICAOF NO ONE`
  on redis-ha-0 after the scale-down (no effect on a master); the operator
  then sets `masterNode` and the label follows. Live: `off` 30 s, exit 0,
  redis-ha-0 master and writable.
- The chart's `redis-ha-pre-delete` Job is a Helm pre-delete hook that deletes
  the RedisReplication; `kubectl apply` would run it on every deploy.
  `manifests.fix_up` now drops delete hooks along with test hooks.
- `redis-ha-master` has no endpoints until the chart's label CronJob (every 2
  minutes) labels the master; its first run on a fresh RedisReplication fails
  ("status.masterNode not set") and the second succeeds. The Celery workers
  retried "Connection refused" for about 2 minutes, then connected; as on the
  real environments after a Redis restart.

### Solr: ZAC's SolrCloud through the chart's solr-operator

Replaces `templates/solr` (plain `solr:9.10.1-slim` with `solr-precreate zac`).
podiumd's default for ZAC, as ExternalsPodiumD: the solr-operator and its
zookeeper-operator run SolrCloud `zac-solr`; ZAC's `init-solr-zac-core`
container creates collection `zac` (2 shards, replication factor 2, all on one
node here); `SOLR_URL` is the chart's `http://zac-solr-solrcloud-common`.
`templates/solr/ingress.yaml` keeps `solr.local` on that Service.

- Sizes: Solr 1 node (chart 3), `-Xms64m -Xmx512m`, 512Mi/768Mi (chart
  `-Xms512m -Xmx768m`, 1Gi/2Gi); ZooKeeper 1 replica as ExternalsPodiumD,
  96Mi/256Mi (chart 256Mi/512Mi). `manifests.tune_solr` adds the serial GC for
  Solr and `ZK_SERVER_HEAP=128` with the serial GC and C1 for ZooKeeper
  (zkEnv.sh's default heap is 1000 MB), plus CAPACITY_ENV, through the
  SolrCloud's podOptions.envVars and zookeeperPodPolicy.env.
- Settled after the deploy: Solr 333 MiB (plain Solr 252; four cores now),
  ZooKeeper 69 MiB, solr-operator 35 MiB, zookeeper-operator 32 MiB.
- The ZookeeperCluster CRD: the chart's zookeeper-operator has `crd.create:
  false` and the solr-operator's `crds/` lacks it; podiumd-infra applies
  solr-operator's `all-with-dependencies.yaml`. Vendored that one CRD from
  v0.9.1 (the operator's version; the chart's three Solr CRDs equal v0.9.1) as
  `vendor/solr-operator/`, rendered by `templates/solr/crd-zookeeperclusters.yaml`.
- Found live: ZooKeeper crashlooped, its image's JDK 11.0.16 throwing a
  NullPointerException in `Container.metrics` from the JMX agent on this
  kernel's cgroup v2. `-XX:-UseContainerSupport` in `SERVER_JVMFLAGS` (heap and
  CPU count are set explicitly). Solr restarted once while ZooKeeper was down.
- The old Solr PVC (5Gi) was deleted by hand; ZAC's index starts empty and
  indexes new zaken from notifications, as on kees00.

### Memory after the operator switch

After six deploys in a day, kube-apiserver held 1554 MiB (live heap 764 MiB).
The operators added 12 CRDs, 2.3 MiB of schema (Redis 0.91, Solr 0.88,
Keycloak 0.32, ZooKeeper 0.20; monitoring-logging's 2.4 MiB had cost +460 MiB),
so a restart (crictl stop, at Kees's request) separated the two: fresh, it held
740-775 MiB RSS for 10 minutes, live heap 410-470 MiB. The growth was deploy
churn, not the CRDs; a restart resets it (`start-cluster` does).

Baseline refreshed then, after podiumd-tests' smoke and core on the switched
cluster: containers 12133 -> 12366 MiB (+233 MiB for three operators' worth of
components, the plain Redis/Solr/Keycloak gone), kube-apiserver 875 -> 683 MiB,
node 14592 MiB. New: keycloak-operator 182, Solr 350 (plain Solr 245),
ZooKeeper 69, solr-operator 35, zookeeper-operator 33, redis-operator 25,
Redis 9 MiB.

### Keycloak operator: threads and heap

Measured with jcmd in the operator pod (JDK 25): heap 65 MiB committed, 55 MiB
used; metaspace 54 MiB; code cache 14 MiB; 127 threads, 100 of them the
operator SDK's two pools of 50 (reconciliation, workflow). One Keycloak
resource needs no 50-way concurrency: `QUARKUS_OPERATOR_SDK_CONCURRENT_
RECONCILIATION_THREADS` and `..._WORKFLOW_THREADS` 2, heap cap 192m -> 128m
(`manifests.KEYCLOAK_OPERATOR_ENV`). Threads 127 -> 54, PSS 207 -> 173 MiB
just after the restart; the Keycloak resource reconciled Ready, no errors.

## kees00 4.10.0 comparison (2026-10-13)

podiumd-infra's `values/kees00/4.10.0/podiumd.yaml` against ours (767 flattened
keys, triaged against ExternalsPodiumD dimp test, the chart defaults and this
plan). Adopted:

- Open Zaak's `notifications_config` retries 5 / backoff 3 / max 48, as kees00
  and ExternalsPodiumD; Open Klant, Objecten and Open Notificaties had them since
  alignment round 2.
- PABC's database `pabc` instead of compose's `Pabc`, as the chart and both
  reference environments: the init SQL, `podiumd.pabc.settings.database.name`.
  PABC's migrations and seed Jobs fill the new database on deploy; the old one
  was dropped by hand.
- The ZGW Office Add-in stays off, as podiumd-infra: ExternalsPodiumD's needs
  Entra ID (MSAL), which has no local stand-in (now in values.yaml).

Everything else is recorded above (compose client ids and RSINs, no e-Suite or
DigiD metadata, the objecttypen alias, edge routes from Ingresses) or kees00
differing from ExternalsPodiumD, which went to podiumd-infra: PABC's admin
client id, KISS's database name, ITA's Open Zaak URL, Open Formulieren's first
Objects API group, and keys no 4.10.0 template reads. OMC's JWT
issuer/audience (`OMC` on kees00, chart `omc`): nothing on kees00 signs a token
for OMC (no OMC abonnement), so the chart default stays; an OMC caller added
later must sign with the same values (podiumd-infra, 2026-10-13).

### kube-apiserver: GOMEMLIMIT

After deploys kube-apiserver's RSS reached 1097-1554 MiB (memory test failing
after nearly every deploy) while its live heap stayed 450-560 MiB (760 after a
day): the Go runtime kept the freed heap, having no limit (static pod, so no
`limits.memory` for limit_runtimes' GOMEMLIMIT). `provision.CONTROL_PLANE_ENV`
is now per pod: kube-apiserver `GOGC=50` + `GOMEMLIMIT`, etcd `GOGC=50` as
before; `with_control_plane_env` sets the values (it used to only add missing
names). Measured over one deploy each: 800MiB peaked at 853 MiB RSS, a working
set of 894 MiB, just above the memory test's 884; 700MiB peaked at 757 MiB RSS
and the test passes. CPU about 0.15 core on average over the deploy. A soft
limit: the runtime exceeds it rather than fail, with its GC CPU capped at 50%.

### Elasticsearch: ML off

Kees's go on the parked footprint idea #7. Neither nodeSet had the `ml` role,
but Elasticsearch 8.19 still started the ML module's native `controller`.
`xpack.ml.enabled: false` on both (KISS, Open Inwoner): after ECK's restart and
podiumd-tests' core tier, KISS 704 -> 669 MiB, Open Inwoner 681 -> 647 MiB.
KISS and Open Inwoner search tests pass (podiumd-tests). A configuration
difference from the reference environments with no behaviour behind it here:
nothing uses ML.

### Go: transparent huge pages off (GODEBUG=disablethp=1)

kube-apiserver showed a working set of 887 MiB (memory test tolerance 884)
under GOMEMLIMIT=700MiB, with a live heap of 512 MiB and an RSS of 774 MiB.
The difference was memory the process no longer mapped: the laptop kernel's
transparent huge pages are `always` (minikube's docker driver shares the host
kernel), the Go runtime releases freed heap in 4 KiB pieces, and the partly
released 2 MiB pages stay charged to the cgroup until the kernel splits them
under memory pressure. Proof: `memory.reclaim` on its cgroup took
`memory.current` from 937 to 706 MB with `anon` unchanged. All containers
together carried 514 MiB of such charge (Loki 183, etcd 54, Prometheus 54,
kube-controller-manager 38, ...), counted in the working set, the node figure
and the memory baseline. No OOM risk, but the numbers were wrong.

`GODEBUG=disablethp=1` (Go 1.21.6+, still in 1.26) marks the Go heap
MADV_NOHUGEPAGE: in `manifests.CAPACITY_ENV` (every container; other runtimes
ignore it) and `provision.CONTROL_PLANE_ENV` (kube-apiserver, etcd,
kube-controller-manager). After the restart the Go processes hold 0-6 MiB of
huge pages and the containers' total charge is 82 MiB. Capacity only; whether
the AKS nodes use `always` is unverified.

The deploy that rolled every pod hit a single-node problem: Loki's gateway
Deployment has a required pod anti-affinity on the hostname, so a rolling
update's new pod stayed Pending next to the old one (deploy timed out after
900 s). The fixup `manifests.allow_rolling_updates` drops required pod
anti-affinity from every Deployment, so a chart upgrade that adds one cannot
block a deploy again (a values.yaml override covered only Loki, and Helm did
not delete a null at that depth). The pods with the old rule were deleted by
hand once. The other required anti-affinities
(Loki, OpenBao) are StatefulSets, which replace their pod in place.
Smoke 143 passed, live suite 32 passed.

## --full budget 20 -> 17 GiB (2026-10-14)

The user asked to lower the ceiling. Measured after podiumd-tests' full tier
20261014-084043, settled: node 14623 MiB, containers 12095 MiB. Of that,
monitoring-logging (profile `metrics`) is 781 MiB in its containers plus about
460 MiB on kube-apiserver for its CRDs, so `--full` without it is about
13.4 GiB. 17 GiB leaves 2.4 GiB (16%) for deploys and growth of
podiumd-tests' data. The constant is also the cap that `deploy --full` and
`provision-cluster` warn below, so a node of 17 GiB no longer gets that
warning. The default profile's 16 GiB stays until it is measured: from the
baseline it is about 5.2 GiB of containers plus the node's 2.5 GiB overhead
(an estimate, not measured).

`deploy` without `--full` against a `--full` cluster failed at its last
step: `openbao.bootstrap` looked for the OpenBao StatefulSet in the cluster,
found the one the prune had just deleted (still terminating), and applied an
empty list of Jobs ("error: no objects passed to apply"). It now decides from
the render: no `openbao-config` Job rendered, no bootstrap.

The rerun then failed in the prune: it listed ECK's Secret
`kiss-es-elastic-user`, and ECK deleted it once its Elasticsearch was pruned,
before the prune reached it (`NotFound`). Prune deletes use
`--ignore-not-found`.

After the switch the default profile still ran KISS's three sync CronJobs and
ITA's notify CronJob (every 15 minutes), and the finished Jobs of every
disabled profile stayed; `show-cluster-status` and the live suite's
`enabled_profiles` read those Job pods as eight enabled profiles. Prune
skipped Jobs and CronJobs. It now prunes both: the rendered Jobs are in the
desired set (deploy deletes and recreates them before the apply), and a
CronJob's runs carry an ownerReference, so they are skipped and go with their
CronJob. Dry run against the default render: exactly the 16 Jobs and 4
CronJobs of the disabled profiles.

On the default profile ZAC's KvK lookup answered 500 (podiumd-tests'
test_company_lookup): `UnknownHostException: frankgateway-outway`.
`route_outbound` had rewritten ZAC's ConfigMap back to api-proxy, but ZAC
reads it as env at its start and its pod template had not changed, so it
kept the outway URL. Every workload that reads a routed ConfigMap now carries
the annotation `podiumd-minikube/outbound: <target>`, so toggling
`frankgateway` rolls it: ZAC on the default profile; with `--full` also
contact-web, its three sync CronJobs and Open Formulieren.

Default profile measured (user: "go, measure the default profile"): settled
after podiumd-tests' full tier 20261014-094412 (186 passed, 317 skipped for
absent components): node 7.0 GiB, containers 4.9 GiB (39 containers). The
default budget drops from 16 to 9 GiB, about 2 GiB of headroom as `--full`.

Postgres restarted on every switch between `--full` and the default profile,
and Objecten, connecting meanwhile, crashed once. The only difference in its
pod template was `SEED_OPENARCHIEFBEHEER`, which `01-seed-fixtures.sh` reads
only on an empty data directory, so the restart did nothing. Open
Archiefbeheer's fixture held only the admin user, which its create-superuser
Job already creates on every deploy (admin/admin), and a profile enabled
after the first start never got the fixture anyway. Removed: the fixture, its
seed block, the env var and its ConfigMap volume. Among the workloads of the
default profile, only ZAC's pod template now differs between the profiles
(its `podiumd-minikube/outbound` annotation, by design).

## Open Inwoner back to 1 uWSGI process (user: "just switch to 1 process")

The 2 processes of 10-10 were for image 2.4.3's `--lazy-apps`: each worker
restart (every 100 requests) reloaded the app for about 6 s. Image 2.4.6
(podiumd 4.9.4 and 4.10.0) starts uWSGI without it ("Avoid --lazy-apps as it
breaks our otel setup hooks" in its /start.sh), so a restarted worker forks
from the loaded master, as in the other Maykin apps. podiumd 4.9.0-4.9.3 ship
2.4.3 and are not deployed here any more (user). Expected saving about
120 MiB (one worker's PSS); podiumd-tests reruns its search-stall check.

## Leftovers for podiumd < 4.9.4 removed (user: "do 1-3")

podiumd 4.9.0-4.9.3 are no longer deployed here. Removed what only served
them: the Open Formulieren image pin 3.5.5 (4.9.4 and 4.10.0 ship 3.5.8, so
the pin downgraded it), the Open Zaak pin 1.29.3 (what both ship), and the
ZAC PKCE experiment (`zac.experimentalPkce`, `chart.zac_pkce_sets` with its
image 5.4.2, which would downgrade the shipped 5.4.5). The experiment was for
an unreleased podiumd 4.9 with a hand-bumped zac chart; ZAC's PKCE stays off,
as podiumd-infra (`pkceEnabled: "false"`), and `test_pkce_requirements` now
checks that no client requires PKCE. `values.flag` and `chart.member_text`
had no other caller and went too.

PABC's repository overrides (pabc-api, pabc-migrations, k8s-wait-for back from
acrprodmgmt.azurecr.io to ghcr.io) removed too: podiumd 4.9.4 and 4.10.0
already use the ghcr.io images; the rendered images are unchanged. No image
override of podiumd's apps is left in values.yaml.

Open Inwoner on 1 process still stalled: podiumd-tests measured 2.5-2.6 s
every ~133 searches. The worker recycles every 100 requests
(`UWSGI_MAX_REQUESTS` 100 in its start script; Open Zaak, Objecten and Open
Formulieren 1000, Open Klant never) and the first page request on a fresh
worker takes 2.6-3.8 s (timed in the pod; `/_healthz/livez/` stays fast).
Upstream restored `--lazy-apps` on 2026-09-02 (Python 3.13 workers segfault
when forked from a loaded master), so the next image stalls about 6 s again.
The user chose `UWSGI_MAX_REQUESTS=1000` with 1 process: a stall about every
1000 requests, web container 438 -> 317 MiB after a full tier.

Our own Jobs use podiumd's images (user: "can we always re-use the versions
bundled in the release?"): the storage chmod Job podiumd's
`global.images.busybox` (1.38.0-glibc, was busybox:1.38.0), ZAC's
productaanvraag Job the python image of keycloak-operator's
ensurePodiumdAdminUser Job (3.14.7-slim, was python:3.13-alpine). A parent
chart cannot read a subchart's defaults, so `chart.bundled_image_sets` reads
them from the podiumd tarball's values.yaml and deploy passes
`--set images.<key>`; the templates `required` them. Not reusable: podiumd's
postgres (16, no PostGIS; ours is postgis 17); Mailpit and WireMock are not
in podiumd.

## Postgres follows the release's major (user: "the same major version as the postgres used in the release")

podiumd pins `global.images.postgres` 16.15-alpine (ExternalsPodiumD's image
list has postgres 16 too); ours ran `postgis/postgis:17-3.4`. The template
now uses `postgis/postgis:<major>-3.5` with the major from podiumd's values
(`chart.bundled_image_sets` sets `images.postgresMajor`), and PGDATA is
`/var/lib/postgresql/data/pg<major>`, so a new major starts in an empty
directory. On a major change `deploy` runs `postgres.migrate_major` (user:
"migrate automatically"): pg_dumpall of the running server into
`.postgres-dumps/` (kept as a backup), the new Deployment, a restore with
psql, removal of the old data directories, and a restart of every workload
of the render. The restore runs after the init SQL, so "already exists"
errors (roles, databases, extensions) are expected and filtered, as is
pg 17's `transaction_timeout`; any other error stops the deploy with the
dump kept. Writes between dump and restore are lost.

## Checks for leftovers of older podiumd releases (user: "build the dead-code checks and document it")

Today's leftovers (two stale image pins, the PKCE experiment, PABC's
repository overrides, Open Archiefbeheer's seed) were found by hand.
`unit_tests/test_release_leftovers.py` now holds `OLDEST_PODIUMD` (4.9.4)
and lists every `podiumd<X.Y` marker with X.Y at or below it; raising it to
4.10 lists the five classic objecten/objecttypen places (chart.objecten_shape,
manifests.fixup_merged_objecten, three in values.yaml). It also fails on any
`image.tag` under `podiumd:` in values.yaml. Documented in README
("Code for older podiumd releases") and `.claude/memory/remove-unused.md`.

First live migration (17 -> 16) failed: the new data directory's init ran
01-seed-fixtures.sh, whose Open Klant loop saw the restored django_migrations
rows and inserted its fixtures while the restore ran; the restore's own rows
then broke Open Klant's unique indexes. The seed script now exits while
`/var/lib/postgresql/data/restoring` exists (outside PGDATA, on the same
volume); migrate_major creates it before switching, the cleanup after the
restore removes it. The restore step is `postgres.restore`, which also
restarts the Keycloak StatefulSet (the operator's, not in the render).

## Compose leftovers, step 2: unused parts and false comments (user: "do all four in that order")

From a read-only audit against ExternalsPodiumD and podiumd-infra. Removed:
the top-level profile flags (`objecten.enabled` ... `clamav.enabled`), which
no template read (every template gates on `podiumd.<app>.enabled`; kept
`metrics.enabled`, the Chart.yaml condition, and `objecten.merged`); the demo
productaanvraag form Job (no consumer; forms are podiumd-tests' bootstrap);
the `-web.local` second hosts of Open Archiefbeheer and Open Formulieren
(compose parity; allowedHosts now the public host plus the in-cluster nginx
Service, as ExternalsPodiumD); the `solr.local` Ingress and the `zac-admin`
Service with its Prometheus scrape job and live test (neither reference
exposes or scrapes them). Rewrote or dropped comments that were false (the
deleted vendored realm.json, keycloak-operator "off", Redis DB numbers,
"compose runs ...", the e2e zaaktype "as ExternalsPodiumD": it is
podiumd-infra's setting). The rendered manifest lost exactly those objects
and hosts.

## Compose leftovers, step 3: WireMock replaced by nginx (user: "replace wiremock by a leaner alternative")

WireMock served three fixed BAG answers (one address with and without
`expand`, one search) from ZAC's compose mappings, in a JVM of about 70 MiB.
`templates/bag-mock` serves the same vendored JSON with podiumd's own nginx
image (`global.images.nginx`, through `chart.bundled_image_sets`), one
worker, config `files/bag-mock/nginx.conf` (`map` on `expand` and `q`; `if`
with `try_files` does not work in nginx). Locally: the three answers byte for
byte with `application/hal+json`, anything else 404, about 3 MiB. Dropped
with it: WireMock's mappings, its heap and journal tuning, and the Accept
header matching nothing here needs. api-proxy's BAG location and the
Frank!Gateway route point at `bag-mock:8080`.

## Compose leftovers, step 4: no fixture seeding, names as ExternalsPodiumD

ZAC's compose fixtures (Open Zaak Applicaties, JWT secrets and catalogus,
Open Klant's ZAC integration-test data and token `fakeToken`) and
`01-seed-fixtures.sh`, with its wait on an exact migration count, are gone;
so is the migration's `restoring` flag, which only existed for that script.
What they held now comes from setup_configuration, with ExternalsPodiumD's
names (dimp test podiumd.yml):

- Open Zaak: credentials and Applicaties `zac`, `formulier`,
  `openarchiefbeheer` (EPD's UUIDs); ZAC `zgwApis.clientId: zac`. The
  catalogus comes from podiumd's create_required_catalogi_job (ALG, bron RSIN).
- Open Klant: tokenauth `zac` for ZAC's klantinteracties token.
- Objecten: tokenauth `zaak` (ZAC) and `formulier` (Open Formulieren, Open
  Zaak); services `objecttypen-api` and `notificaties-api` with client
  `notificaties`. Open Notificaties drops credential `objectsapi`, adds
  `objecten`.
- Objecttypen: tokenauth `objecten` and `formulier`.
- Open Formulieren: services `openzaak-{zaken,documenten,catalogi}-api`,
  `objecten-api`, `objecttypen-api`, client `formulier`.
- Open Archiefbeheer: services `openzaak-{zaken,documenten,catalogi,besluiten}-api`
  and `vng-selectielijst`, client `openarchiefbeheer` (was ZAC's).
- ZAC: BRP key header `x-api-key` (value unused by brp-personen-mock),
  `openForms.url` Open Formulieren's public host (was `localhost:9999`).

An existing database keeps its old fixture rows and services; setup_configuration
does not delete. podiumd-tests' Open Zaak client `open-formulieren` becomes
`formulier`.

The first deploy of step 4 failed on the existing cluster: Open Formulieren's
setup_configuration added `openzaak-zaken-api` beside the old `openzaak-zaken`
row, and `zgw_consumers_service.api_root` is unique (a fresh install has no
old rows). `postgres.rename_services`, run by deploy before the apply, renames
the old slugs in openformulieren, openarchiefbeheer and objects
(`RENAMED_SERVICES`); the rows keep their primary keys, so registration
backends that point at them keep working. Applied live once by hand before
the redeploy.

## values.yaml comments trimmed (user: "trim the long history comments")

The 44 comment blocks of five or more lines outside the configuration
strings (388 lines) now say only the constraint or reason, without the
history of how it was found (that stays in this log): 345 lines removed, 77
added. The rendered manifest is unchanged (default profile byte for byte;
--full differs only in a password a chart generates on each render).

## Duplicate env, Open Klant's secretKey, Open Formulieren's 2FA shim

- kubectl apply warned that Open Inwoner's low-latency worker had
  CELERY_WORKER_CONCURRENCY twice (the chart from lowLatencyWorker.concurrency,
  ours from extraEnvVars; both "1"). Fixup `manifests.drop_duplicate_env` keeps
  the last entry per name, the one Kubernetes uses; no container in the
  --full render has a duplicate now.
- Open Klant had Open Zaak's `secretKey` (copied from compose); now its own.
  Open Klant encrypts nothing with it; admin sessions start over once.
- Open Formulieren's production settings read DISABLE_2FA
  (`openforms/conf/base.py`, checked in the 3.5.8 pod), so the vendored
  docker_no2fa.py, its ConfigMap and mount, the settings-module override and
  the superuser Job's counter-override are gone; `extraEnvVars` sets
  DISABLE_2FA=True. Open Zaak, Open Notificaties, Objecttypen and Open
  Archiefbeheer keep their shims (their production settings do not read it).

The first deploy with `drop_duplicate_env` removed CELERY_WORKER_CONCURRENCY
from the live low-latency worker entirely: kubectl apply's merge keys env by
name, the previous apply had recorded it twice, and the new render had it
once, so the patch deleted the key. The worker then ran Celery's default
pool (682 MiB; tests/test_memory.py caught it). Restored once with
`kubectl set env ... CELERY_WORKER_CONCURRENCY=1`; recorded and live env now
agree, so later applies keep it. Any other cluster deployed before 8007086
loses it the same way on its next deploy and needs the same command once.

## Gemeente and RSINs as ExternalsPodiumD; comments inside the config strings

ZAC's gemeente was compose's (9999, FakeZacGemeente) and its RSINs
316245124/123443210; now ExternalsPodiumD's dimp values: 3467,
"Gemeente Dimpact", noreply@dimpact.nl, verantwoordelijke and bron RSIN
856683164, and the same RSIN in Open Formulieren's registration groups.
podiumd's catalogi Job finds catalogus ALG by the bron RSIN and would create
a second one, so `postgres.rename_rows` (was rename_services, now any
table/column) updates the existing catalogus' RSIN first; existing zaken keep
their old bronorganisatie. podiumd-tests uses none of these values.

The two long comments inside configuration strings (Open Zaak's
notifications, the objecten classic shape) are trimmed too; that changes
only comment text in two ConfigMaps.

## Databases objects/objecttypes renamed to objecten/objecttypen (user: "ok do it")

As ExternalsPodiumD (database, user and name per app). Not a data migration:
`postgres.rename_databases`, run by deploy before create_missing_databases,
renames an existing database and its role in place (connections refused and
closed first; Postgres renames no database with sessions) and sets the
password to the new name; Objecten and Objecttypen reconnect once the deploy
rolls them with the new settings. The init SQL creates the new names on a
fresh install; `postgres.RENAMES` uses `objecten`.

## kube-apiserver GOMEMLIMIT 700MiB -> 1200MiB (user: "the tests are hogging 5 cpus")

The node used 5.4 of 6 cores; kube-apiserver alone about 3, and not because
of requests (a few per second). Its /metrics over 10 s: 59 GC cycles, GC 48 of
61 CPU seconds, live heap 503 MB against next_gc 502 MB. With GOGC=50 the
heap target is 1.5x the live heap, so with 700MiB the soft limit was hit
permanently: 86,000 CPU seconds in 7 h 50 min since the morning's restart.
The live heap reaches 760 MiB over a day, so the limit is 1200MiB (above
1.5x of that); it still caps the freed heap the limit was introduced for.

## Huge pages off for the kubelet, containerd and kube-scheduler (user: "go ahead with 1, then 2")

The GODEBUG=disablethp=1 round (bb4d759) reached the containers and three
static pods, not kube-scheduler nor the node's systemd services. On 10-15,
after a reboot: kubelet 86 of 156 MiB anonymous memory in huge pages,
containerd 98 of 154, kube-scheduler 34 of 39. kube-scheduler joins
`CONTROL_PLANE_ENV`; `provision.tune_node_services` writes a systemd drop-in
(`/etc/systemd/system/<service>.service.d/20-go-no-huge-pages.conf`) for
containerd and the kubelet on every start and restarts the ones it changed
(running containers outlive a containerd restart; seen live). 10 minutes
after: 142, 135 and 32 MiB, no huge pages: about 40 MiB, less than the huge
page total suggested (most of it held live heap). The before values are from
3 hours of uptime, the after values from 10 minutes; recheck after a day.

## Elasticsearch's launcher JVM: smaller heap, C1 only

ES 8 starts the server from a launcher JVM (`elasticsearch-cli`, `-Xms4m
-Xmx64m -XX:+UseSerialGC`) that stays resident as the server's parent: PSS
98 and 97 MiB in KISS's and Open Inwoner's pods, with 13 MiB of heap in use,
metaspace 14 MiB, code cache 5 MiB. Its script appends `CLI_JAVA_OPTS`
(later flags win), so `CAPACITY_ENV` sets `-Xmx32m -XX:TieredStopAtLevel=1`;
other images ignore the variable, and the server's options (`ES_JAVA_OPTS`)
are unaffected. After the deploy: PSS 76 and 81 MiB (anonymous 87 -> 63-69),
about 40 MiB in total. The committed heap stays about 31 MiB either way; the
saving is the C2 compiler's memory and code cache.

## GOGC=50 for the kubelet, containerd and kube-controller-manager (user: "go ahead with the GOGC=50 one")

kube-apiserver and etcd already ran at `GOGC=50`; the kubelet, containerd and
kube-controller-manager ran at the default 100, so their heaps grew to twice
the live heap between collections. `NODE_SERVICE_ENV` (`GOGC=50` plus
`GO_NO_HUGE_PAGES`) goes into the systemd drop-in, renamed
`20-podiumd-minikube.conf` because it holds more than the huge pages setting
(the old file was removed from the node by hand; a fresh node never had it).
kube-controller-manager gets `GOGC=50` in `CONTROL_PLANE_ENV`. Anonymous
memory 30 minutes after a restart, without and with GOGC=50: kubelet 160 ->
110 MiB, containerd 147 -> 89 MiB; kube-controller-manager 89 MiB at 30
minutes (109 MiB at 82 minutes before, not a like-for-like compare). About
110 MiB in total; the extra GC CPU of three idle daemons is not measurable.

## Elasticsearch heap 192m (user: "go ahead with the Elasticsearch heap 192m too")

At 256m the old generation of both clusters peaked under 100 MiB, so both
nodeSets share one `ES_JAVA_OPTS` anchor at `-Xms192m -Xmx192m`
(ExternalsPodiumD 1g). After `deploy --full` and a podiumd-tests full tier:
KISS heap 155 of 192 MiB in use, old peak 94 MiB; Open Inwoner 134 of 192,
old peak 100 MiB; no full GC, no circuit breaker tripped, no restarts.
Working set after the tier: KISS 581 MiB, Open Inwoner 570 MiB (669 and 647
at 256m, measured after an earlier tier). The tier had 2 failures, neither
from Elasticsearch: `test_begeleider_starts_a_samenwerking[chromium-inwoner]`
(waits for `contact_approve`) also failed twice on 10-14 at 256m, and
`test_uploaded_document_reaches_the_zaak` passed when rerun.

## Cilium on ExternalsPodiumD's AKS clusters (user: "make a plan to add cilium similar to how externals has it")

The network section above said the AKS network plugin is in neither repo;
that stays true for the repos, but `az aks list` (2026-10-15) shows it per
cluster. Azure CNI overlay with the Cilium dataplane and Cilium network
policy: every ontw cluster (dim1-3, dimp, icat, info, mayk) and test dimp,
gene, icat, rott, plus accp-gene. Azure CNI without a policy engine: the
other acceptance clusters and test asse, ensc. Production is not visible to
our account. Advanced networking (Hubble) is off everywhere. podiumd-infra
uses Cilium only with `enable_nap=true` (johnb00); kees00 runs Azure CNI
overlay without it.

Read-only on t-dimp and o-dimp (INFO VPN, host routes to the API servers):

- `ds/cilium` and `deploy/cilium-operator` (2 replicas), Microsoft's builds
  of Cilium v1.19.8 (`cilium-distroless:v1.19.8-260923`); the DaemonSet adds
  `azure-iptables-monitor` and `cilium-fluent-bit` containers. No kube-proxy
  pods, no cilium-envoy, no Hubble. No resource requests or limits.
- `cilium-config` is identical on both clusters (144 keys). The keys that
  matter here: `kube-proxy-replacement=true`, `routing-mode=native`,
  `ipam=delegated-plugin` (Azure CNI hands out the addresses),
  `enable-ipv4-masquerade=false`, `enable-l7-proxy=false`,
  `enable-hubble=false`, `enable-policy=default`,
  `enable-k8s-networkpolicy=true`, `bpf-lb-sock=false`,
  `bpf-lb-external-clusterip=false`, `enable-host-legacy-routing=true`,
  `identity-allocation-mode=crd`, `enable-cilium-endpoint-slice=true`.
- NetworkPolicies: only `kube-system/konnectivity-agent` (AKS's) and
  `podiumd/keycloak-network-policy` (the Keycloak operator's, the same one
  minikube already has, unenforced under kindnet). No
  CiliumNetworkPolicy or CiliumClusterwideNetworkPolicy.
- Usage: the cilium pods use 288-497 MiB per node (with fluent-bit and the
  iptables monitor), 27-35m CPU.

So "like ExternalsPodiumD" means: Cilium 1.19 as the only CNI and service
proxy, Kubernetes NetworkPolicy enforced, no L7 proxy, no Hubble, no
policies of its own. On minikube the Azure parts cannot be copied: IPAM must
be Cilium's own (`kubernetes`), and with no Azure overlay to masquerade,
Cilium must masquerade itself. `bpf-lb-external-clusterip=false` conflicts
with the laptop's route to the edge's ClusterIP; that is the first thing to
prove on a spike cluster.

### Spike: Cilium 1.19.8 on a second minikube profile (user: "go ahead with the spike, always on")

Profile `podiumd-cilium` (`--keep-context`, 2 CPUs, 3 GiB, Kubernetes
1.37.0), next to the main cluster. Findings:

- minikube refuses `--cni=false` with containerd ("The containerd container
  runtime requires CNI"). `--cni=<file>` takes a manifest, so the Cilium
  chart is rendered with `helm template` and handed to minikube start; with
  `--extra-config=kubeadm.skip-phases=addon/kube-proxy` and
  `kubeadm.pod-network-cidr=10.244.0.0/16` the node runs without kube-proxy.
  `k8sServiceHost: control-plane.minikube.internal`, port 8443.
- Values as AKS's `cilium-config`: kube-proxy replacement, native routing
  with legacy host routing, no L7 proxy, no envoy, no Hubble, socket LB off,
  `bpf.lbExternalClusterIP: false`, CRD identities, policy mode default.
  Not copyable: IPAM `kubernetes` (AKS: Azure's delegated plugin) and
  iptables masquerade on (AKS: done by the Azure overlay).
- The edge path works without a deviation: with `lbExternalClusterIP: false`
  a container outside the node, routed through it as the laptop is, times
  out on 10.96.0.200; once the Service's LoadBalancer status holds that IP
  (what minikube tunnel writes on the main cluster) it gets 200. Pod to
  Service and node to ClusterIP work.
- NetworkPolicy is enforced: a policy allowing port 80 only from
  `app=allowed` blocks another pod and the outside path, allows the labelled
  pod; `kubectl port-forward`, `kubectl exec` and the node's own requests
  (kubelet probes) still pass.
- Memory: the agent's cgroup held 556 MiB, 420 of it kernel memory: the BPF
  maps, sized by `bpf-map-dynamic-size-ratio` 0.0025 from the host's 93 GiB,
  not the node's limit (CT maps are LRU, always preallocated). Fixed sizes
  (`mapDynamicSizeRatio: 0`, CT TCP 65536, CT any 32768, NAT and neigh 65536,
  policy, LB and auth maps 16384) bring it to 162 MiB (anon 114, kernel 34);
  the operator uses 56 MiB. kindnet (20) and kube-proxy (26) go away, so
  about +170 MiB before the GODEBUG/GOGC/GOMEMLIMIT tuning the other Go
  daemons get (90 of the agent's anon memory was in huge pages).

### Cilium in provisioning (user: "go ahead with the code")

`src/podiumd_minikube/cni.py` holds the values (as the spike, with the AKS
facts above), renders chart 1.19.8 with `helm template --repo
https://helm.cilium.io`, adds `CAPACITY_ENV` and `GOMEMLIMIT` through
`manifests.limit_runtimes`, and writes the result to `.cni/cilium.yaml`
(gitignored). `provision.start_minikube` passes that file as `--cni` with
`cni.START_ARGS` (no kube-proxy, pod CIDR 10.244.0.0/16); the path is fixed
because minikube stores it in the profile and rereads it on every start.
`start_node` then applies the manifest, so changed values reach a running
node, and refuses a node that still runs kindnet (a cluster from before
Cilium): two CNIs on one node would break every pod's network. Such a
cluster needs `teardown-cluster` and `provision-cluster`.

`bpf.mapDynamicSizeRatio: 0` from the spike had no effect (the chart skips
a falsy value; cilium-config kept 0.0025); the fixed map sizes override the
ratio for the maps that matter, so the key is gone. Limits: agent
192Mi/512Mi, operator 64Mi/192Mi (AKS sets none; ours give GOMEMLIMIT). On
the spike with the real render: agent 126 MiB, operator 47 MiB, env
`GOMEMLIMIT`, `GODEBUG=disablethp=1`, `MALLOC_ARENA_MAX=2`; the probes
(pod to Service, node to ClusterIP, outside to the LoadBalancer IP, policy
enforced, port-forward and exec through a policy) pass again.
`tests/test_cni.py` checks that kindnet and kube-proxy are gone, ds/cilium
is ready and cilium-config carries the values (2 passed on the spike).

### The main cluster on Cilium (user: "go ahead with the migration")

Rebuilt on 2026-10-15 (teardown-cluster, provision-cluster, deploy --full;
Kees ran it, the auto-mode classifier blocks the teardown for me). NGF and
cert-manager installed unchanged on Cilium; every workload rolled out and
every Job completed (early Job attempts failed while their dependencies
started, as on any empty cluster). The tunnel works with
`lbExternalClusterIP: false`, as the spike showed. Live suite: 32 passed;
`test_memory` failed only on Alloy (76 -> 187 MiB), which reads every log of
the new cluster from the start; recheck before refreshing the baseline.

Settled after the deploy: Cilium agent cgroup 351 MiB (anon 154, kernel
102: with 72 endpoints, each endpoint has its own policy map of
`policyMapMax` entries, so this grows with the pod count), operator 44 MiB.
`cilium-dbg status`: KubeProxyReplacement True, 365/365 controllers healthy.
The spike profile is deleted.

podiumd-tests on the Cilium cluster (its results 20261015-134457 smoke,
20261015-134516 core): bootstrap (with seeding) exit 0, doctor all ok
("1 agents ready; no Hubble"), smoke 143 passed / 7 xfailed, core 187
passed / 8 xfailed, 0 failed. It now records `cilium-dbg monitor --type
drop` per run: 0 policy drops in both runs. A hand-made TCP connect from
openzaak to keycloak-0:7800 showed "Policy denied", so the Keycloak
operator's policy is enforced, as on AKS.

### Cilium's BPF maps on the full cluster (user: "go ahead and measure policyMapMax 4096")

The agent's cgroup reached 465 MiB (anon 263, kernel 105) after the tiers.
`bpftool map show` summed by map: 101.7 MiB, of which the socket reverse
NAT map 38.3 (440754 entries: `bpf-sock-rev-map-max` is not in the chart,
so the dynamic ratio still sized it from the host's memory), policy stats
29.5 (65536 entries, per-CPU LRU), CT 8.5 + 4.3, SNAT 7.5, nodeport 5.0.
The per-endpoint policy maps are LPM tries that allocate per entry used
(memlock 0; at most 6 entries per endpoint here), so `policyMapMax 4096`
saves nothing and stays at AKS's 16384. With `policyStatsMapMax 16384` and
`extraConfig: bpf-sock-rev-map-max: 16384`: maps 42.7 MiB, agent cgroup 157
MiB (anon 117, kernel 29) right after its restart.

Found on the way: a values change that only touches cilium-config did not
restart the agent, so `cni.apply` left the old maps in place;
`rollOutCiliumPods` and `operator.rollOutPods` add a config checksum to the
pod templates. tests/test_cni.py: 2 passed.

The two failures of the full tier are not Cilium's:
`test_begeleider_starts_a_samenwerking[chromium-inwoner]` has failed in
every minikube full tier since 2026-10-14 14:53 (green at 14:13, on
kindnet): the inwoner's Open Inwoner account keeps the tagged e-mail
address `test_profile_email_reaches_open_klant` sets (its restore does not
stick), so the begeleider's contact finds no account. Sent to podiumd-tests.
`test_object_is_found_in_kiss_search[kennisartikel]` passed on rerun and
also failed once on 10-14; a kiss-sync timing flake.
podiumd-tests fixed the samenwerking failure in 36e2d8c: Open Inwoner syncs
the e-mail address both ways on every DigiD login, so another test's
inwoner login between the two cleanup steps put the tagged address back.
The e-mail test now changes inwoner2 in its own xdist group; the inwoner's
account and Open Klant on minikube were repaired by hand.

## podiumd 4.10.0 branch head 13f0a175 (user: "do you want to do a new deploy with those?")

The worktree `helm-charts-podiumd-4.10.0` moved from d4d1b831 to the
branch head 13f0a175 (#582, #583, #584 merged). A render diff of `deploy
--full` before the deploy (419 objects, was 414): Keycloak and its
operator 26.7.3 -> 26.8.1, Open Forms 3.5.8 -> 4.0.2, ZAC 5.4.5 -> 5.9.1,
PABC 1.1.1 -> 2.1.0, KISS 3.1.3 -> 3.2.0, OMC 1.17.19 -> 2.3.1, OpenBao
2.6.3 -> 2.7.1, gotenberg 8.37.0, OPA 1.21.1; new: Job
keycloak-repair-client-scopes, CronJob openbao-token-renewal, ConfigMaps
create-required-objecttypen-schemas, pabc-prefill and
openarchiefbeheer-patches. ZAC's objects now carry their namespace.

Found and fixed:

- Path mode packaged the checkout's stale subcharts: `helm dependency
  update` of this chart packages whatever the checkout's `charts/` holds,
  here the old pin's (kiss-chart 3.1.3, openforms 1.12.0), and KISS's
  schema then rejected the render. `dependency.sync` now runs `helm
  dependency build` in a path checkout first.
- Open Forms 4.0 rejects `catalogue_domain`, `catalogue_rsin` and
  `document_type_*` in the `objects_api` and `zgw_api` groups
  (`extra_forbidden`, helm-charts #583); they are gone from values.yaml, as
  the chart's migrate-openforms-4.0-api-groups.py does. A registering form
  sets its own catalogue and document types (told podiumd-tests).
- The productaanvraag seed picked the first zaaktype with the identificatie;
  #577 adds a version and ends the old one, so it now takes the one without
  `eindeGeldigheid`.

The first deploy failed 7 setup Jobs (objecten, openarchiefbeheer,
openinwoner, openklant, opennotificaties, referentielijsten config and the
ZAC seed): the Keycloak operator upgrade restarted keycloak-0 four minutes
after the Jobs started, the admin OIDC step got no discovery document, and
with `restartPolicy: OnFailure` the 6 retries ran out inside one pod
(which took its logs with it). Deleting the Jobs and deploying again: all
completed. Our realm scope repair fixed 1 client on the first deploy and 0
on the second; the chart's keycloak-repair-client-scopes Job now does it,
so keycloak.py carries `podiumd<4.10`. Live suite 32 passed; test_memory
failed only on kube-apiserver 845 -> 1130 MiB after two deploys in a row
(heap in use 939 MiB, no GC cycle in 30 s: no thrash; watch it).

### OMC 2.3.1's Open VTB settings (IN-3179, helm-charts PR #600)

On 13f0a175 OMC 2.3.1 answered every notification 500 ("The settings do
not contain a given value, or the value is empty: ZGW_AUTH_KEY_OPENVTB"): 2.x
builds a client for Open VTB at startup, and the chart left
`omc.settings.zgw.auth.key.openvtb` and `endpoint.openVtb` empty. podiumd-infra
gave kees00 placeholders (9841998); at Kees's request the helm-charts session
made PR #600 (be1b8939): chart defaults "not-configured" and
`https://openvtb.invalid`. minikube deployed the PR branch (worktree at
be1b8939, no values change here): test_notification_is_recognized
[without-source] passes; the as-opennotificaties variant and
test_new_zaak_mails_the_initiator are strict xfails on the `source` defect
again (206, inner 422). Reported to the PR.

### teardown-cluster on a stopped cluster

The first fresh install for podiumd-tests' 4.10 bug-report re-verification
(2026-10-19, helm-charts 3b0d3b4a) stopped in teardown-cluster: the cluster
was stopped, and `stop_tunnel` asked `minikube ip`, which fails (exit 83) on
a stopped profile. `stop_tunnel` now deletes the route via the gateway that
`ip route show` reports (`tunnel.routed_via`, also used by setup-tunnel), and
nothing when there is no route.

### podiumd's placeholder-credential check (helm-charts #568)

3b0d3b4a fails the render when a value is "dummy", "objectentoken" and the
like (`validations.yaml`, from the 4.10.0 security review #568). It named
`zac.objecttypenApi.token` and `zac.office_converter.username`/`password`.
values.yaml now sets `zac.objecttypenApi` (no template reads it; the check
still requires it; podiumd-infra sets it on every environment) to the same
token as `objectenApi`, and the Gotenberg basic auth to `zac` /
`zacOfficeConverterPassword` (neither reference project overrides it).

### Postgres serves TLS (podiumd 4.10 sslmode require)

The security review (#568) sets `database.sslmode: require` for every Maykin
app, as the reference environments' Azure Postgres needs (podiumd-infra:
"Required for Azure PostgreSQL"). Our Postgres had no TLS: openzaak and
openklant waited forever on `pg_isready` ("no response"), and the deploy
timed out. `manifests.serve_postgres_tls` (deploy renders only) adds a
cert-manager Certificate `postgres-tls` from the local CA (`tls.certificate`,
now taking the name) and starts Postgres with `ssl=on`. Postgres refuses a
key it does not own with mode 0600, so the container copies it from the
Secret before `docker-entrypoint.sh`. Verified live: Certificate Ready,
openzaak/openklant/zac roll out, openklant-config succeeds. The first
deploy after the change also restarted Postgres (Recreate), and the Jobs
that ran during that restart failed ("No route to host"); a second deploy passed.

### openbao-config wait on a fresh install

Fresh `deploy --full` of podiumd 4.10 (round 2 of podiumd-tests' bug-report
verification, helm-charts ad7f35c9): `openbao.bootstrap` waited 180 s for the
openbao-config Job and failed the deploy. The Job's `vault write
auth/oidc/config` fetches Keycloak's discovery document through the edge
(`https://keycloak.local`, 10.96.0.200) and got "no route to host" until
Keycloak answered behind it; the Job retried (backoffLimit 6) and completed
after 5 min 36 s. The wait is now 600 s, inside the Job's own retry budget.
A second `deploy --full` finished the round.

### OMC's actor in Open Klant

podiumd-tests' Notify receipt test (2026-10-19): after a delivery receipt OMC
registers a klantcontact, then `POST actorklantcontacten` failed 400 "Actor
object bestaat niet." and OMC answered 500. `omc.settings.omc.actor.id`
(3a91832c-f2bd-4f22-8d5b-557b44c0ed38, as ExternalsPodiumD dim1/icat and
podiumd-infra kees00) names an Open Klant actor that no chart or reference
project creates in code; the reference environments have it from their data.
The API assigns its own uuids, so `files/openklant/create_omc_actor.py`
creates it (geautomatiseerde actor "OMC") with `manage.py shell`, run by the
openklant-create-superuser Job when OMC is on. Live test:
`tests/test_database.py::test_openklant_has_omcs_actor`.

### Open Inwoner's KvK through the chart (helm-charts #604)

podiumd-tests' request (2026-10-19): `openinwoner.kvk.apiRoot` set to
`http://api-proxy.podiumd-minikube.svc.cluster.local/api/`, as podiumd-infra
kees00 (ExternalsPodiumD's charts predate #604 and leave KvKConfig to the
admin). The chart's Job openinwoner-configure-kvk then writes KvKConfig, and
podiumd-tests drops its bootstrap step openinwoner-kvk. The FQDN because
Django's URLValidator rejects `http://api-proxy/api/`. The Job inlines the URL
in its script, not in a ConfigMap, so `manifests.route_outbound` leaves it
alone: with the frankgateway profile Open Inwoner's KvK still goes to the
api-proxy, not the outway.

### Keycloak's public hostname on a fresh install (helm-charts #620)

podiumd-tests' known-issues re-check (2026-10-20) installs helm-charts
feature/podiumd-4.10.0 9294c856 plus PR #620 (branch
verify/podiumd-4.10.0-pr620, d3254424, charts/podiumd tree 638325c0). #620's
docs (8cbc19b3) say a fresh install sets `keycloak.hostname.hostname` to the
public realm host: the Keycloak CR otherwise takes `adminFrontendUrl` for both
hostnames, and discovery hands out keycloak-admin endpoints until the realm
import sets the podiumd realm's `frontendUrl`; Jobs, PABC and ITA that read
discovery before that keep the admin host ("Restart login cookie not found").
values.yaml sets `https://keycloak.local`, the URL form podiumd-infra kees00
(4.10.0) uses; ExternalsPodiumD sets nothing (existing environments only). The
admin hostname stays on its `adminFrontendUrl` fallback. No OMC Open VTB
override to drop: #600 was always deployed without one.

## --full gets Open VTB, ZaakBrug, the ZGW Office add-in and the metrics exporters (user: "if --full is no longer full, should it not be extended?")

A comparison of every `enabled` flag of the podiumd 4.10 chart over 23
reference values files (podiumd-infra values/*, ExternalsPodiumD
gemeenten/*/*) against `--full` found these podiumd 4.10 parts off here and on
elsewhere. The user approved each one, with the footprint cuts below, after
podiumd-tests' #620 re-check round:

- `zaakbrug`: podiumd-infra jimme00 (the only environment with it) and the
  chart's zaakbrug-deploy.md; `dtap.stage` TST as kees00. Open Zaak client
  `zaakbrug` (heeft_alle_autorisaties), Keycloak client `zaakbrug` (console
  SSO through the `application.security.console.authentication.*`
  properties), database `zaakbrug`, host zaakbrug.local (console and ZDS SOAP
  endpoints). `manifests.mount_zaakbrug_role_mapping` mounts podiumd's
  ConfigMap `zaakbrug-oauth-role-mapping`, which ExternalsPodiumD mounts with
  a post-deploy `kubectl patch` (the zaakbrug chart has no extraVolumes).
- `openvtb`: no reference environment runs it; the chart's openvtb-BASICS.md,
  shaped like Open Beheer (admin OIDC, Keycloak client `openvtb`), 1 replica,
  database `openvtb` with PostGIS, PVC `openvtb`, host openvtb.local. OMC
  points at it (`endpoint.openVtb` https://openvtb.local/berichten/api/v1, as
  podiumd-infra found: OMC fetches {endpoint}/berichten/{uuid}). Open VTB
  authenticates its API with DRF tokens tied to a user and
  setup_configuration has no token step, so Job openvtb-create-omc-token
  (`files/openvtb/create_omc_token.py`, `manage.py shell`) creates user `omc`
  with the token from `omc.settings.zgw.auth.key.openvtb`.
- `zgw-office-addin`: placeholder MSAL ids as podiumd-infra anna00/bas00 and
  kees00's older values (kees00/4.10.0 has it off until real ids exist); Office
  sign-in fails, the frontend serves manifest-office.xml on office-addin.local
  and the backend calls Open Zaak as client `office-add-in`, which its JWT
  hardcodes (seen in the running backend's app.js). The earlier note that
  Entra ID keeps it off was wrong: the reference environments deploy it with
  placeholders.
- Exporters, with the metrics profile only (`chart.METRICS_SETS`; their
  ServiceMonitors would pull in the monitoring CRDs, +460 MiB on
  kube-apiserver): `clamav.metrics` + serviceMonitor,
  `redis-operator.redis-ha.redisExporter` + podMonitor, `eck-operator`
  podMonitor, as kees00/anna00/bas00/johnb00 and ExternalsPodiumD
  dim1/icat/info/mayk. deploy-extended turns them off with metrics
  (`chart.NO_METRICS_SETS`).
- Left off, with reason: `mi` (SFTP export target), the datamigratie client
  (external app), `zac.brpApi.protocollering` and the BAG urlRewrite (icat
  only), `keycloak.podDisruptionBudget` (one node).

Found live:
- Open VTB's migrations run `CREATE EXTENSION postgis`, which its role may
  not: the init SQL now creates it, as for the other PostGIS apps (the live
  database got it by hand once).
- ZaakBrug looped on "no default datasource [jdbc/podiumd-minikube] found":
  Narayana looks up `jdbc/<instance name>`, the release name; the docs'
  `jdbc/podiumd` fits release "podiumd" only. The jdbc name stays empty, as
  jimme00, so the chart derives it.
- The ECK operator podMonitor did not render with `config.metricsPort` (as
  ExternalsPodiumD and the chart's values-enable-observability.yaml): eck-operator
  3.x reads `config.metrics.port` first, and its default "0" is a non-empty
  string, so `metricsPort` is never consulted. `config.metrics.port: "8080"`
  renders the PodMonitor; Prometheus scrapes all three exporters. Sent to
  podiumd-tests for a helm-charts report.
- ZaakBrug runs the serial GC by JVM ergonomics (memory limit below 1792 MiB),
  so G1 flags had no effect; after 15 minutes the old generation holds 332 MiB
  of 512 MiB, metaspace 120 MiB, so the 768M maximum heap stays.

Footprint (minikube only; kees00 keeps the chart sizes): ZaakBrug heap
128M-768M, C1 only, 768Mi/1536Mi (chart Xms=Xmx=4G, 5Gi/6Gi; ontw idles at
3388 MiB); Open VTB 1 replica, 1 uWSGI process (3 uwsgi processes: master,
http, worker). First working sets, unsettled: zaakbrug 676, openvtb 211,
add-in backend 27 and frontend 6, redis-exporter 21, clamav-exporter 8 MiB.

## Admin identity provider stand-in (podiumd-tests' handoff 887a327/9a10dc4; user: "Yes, build it")

kees00 4.10.0 and ExternalsPodiumD (dim1, dim3, dimp, icat, info, mayk ontw;
dimp test) set `keycloak.config.adminIdentityProviders`,
`adminIdentityProviderMappers`, `realmIdentityProviders` and
`realmIdentityProviderMappers`: IdP `accp-dimp-oidc` federates to Dimpact's
acceptance Keycloak, `admin-mapper` gives its users the master `admin` role,
and the podiumd realm puts them in `/administrators`. Keycloak 26.8
(CVE-2026-12388) refuses the admin mapper with 403 unless the IdP has
`allowAdminRoleMapping: "true"`; that broke kees00's deploy on 2026-10-20
(podiumd-infra e0492af, helm-charts #623). minikube set none of this.

Now the same four blocks (alias `accp-dimp-oidc`, the estates' mapper names)
federate to realm `acc-mock` in our own Keycloak, created by Job
import-acc-mock-realm-job (keycloak-config-cli, as the chart's realm imports,
from `templates/keycloak/acc-mock-realm.yaml`): client `otaauth`, user
`acc-admin`, credentials in Secret `keycloak-acc-mock` (values `accMock`; the
client secret is one YAML anchor). Keycloak does not trust the local CA, so the
IdP's backchannel URLs (token, JWKS, userinfo) use
http://keycloak-service:8080; the issuer stays https://keycloak.local/realms/acc-mock
because KC_HOSTNAME fixes it, and the browser URLs stay public.

Verified live (Keycloak 26.8.1): both imports succeed with the admin mapper;
a login on security-admin-console with kc_idp_hint=accp-dimp-oidc goes to
acc-mock, back to master, creates the brokered user and stops at
CONFIGURE_TOTP: minikube keeps the chart's `adminOtpEnabled` default (true), as
kees00, dim1 ontw and dimp test; six ExternalsPodiumD ontw environments set
it false.

## Postgres 15, the fixed-name Job check, deploy --skip-roles (podiumd-tests' handoff e5fa3b6; user's go on each)

- Postgres major follows the Azure estates, not the release image (user:
  "switch to 15, version should stay the same as on aks"): podiumd-infra
  kees00 creates Flexible Server 15; ExternalsPodiumD keeps no server config
  in its repo and podiumd-tests has no access. `images.postgresMajor: 15` in
  values.yaml; `chart.bundled_image_sets` no longer derives it from podiumd's
  `global.images.postgres` (16). `postgres.migrate_major` handled the
  downgrade unchanged: pg_dumpall of 16, fresh 15 data directory, restore
  without errors, clients restarted; the dump stays in `.postgres-dumps/`.
- `upgrade.undeleted_fixed_jobs`, warned by every deploy: the chart's
  non-hook Jobs with a fixed name (no content hash or revision suffix) that
  ExternalsPodiumD's pipeline does not delete before `helm upgrade`
  (pipelines/application.yml, "Delete stale one-shot Jobs"). It finds
  `openbeheer-config`: Open Beheer runs on ExternalsPodiumD dim1, dimp, info
  and mayk ontw, so a change to that Job's pod spec fails their upgrade with
  "field is immutable". Sent to podiumd-tests. openformulieren-,
  openinwoner- and opennotificaties-config are hooks now (their deletes are
  harmless leftovers).
- `deploy --skip-roles` (`chart.SKIP_ROLES_SETS`): keycloak.config.skipRoles
  and skipGroups true, the chart default and ExternalsPodiumD dimp. The realm
  import then creates no realm roles or groups and pabc-keycloak-groups-job
  adds PABC's; that Job only adds, so the difference shows on a fresh realm
  only. The default stays false (as kees00), since podiumd-tests' bootstrap
  assigns those roles.

## Postgres as Azure Flexible Server: grants and the extension allow-list (podiumd-tests' handoff e5fa3b6, item 3)

As podiumd-infra's scripts/create-postgresql-databases.sh and
create-test-environment.yml (`azure.extensions = POSTGIS,PG_TRGM`):

- The init SQL creates each database without OWNER (so postgres, standing in
  for the server admin, owns it) and grants the app role ALL on its database
  and on schema public; apps still own the tables they create, as on Azure.
  kees00's admin role also gets azure_pg_admin, which may create allow-listed
  extensions; here the init SQL creates PostGIS up front instead (pg_trgm is a
  trusted extension, which the database CREATE grant covers).
- `files/postgres/00-azure-extension-allow-list.sql`: an event trigger that
  fails CREATE EXTENSION of anything but postgis and pg_trgm. Event triggers
  are per database, so the init SQL installs it in template1 before creating
  the databases.
- `postgres.align_with_azure`, every deploy: gives each database with another
  owner to postgres with ALL granted to that owner, and (re)installs the
  trigger in template1 and every database. The first run moved 18 databases.
  It also drops openzaak's "uuid-ossp" (from the compose init SQL; nothing
  depends on it, and Azure does not allow it).
- Found on the way: the ConfigMap replaces the image's
  /docker-entrypoint-initdb.d, so postgis/postgis's own 10_postgis.sh never
  runs (the init SQL's old comment said it added PostGIS to template1); that
  is why Open VTB's database lacked PostGIS.

Live: deploy --full green; tests/test_database.py checks owner and trigger.

## The render runs lookup as helm upgrade; differences documented (podiumd-tests' handoff e5fa3b6, items 1a and 4)

`helm upgrade --install --dry-run=server` cannot run against this namespace:
Helm refuses objects its release does not own ("cannot be imported into the
current release"), and Helm 4's `helm template --dry-run=server` checks the
same. With `--take-ownership` the check is skipped, and a dry run writes
nothing, so every deploy now renders with `helm template --dry-run=server
--take-ownership` (`deploy.LOOKUP_ARGS`, 3 s): the chart's `lookup` reads the
cluster as in `helm upgrade`. Compared with a plain render only Grafana
changed: its admin password was regenerated on every deploy (Secret, PVC and
Deployment); it now stays (checked across a deploy). A real `helm upgrade`
into a scratch namespace would need a second full stack, beyond the laptop
budget. README "Why not helm install?" names what stays untested; README
"Differences from the estates" lists the rest, with what each leaves
untested. The service-link collisions cannot happen on an estate: `solr`
and `rabbitmq` Services are gone in 4.10, the chart sets the `<app>_PORT`
variables apps read, and `POSTGRES_PORT` only meets minikube's own
`postgres` Service.

## The chart's NetworkPolicies, phase 1 (user: "Yes, as kees00")

podiumd-infra kees00 (4.10.0, Cilium) runs `networkPolicies.enabled: true`
with phase 1 only (ingress allow-lists on the sensitive backends) and no
extra rules; `frankgateway.networkPolicies` stays off. minikube now does the
same, with `ingressControllerNamespace: ingress-basic` (NGF's data plane,
which reaches OpenBao). Cilium enforces them, as on ExternalsPodiumD's dim1-3
and dimp clusters. Rendered: redis-ha, openbao, frankgateway-etcd,
elasticsearch, zac-solr, zac-zookeeper, zac-office-converter and clamav
(kees00's seven plus ClamAV, which runs here).

Deviation: the estates scrape from namespace `monitoring`; our Prometheus
shares the namespace, and `monitoringNamespace: podiumd-minikube` alone would
open the whole namespace on those ports, which for Solr (8983) and OpenBao
(8200) are the main ports. `manifests.scrape_only_from_prometheus` adds the
Prometheus pod selector to that rule.

Live: all Prometheus targets up (Redis and ClamAV exporters behind their
policies), https://openbao.local through the edge 200, live suite 34 passed.
podiumd-tests: no test or mock talks to these backends directly, no extra
rule needed (its kees00 full tier passed with the same set).

Memory after podiumd-tests' full tier 20261020-112620 (baseline refreshed
2026-10-20): node 16384 MiB of the 17 GiB budget, containers 14262 MiB
(baseline before the extension 12691). New: zaakbrug 779, openvtb 230,
add-in backend 35 and frontend 6, redis-exporter 22, clamav-exporter 8 MiB;
kube-apiserver 1142 MiB after about ten deploys (GOMEMLIMIT 1200MiB; it drops
on a restart). Next candidate: ZaakBrug's maximum heap 768M -> 640M (old gen
holds 332 MiB) once podiumd-tests exercises ZaakBrug.

ZaakBrug's maximum heap 768M -> 640M (user: "Lower the ZaakBrug heap to 640M
now"). 5 minutes after start: 733 MiB working set, old gen 244 MiB used of
407 MiB committed, young gen 184 MiB committed. The serial GC keeps what it
committed at startup, so the saving shows at peaks (it was 779 MiB after a
full tier at 768M); re-measure after podiumd-tests' ZaakBrug tests.

## cilium-agent: leaked monitors, then GOGC=50

cilium-agent stood at 501 MiB against a 354 MiB baseline: eight
`cilium-dbg monitor --type drop --json` processes (73 MiB RSS each) left by
podiumd-tests' drop recorder, whose `kubectl exec` it stopped locally while the
remote monitor, writing only on a drop, never noticed (fixed in podiumd-tests
aaf5a6a; on AKS's distroless image the user chose to record only around tests
that expect drops). Clean: 241 MiB, Go heap 163 MiB held. The 354 MiB
baseline already held leaked monitors. Then `GOGC=50` on the agent (user's
go; `cni.values` extraEnv, as the control plane), applied with `cni.apply`
under the lock: 25 minutes later 129 MiB working set, Go heap 117 MiB held,
47 MiB live; edge, reachability and CNI tests pass.

## Slow 504s during an Open Klant outage: what is and is not the cause (user: "yes, verify it")

podiumd-tests' chaos test scales deployment openklant to 0 and saw ZAC's call
hang 30-60 s and the edge answer 504 (before Cilium: a fast 500). Checked:
- Cilium refuses a Service without endpoints at once
  (`service-no-backend-response: reject`; a probe connect fails in 0 s).
- The edge path (NGF -> ExternalName openklant-nginx -> openklant ClusterIP)
  does not hang: in two controlled outages (lock held), 120 probes 0.5 s apart
  got 401 from the old pod during its 30 s grace period, then 502 in about 4 ms
  once Cilium dropped the terminating backend.
- ZAC's log during podiumd-tests' runs shows both "Server response from
  Klanten: 504 (Gateway Timeout)" and 502. So the hang depends on ZAC's
  requests, not on routing. Unverified explanation: a request in flight
  when the pod stops answering keeps its connection without reply until the
  edge's 60 s read timeout. A short client timeout in ZAC would make that
  fail fast; openklant-nginx's proxy_connect/read_timeout of 300 s is podiumd's.

## Audit against ExternalsPodiumD: no missing components, no unexplained differences (user's rule, 2026-10-20)

User: "minikube should not lack features or components or have unexplainable
differences in config." Compared every key that one of ExternalsPodiumD's 8
environments sets (origin/main c977556: dim1, dimp ontw/test, icat, mayk on
podiumd 4.9.1, info 4.8.0, dim3 4.7.8, dim2 4.6.6) with minikube's effective
value (podiumd 4.10 defaults + values.yaml + --full). 153 keys remained after
dropping hosts, secrets, database hosts, mail relays and registries.

- Components: none missing; minikube runs a superset (podiumd-infra's
  optional set). Out: `mi` (SFTP target), the datamigratie app (external).
- 4.9 keys without effect in 4.10: Bitnami Keycloak (cache, truststore
  env, config-cli, serviceMonitor, adminOtpEnabled), separate objecttypen,
  kisselastic, per-app Redis and RabbitMQ, Open Archiefbeheer's
  twoFactorAuthentication, and openzaak `configuration.notificaties(.Authorization)`
  (chart 1.14 templates do not read them; notifications come from configuration.data).
- Mocks and minikube constraints: Mailpit without TLS, BAG mock, MSAL
  placeholders, the acc-mock IdP, no SFTP; capacity in memory-tuning.md.
- Aligned now: ZAC maxFileSizeMB 150 and nginx client_max_body_size 150M (7
  envs; chart 4.10 defaults 500/600M), ZAC signalering schedules (8), Open
  Inwoner DIGID_METADATA (8), disable2fa on Open Zaak and Open Notificaties
  (6, incl. dimp test), skipRoles/skipGroups back to the chart default true
  (dimp test/ontw, dim2, dim3, info; dim1, icat, mayk false: `deploy --import-roles`).
- Kept, explained in values.yaml: redis-ha's label-master CronJob every 2
  minutes (ExternalsPodiumD's office-hours schedule suits environments
  suspended at night; a laptop restarting Redis in the evening would leave
  redis-ha-master without endpoints); e2eTestZaaktype as kees00; PABC
  functioneelBeheerderRole `administrator` as the chart's realm and dim1
  (dimp test/ontw and info set `administrators`; podiumd-tests checks whether
  that role exists there).
- Not taken: the datamigratie client (no app or test uses it here; the
  KISS website crawler was added later, see 2026-11-03), ZAC to the otel-collector (removed with Tempo),
  icat-only BRP protocollering and KISS BRP headers (chart default and the majority).
Effect on tests before the change: only skipRoles and the PABC role could
let a test pass here that fails on dimp test.

Found on the next fresh install (helm-charts 8e286297): `helm template
--dry-run=server` also maps every kind against the cluster, so the first
render on a new cluster failed with "ensure CRDs are installed first" (the
operators' CRDs are applied from that render). `deploy.Options.render` now
falls back to the plain render on that error; on such a cluster lookup
finds nothing anyway.

## skipRoles/skipGroups back to false; the Keycloak operator's CRDs from upstream

The first fresh install with skipRoles/skipGroups true (helm-charts 8e286297)
showed what the setting covers: the realm import's whole `roles:` block, realm
and client roles (keycloak-podiumd-realm-config.yaml:1150-1216), and the
groups. The realm then held only pabc-keycloak-groups-job's six PABC roles and
groups, and podiumd-tests' bootstrap failed (no Klantcontactmedewerker, no
pabc administrator, no kiss Beheerder: kiss-kanalen got 403). The chart docs
advise false for O/T (docs/apps/pabc/enabling-pabc.md:232); true is for
long-lived realms that already have their roles (dimp test/ontw, dim2, dim3,
info), which a reinstalled minikube never has. Back to false (user's call),
with `deploy --skip-roles` as the opt-in; the earlier switch to true, made on
ExternalsPodiumD's majority without reading what the setting covers, was wrong.
After the redeploy the realm has 11 realm roles (podiumd-admin included) and
the client roles (kiss: Kennisbank, Klantcontactmedewerker, Redacteur, Beheerder).

podiumd-tests' CRD check found keycloak-operator 26.8.1 on older CRDs
(keycloaks without spec.unsupported.podTemplate.spec.schedulingGroup): the
render carries the adfinis subchart's bundled ones. As the chart's
scripts/install-keycloak-operator-crds.sh and the 4.10.0 upgrade docs require,
`crds.with_upstream_keycloak` replaces them, on every deploy, with upstream
keycloak-k8s-resources' CRDs for podiumd's keycloakImageVersion (26.8.1;
the client CRDs only exist from 26.7.0, so a 404 is skipped).

## Objecttypen API 401 for Objecten and Open Beheer (podiumd-tests' test_zgw_services_authenticate)

With Open Object 4 the objecten app serves objecttypen.local, so only its
token table counts. Objecten's own `objecttypen-api` service sent
`Token objectenToObjecttypenToken` and Open Beheer's `objecttypen-service`
`Token objecttypenOpenbeheerToken`, classic-objecttypen tokens Open Object does
not know: 401. `manifests.fixup_merged_objecten` covered only Open Formulieren;
it now maps each client's Objecttypen service to that client's objecten token
(`MERGED_OBJECTTYPEN_TOKENS`) and adds objecten's own header token to Open
Object's tokens. Same family as helm-charts #627 on ExternalsPodiumD (one
Open Object, one token and one service per client).

## Footprint round after the 8e286297 install (user: "do the recommendation + start with 5 measurements")

Measured under podiumd-tests' full tier first:
- Postgres: 489 MiB charged; `shared_buffers` sits in shmem (154 MiB), which
  the working set counts fully; the data pages read through the kernel are
  mostly inactive file cache, which it does not. `shared_buffers` 128MB ->
  64MB (templates/postgres/deployment.yaml): 407 -> 367 MiB right after a full
  tier (shmem 154 -> 88; anon 210 -> 239 in the larger tier).
- ZaakBrug: the serial GC kept 612 of 640 MiB committed with 268 MiB in use.
  `-XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30` (cap stays 640M): 798 -> 756 MiB.
- Alloy: 247 MiB = 74 MiB anon + 160 MiB active log-file cache; `GOGC=50`
  can only trim the anon part. Settled number still to measure.
- Solr: commits about 180 MiB of its 512m heap (old gen 118 MiB); a lower
  cap saves nothing, so not done.
- Full tier duration: 557.42 s for 549 tests before (a read-only agent in
  parallel), 610.90 s for 562 after (nothing in parallel; one Open
  Archiefbeheer race of 89 s): +7% per test, the slowest tests unchanged
  (worldline 130 s both). No clear slowdown from shared_buffers 64MB.

Found live: setting `monitoring-logging.alloy.alloy.extraEnv` (for GOGC)
replaced the chart's own list, which held `NODE_NAME` (fieldRef
spec.nodeName). Alloy's `env("NODE_NAME")` keep rule then dropped every log
target, and Loki received nothing from 19:21 to 20:05 CEST (podiumd-tests'
test_every_pod_logs_to_loki). values.yaml now carries NODE_NAME in that list;
tests/test_monitoring.py checks both entries. Lesson: a list override
replaces the chart's list, so copy its entries.

## OpenTelemetry metrics: opt-in `deploy --otel` (user's choice)

ExternalsPodiumD dim1, info and mayk set `settings.otel.disabled: false` for
the Maykin apps (icat sets true, the others leave the default off) and point
ZAC at the collector; the chart's values-enable-observability.yaml does the
same. Measured on Open Zaak, each 5 minutes after start: web 238 -> 291 MiB
(+53), worker and beat unchanged, the collector +5. Six Maykin web pods would
add about 300 MiB, the node about 16.9 of its 17 GiB. The user chose an
opt-in (`chart.OTEL_SETS`, with the metrics profile) over raising the budget
or folding Celery beat into the workers. ZAC reads its endpoint only with its
own opentelemetry-collector subchart enabled; that subchart's default name is
`<release>-opentelemetry-collector`, the shared collector's, so it runs at 0
replicas as `zac-opentelemetry-collector` and ZAC points at the shared one.
podiumd-tests' metrics test needs `--otel`.
The ZAC collector subchart's template writes `replicas` only when
`replicaCount` is truthy (`and (not autoscaling.enabled) (.Values.replicaCount)`),
so ExternalsPodiumD's `replicaCount: 0` runs 1 pod. Under `--otel` minikube
drops that Deployment in the render (`manifests.is_unused_zac_collector`).
Settled check after a clean full tier (20:49-20:59 CEST, 572.71 s for 562
tests: 1.019 s per test against 1.015 before, so no slowdown): Postgres 387
MiB (before 407), Alloy anon 57 (74); ZaakBrug 909 MiB, old gen 416 MiB
committed and 247 used: no full GC ran, so the heap free ratios returned
nothing and are removed again. Net gain of the round about 40 MiB.
Memory baseline refreshed from this state (node 16660, containers 14664 MiB).

## Dropped (planned 2026-10-20, dropped 2026-10-21): Celery beat inside the workers

The last large footprint lever. Five beat pods (baseline after a full tier):
Open Formulieren 248, Open Inwoner 246, Open Zaak 186, Open Notificaties 135,
Open Archiefbeheer 120 MiB, 935 MiB in total, each a separate Python process
with Django loaded. The images start beat with /celery_beat.sh and the worker
with /celery_worker.sh; the worker script passes no extra arguments, so `-B`
cannot be appended. Beat flags differ: Open Inwoner uses
django_celery_beat's DatabaseScheduler, the others a schedule file
`-s ../celerybeat/beat`, some with an empty `--pidfile=`. No podiumd-tests
test refers to beat pods; `seed-volume --scale-cluster N` scales Open Zaak's
worker, which with an embedded beat would run its periodic tasks N times.

1. Measure (nothing committed): on Open Zaak by hand, worker command = its
   image's `exec celery ... worker ...` line plus `-B -s /tmp/celerybeat-schedule`,
   openzaak-beat at 0 replicas; worker memory before/after and periodic tasks
   firing in its log; after a full tier. Expect 50-70% of the beat pod (the
   embedded beat is a forked child; copy-on-write pages get dirtied). Stop if
   Open Zaak saves under about 80 MiB.
2. Implement: `manifests.embed_celery_beat` with one table per app (worker
   Deployment, the image's worker command plus `-B` and the app's beat flags,
   the beat Deployment to drop; Open Inwoner's main worker only). A live test
   compares the table with /celery_worker.sh and /celery_beat.sh in the
   running images. The fixup refuses a worker with more than 1 replica;
   agree with podiumd-tests on --scale-cluster. Record the difference
   (values.yaml, plan.md, README): a worker crash also stops the schedule.
3. Verify: deploy, podiumd-tests full and chaos tiers, measure, refresh the
   baseline, commit.
Open decisions: default or opt-in (default only if step 1 shows at least
0.5 GiB over five apps); start step 1.

Step 1, 2026-10-21 (Kees's go; reverted, nothing committed besides this
note): stopped before any measurement. Open Zaak's worker with `-B -s
/tmp/celerybeat-schedule` (openzaak-beat at 0) crashed its embedded beat on
3 of 3 starts: `django.db.utils.OperationalError: consuming input failed:
... SSL SYSCALL error: Bad file descriptor`. Open Zaak sets
`CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"`
(src/openzaak/conf/includes/base.py:398), and Celery forks the Beat process
from a worker that already holds an open Postgres connection, which the child
then shares. The worker still logs "ready", so the schedule stops silently.
Open Inwoner uses the same scheduler; Open Formulieren, Open Notificaties and
Open Archiefbeheer set none (file schedule). The two blocked apps hold 432 of
the 935 MiB. Making it work needs code injected into the images (closing
Django's connections before the fork), which is a change in behaviour, not
capacity. Not pursued: the three file-schedule apps are 503 MiB in beat pods, and
an embedded beat saves only part of that, below the 0.5 GiB threshold.

Dropped, 2026-10-21 (Kees), neither default nor opt-in. An opt-in for the
three file-schedule apps (about 250-350 MiB, estimated) would be a deploy
flag nobody passes. It would add a shape neither ExternalsPodiumD nor
podiumd-infra runs (separate beat pods for all five apps). Beat would also
stop whenever its worker crashes, a coupling podiumd-tests' chaos tier would
then exercise. The fixup, its drift test and the replica guard cost more
upkeep than the saving is worth. Footprint room comes from capacity-only
cuts instead.

## Footprint 2026-10-21: unused CRDs

kube-apiserver is the largest container (1140 MiB in the baseline). A heap
profile (`kubectl get --raw /debug/pprof/heap`) showed a live heap of 435-466
MiB, most of it per-CRD state: serving info 86 MiB, OpenAPI v3 specs 45-97
MiB. Object counts are small (906 events, 124 pods), so the CRDs are the
lever: 76 CRDs, 8.25 MiB of JSON. Five monitoring.coreos.com CRDs have no
instance and no use anywhere: Alertmanager (off in podiumd-infra and the chart
default), AlertmanagerConfig, ThanosRuler, PrometheusAgent and ScrapeConfig,
1.85 MiB together. Deleted live (Kees's go) and the operator restarted: it logs
`resource "alertmanagers" ... not installed in the cluster` per kind and skips
those controllers; Prometheus kept running. Live heap after: 401-406 MiB, so
about 45 MiB less; RSS stays until the Go scavenger returns it.
`crds.apply_monitoring_logging_crds` now skips these and seven more from the
tarball whose operators do not run here (Loki's grafana-agent-operator and
rollout-operator CRDs, Alloy's PodLogs; Alloy's config uses no PodLogs). A
cluster that has them keeps them until it is provisioned again; deleted by
hand on this one.
Not done, each about 10-20 MiB and each watched by a running controller-runtime
operator that may fail to start without them: Redis operator's RedisCluster,
Redis and RedisSentinel, Solr's SolrPrometheusExporter, ECK's 12 unused kinds,
NGF's experimental Gateway API kinds.

## Footprint 2026-10-21: Grafana GOGC, Celery max-memory-per-child (dropped)

Both tried on a fresh `deploy --full` (10:24 CEST), measured after
podiumd-tests' full tier (532 passed, 9:36).
- Grafana `GOGC=50` (`monitoring-logging.grafana.env`), as Loki and Alloy:
  working set 239 -> 116 MiB. Kept.
- `CELERY_WORKER_MAX_MEMORY_PER_CHILD=358400` (350 MiB) in `CAPACITY_ENV`:
  Celery 5 reads `CELERY_WORKER_*` as worker options (confirmed for
  max-tasks-per-child in `inspect stats`; max-memory-per-child is not shown
  there or in `inspect conf`). The largest child reached 302 MiB, so the limit
  never fired; the Open Formulieren worker was 436 MiB (baseline 407).
  Dropped as unused. A lower limit would restart children often, each paying
  its Django start-up before its next task, which changes behaviour.

## keycloak-update-job failed: GOMEMLIMIT named the container

Found by podiumd-tests' `test_jobs_succeeded` after the deploy above. The
Keycloak operator's update Job (owner: the Keycloak resource) stayed in
`Init:CreateContainerConfigError`, `Error: container keycloak not found`, and
reached BackoffLimitExceeded. `manifests.limit_runtimes` set `GOMEMLIMIT` from
`resourceFieldRef` with `containerName: keycloak`; the operator copies the
podTemplate env into the Job's containers `actual` and `desired`. Fix: no
containerName, which the API accepts for env vars and resolves against the
container itself (server dry-run checked). Keycloak itself became Ready
through a recreate, so only the Job failed.

## Node pod limit 110: reached during a deploy, left as is

During the `--full` deploy every Job is recreated and every Deployment rolls
at once; with the old pods still terminating, the node passed the kubelet's
110 pods. 70 pods got `Too many pods` between 10:12:18 and 10:12:59 and were
scheduled within that window; nothing failed. Settled: 83 active pods.
Raising it (`--extra-config=kubelet.max-pods=150`) needs a cluster restart and
gains about 40 s per deploy; do it when the settled count nears 110 or a
deploy's wait times out.

## objecttypen alias Service vs helm-charts #631

helm-charts #631 adds a ClusterIP Service `objecttypen` to the podiumd chart
(`objecttypenCompatService.enabled`, default true; selector
`app.kubernetes.io/name: objecten`, 80 -> 8000), for the gateways that still
route the old objecttypen hostname. Our ExternalName alias of the same name
would then appear twice in one release and fail the install (reported by the
helm-charts session). `templates/objecten/service-objecttypen-alias.yaml` now
renders only when `.Values.podiumd` has no `objecttypenCompatService.enabled`:
the chart's own Service does the same job, as in the estates. Render checked:
on 8e286297 the alias renders; on the verify branch with #631 only the chart's
Service, with the same selector and ports as `objecten`.

## OpenBao metrics listener (helm-charts #625): off

#625 adds a metrics-only listener on 9101 with a ServiceMonitor and
PodMonitor (`openbao.serverTelemetry.serviceMonitor.enabled` plus the
`metrics` port in `server.extraPorts` and `server.service.extraPorts`). Only
the chart's `values-enable-observability.yaml` turns it on: ExternalsPodiumD
has no `serverTelemetry`, and podiumd-infra kees00 takes only the redis
exporter from that file. So it stays off here, and podiumd-tests'
`test_openbao.py` skips its 5 listener tests ("no OpenBao Service with a
metrics port"). The user (2026-10-21): wait until an estate turns it on.
When it comes: add it to the metrics profile; OpenBao pods restart once, and
the static seal means no manual unseal.

## Helm's release annotations on every rendered object (helm-charts #631 as merged)

The merged #631 (feature/podiumd-4.10.0 03691596) refuses to render when a
Service `objecttypen` exists without `meta.helm.sh/release-name` of this
release. `helm upgrade` sets that annotation on every object it applies, so
the estates pass; our deploy applies `helm template` output with kubectl, so
the live Service (applied from combined-2's #631) had none, and the
`--dry-run=server` render failed with "does not belong to release
podiumd-minikube". `manifests.mark_release_owner` now adds
`meta.helm.sh/release-name` and `release-namespace` to every rendered object,
as `helm upgrade` does. A cluster deployed before this fails its first render
once, because the render runs before the apply: annotate the Service by hand
(`kubectl -n podiumd-minikube annotate svc objecttypen
meta.helm.sh/release-name=podiumd-minikube
meta.helm.sh/release-namespace=podiumd-minikube`), as done on 2026-10-22.
A fresh cluster has no Service at render time.

Same day: the worktree's `charts/podiumd/Chart.lock` (gitignored, written by
the combined-2 build) still pinned zac 1.0.338 while #632 asks 1.0.355;
`helm dependency build` refuses a stale lock. `helm dependency update` in
podiumd and monitoring-logging fixed it. `dependency.sync` now runs that
update itself when a checkout's build fails with "out of sync" (the user's
go). Checked on a copy whose lock was built for 1.0.338: build failed, update
rewrote the lock to 1.0.355. Helm writes a new Chart.lock only when its
digest changes, so a hand-edited version line is no test.

## Footprint inspection, 2026-10-22 (user: "can the memory footprint be reduced further?")

Memory baseline refreshed at 18:04 CEST after podiumd-tests' full tier
(17:41-17:52, 592 passed, one pod per component, all profiles): node 14930 ->
16128 MiB, containers 13557 -> 14150 MiB. Largest rises: zaakbrug 813 -> 953,
keycloak 466 -> 489, keycloak operator 176 -> 190.

Measured 5 minutes after the tier, per candidate:
- Open Formulieren web: 740 MiB during the tier (+296), 425 after: one uWSGI
  worker at 190 MiB PSS, master 107, http router 101. Tier-only; nothing to do.
- Celery workers: parent and child about equal (Open Formulieren 172/193,
  Open Zaak 124/140, Open Inwoner 149/138, Open Archiefbeheer 95/105 MiB PSS;
  Open Notificaties 216 in one process). The images already recycle the child:
  `--max-tasks-per-child=50` (Open Zaak, Open Inwoner, Open Notificaties) or
  `CELERY_WORKER_MAX_TASKS_PER_CHILD` 100 (Open Formulieren). Neither
  ExternalsPodiumD, podiumd-infra nor helm-charts sets a per-child limit. A
  memory limit per child would save about 20 MiB per worker: dropped.
- ZAC: heap 264 used of 337 committed (G1, free ratio 30 already), non-heap
  273 committed of which metaspace 214 (WildFly's classes). Nothing to trim.
- Elasticsearch (Open Inwoner, KISS): server PSS 555/560 MiB = heap 192
  committed (old gen 88-99 used) + non-heap 208-217 (metaspace 154-157: the
  bundled modules) + native; launcher 77-81 MiB; 37-40 documents. A smaller
  heap risks the breakers (old gen peaks at 100 MiB); C1 only would save
  10-20 MiB of code cache. Not pursued.
- kube-apiserver: 1059 MiB working set, live heap 550 MiB (401-406 after the
  CRD filter on 2026-10-21), GC goal 804-840 MiB at GOGC 50, so GOMEMLIMIT
  1200MiB does not bind. Stored objects total a few MiB (84 secrets 1.3,
  117 ConfigMaps 2.8 MiB). A heap profile (`kubectl get --raw
  /debug/pprof/heap`, read with `go tool pprof` in a golang:1.25-alpine
  container) puts most of the live heap in CRD handling: OpenAPI spec merging
  and aggregation (106 + 81 MiB), CRD serving info (71), CRD conversion (45),
  OpenAPI v3 builder (43). 65 CRDs, 6.2 MiB JSON; about 2.9 MiB of it in CRDs
  without objects, most of which an operator watches (cert-manager, Cilium,
  NGINX Gateway Fabric, redis-, solr-, Keycloak and ECK operators).

### ZaakBrug G1 and kube-apiserver GOGC 25 (user: "try G1 with periodic GC on ZaakBrug", "try GOGC 25 on the apiserver")

ZaakBrug runs JDK 25 without a GC flag, so ergonomics picks the serial GC
(limit below 1792 MiB); it only shrinks at a full GC, which a tier does not
trigger. `javaOpts` now sets G1 with the same periodic GC and free ratios as
ZAC. kube-apiserver's GOGC 50 -> 25, applied with
`provision.tune_control_plane()` at 18:15 (the static pod restarts; the
cert-manager cainjector exited on the lost leader lease and restarted, as at
every kube-apiserver restart).

podiumd-tests' full tier 18:15-18:26: 592 passed, identical to the baseline,
no timeouts; 10m43s against 10m36s. Five minutes after it:
- ZaakBrug: 953 -> 659 MiB working set (cgroup anon 655 MiB).
- kube-apiserver: 1047 -> 526 MiB working set, RSS 1163 -> 606 MiB, heap goal
  409 MiB at a live heap of 325 (1.26x), 3 GC cycles a minute idle. Part of the
  drop is the restart: the live heap was 572 MiB before and grows with uptime
  and deploys. At a 572 MiB live heap GOGC 25 puts the goal at about 715 MiB
  instead of 865, so about 150 MiB of the saving lasts.
- Node 16128 -> 15.2 GiB, containers 14150 -> 13.3 GiB.
- Open Formulieren worker 464 MiB, +150 above its baseline (no change was made
  there): the candidate for the glibc malloc trial below.
Both kept.

### Node journal cap and cert-manager GOGC (user: "do 1 and 3")

The node's journald keeps its journal in `/run/log/journal`, a tmpfs that
counts as node memory: 98 MiB. `provision.tune_node_services` writes a
journald drop-in with `RuntimeMaxUse=16M` beside the containerd and kubelet
drop-ins (`node_drop_ins`) and restarts only the services whose drop-in
changed: 16 MiB after. cert-manager's three components get `GOGC=50` and
`GODEBUG=disablethp=1` through `pki.cert_manager_values`.
`install_cert_manager` skipped whenever the chart version matched, so the env
would never have reached a running cluster; it now also compares
`helm get values` with `cert_manager_values()`. `tls.py` imports `pki` as a
module to break the import cycle manifests -> tls -> pki -> manifests.
Applied 18:33-18:35; after podiumd-tests' full tier (18:36-18:46, 592 passed,
10m27s): cainjector 98 -> 44, controller 33 -> 22, webhook 38 -> 12 MiB
(partly the restart).

### glibc malloc trim trial on Open Formulieren: dropped (user: "do the python plan")

Question: can the Python pods give freed heap back sooner? glibc raises its
mmap and trim thresholds dynamically up to 32 MiB, so freed memory can stay in
the heap. Trial 18:33-18:57: `MALLOC_TRIM_THRESHOLD_` and
`MALLOC_MMAP_THRESHOLD_` at 131072 (fixed, which turns the dynamic adjustment
off) on openformulieren and openformulieren-worker with `kubectl set env`
(both glibc 2.36, Debian 12). podiumd-tests' full tier: 592 passed. Measured 5
minutes after the tier, against the same point after the tier before:
- web: uWSGI worker PSS 213 -> 212 MiB, master 107 -> 108, http router 102:
  no change.
- worker: Celery parent 210 -> 170, child 232 -> 193 MiB PSS, working set
  464 -> 350 MiB. But the pod had just restarted, and the working set is
  still above the baseline taken without the trial (314 MiB after a full tier
  at 18:04), so the drop is the restart, not the trim.
Below the 20 MiB per process that would justify a `CAPACITY_ENV` entry for
about 35 Python containers: reverted, nothing committed in code.

### Memory baseline after the 2026-10-22 tuning

Refreshed at 19:14 CEST after podiumd-tests' full tier (18:59-19:09, 592
passed, 9m59s) with ZaakBrug G1, kube-apiserver GOGC 25, the journal cap and
cert-manager GOGC 50 in place: node 16128 -> 15503 MiB, containers 14150 ->
13450 MiB. Down: kube-apiserver 1047 -> 545, ZaakBrug 953 -> 664, cainjector
98 -> 44, webhook 38 -> 12 MiB. Up by 30-40 MiB, tier variation with no change
made there: Open Formulieren worker, Open Inwoner, Loki, Postgres, Solr.

## podiumd 4.10.0, 2026-10-26 (user: "use podiumd-4.10.0 branch + pr #481")

minikube runs helm-charts `verify/podiumd-4.10.0-combined-4` f0548763:
feature/podiumd-4.10.0 9925133b (force-pushed 2026-10-23) + PR #481
f4b7e40f (monitoring-logging 1.0.19). The released `podiumd-4.10.0` tag has
the same `charts/podiumd` tree, so no separate deploy (user). monitoring-logging
1.0.19 is unpublished (latest 1.0.18); the local path stays until it is.
podiumd-tests: full tier 591 passed, 1 failed (ZAC logout test, passed on a
rerun), xpass podiumd-chart-1 (#481); chaos runxfail: 6 known defects.

### start-cluster after a reboot

minikube had been stopped since the host rebooted on 2026-10-23; the first
deploy failed on `dial tcp 192.168.49.2:8443: connect: no route to host`.
`start-cluster` (09:20-09:27 CET) brought every workload back, then its
tunnel step failed in a shell without a terminal: `sudo: a terminal is
required to read the password`. `tunnel.require_sudo` (shared with
update-hosts) now refuses up front with the command to run in a terminal.

Jobs that failed while the node started, each completed on a retry:
- `frankgateway-outway-seed`: APISIX answered 503 `has no healthy etcd
  endpoint available` until its etcd was ready; completed after 99 s.
- `zac-sig-del` (CronJob), `openbao-token-renewal` (CronJob): missed
  schedules ran at once, before ZAC and OpenBao were ready; completed after
  11 min and 77 s.
The Job backoff covers this; nothing to change.

### ZAC "Geen toestemming" after logout (full tier 09:38): not the cluster start

podiumd-tests' `test_logout_ends_the_session` ended on ZAC's "Geen toestemming"
page instead of Keycloak's login form, at 09:40:23, 13 minutes after
start-cluster had every workload ready (PABC answered throughout). Loki shows a
race between logout and a new login in one Keycloak session: at 09:40:22 ZAC
took a code for session `VqZHJD...` (login), at 09:40:23 the browser came back
to `https://zac.local/?code=...` with a second code of that same session,
Keycloak logged `SessionResurrectionGuardListener: Detected resurrection of
previously removed cache entry` (the logout had removed the session) and
answered ZAC's token request `CODE_TO_TOKEN_ERROR invalid_code`; ZAC answered
403. Keycloak and ZAC behaviour, one Keycloak instance: nothing in
start-cluster or this chart's wiring. Handed to podiumd-tests.

### Memory baseline on combined-4, 2026-10-26

Refreshed at 11:35 CET, 5 minutes after podiumd-tests' full tier
(20261026-101756, 592 passed), 2 hours 15 minutes after start-cluster: node
15503 -> 14193 MiB, containers 13450 -> 12990 MiB. Down 50-76 MiB each: the
Open Zaak web and worker, and the Open Notificaties, Open Klant and Open
Archiefbeheer workers (restarted 3 days ago, no long-lived growth yet). Up:
kube-apiserver 545 -> 705 MiB (GOGC 25 and GOMEMLIMIT still set; 575 MiB heap
in use, against 325 MiB live heap right after the 2026-10-22 restart that set
the old value), office-converter 36 -> 92 MiB (it converted documents during
the tier), Grafana 109 -> 148 MiB.

### Keycloak heap free ratios (user: "try the keycloak flag")

Keycloak's serial GC kept the old gen committed at 147 MiB with 88 MiB in use
(heap committed 230 MiB, in use 107). Added `-XX:MinHeapFreeRatio=10
-XX:MaxHeapFreeRatio=30` to `KEYCLOAK_JAVA_OPTS`; the serial GC applies them at
a full GC. Trial by patching the Keycloak resource at 11:39 CET, then
podiumd-tests' full tier (20261026-104152, 591 passed, 0 failed, 11:28).
Measured 5 minutes after it: working set 467 -> 427 MiB, old gen committed
147 -> 99 MiB (85 MiB in use), 3 full GCs for allocation failure and 6 for the
code cache since the start. Part of the drop may be the restart (one tier of
history instead of two plus chaos); the committed old gen is the flag's.

### A release for one dependency, a branch for the other (user: "use a release for one item and a branch for the other")

monitoring-logging 1.0.19 (#481) will not be published soon, while podiumd
4.10.0 is. `set-podiumd-version` took either two published versions or
`--path <podiumd checkout>`, so a published podiumd with a monitoring-logging
checkout needed a hand-edited `.podiumd-versions.yaml`, although
`dependency.sync` already handled a mixed selection. Each argument of
`set-podiumd-version <podiumd> [<monitoring-logging>]` is now a published
version or a chart checkout (a directory, or an argument with a slash);
`versions.select` replaces `set_version` and `set_path`, and `--path` is gone.
Without `<monitoring-logging>`, a podiumd checkout's sibling
`monitoring-logging/` is taken, else the recorded selection is kept.

Switched to `set-podiumd-version 4.10.0 <verify worktree>/charts/monitoring-logging`.
The published `podiumd-4.10.0.tgz` matches the verify worktree's
`charts/podiumd` (f0548763): same templates and values, same dependency
versions, Chart.yaml differs in formatting only. No redeploy needed.

### What was deployed, and the containers per chart (user: "can show-cluster-status also show what was deployed")

`deploy` renders with `helm template | kubectl apply`, so there is no Helm
release record, and `.podiumd-versions.yaml` holds the selection, which can
differ from what runs (it did: published 4.10.0 selected, the combined-4
checkout deployed). Pod labels cannot tell the charts apart: most pods carry
no `helm.sh/chart`, and a checkout has the same Chart.yaml version as the
release.

- `deploy` writes ConfigMap `podiumd-minikube-deployed` (`deployed.record`)
  right after the full apply: time, command line, each dependency's selection
  (a checkout as its repository directory's name with branch and commit,
  and "uncommitted changes" when dirty; the full path was too long, the
  user), and `Render.charts`. Not this repo's commit (the user: not
  relevant). It carries no
  chart labels, so prune leaves it; server-side apply, as the map is 24 KB
  (483 objects with `--full`).
- `Render.charts` maps "Kind/name" to the chart that renders it, from helm
  template's `# Source:` comment per document; `fix_up` now loads the
  documents one by one to keep it (same parse cost).
- `show-cluster-status` shows the record, adds "selected now: ..." where the
  selection differs, and counts running containers per chart: each pod's
  owners are followed (one `kubectl get` per owner kind) to the first rendered
  object, so operator-built pods (Keycloak, Prometheus, Elasticsearch, Solr)
  count for the chart that renders their resource. Pods no rendered object
  owns (podiumd-tests' mock server) count as "other".
- Live, `--full` on combined-4: podiumd 61, monitoring-logging 12 (Alloy 2,
  Grafana 3, Loki 2 + gateway, Prometheus 2, its operator, otel-collector),
  podiumd-minikube 3 (Postgres, Mailpit, bag-mock), other 1. The record for
  the 09:35 deploy was written by hand from the known facts (`deploy --full`,
  combined-4 f0548763 for both charts).
- `kube.reference` builds kubectl's "Kind.group/name"; it was
  `replicas._resource`.

### Deploy speed (user: "is there any speed that can be gained in cluster-bootstrap and in deploy?")

Measured on combined-4 with `--full` (2026-10-26):

- `dependency.sync` with a checkout selected took 32 s on every deploy:
  `helm dependency build` of the monitoring-logging checkout (20 s; it
  refreshes every repository index and downloads every subchart again), then
  `helm dependency update` of this chart (refresh, and podiumd 4.10.0's tgz
  downloaded again). Now the checkout's subcharts are built only when
  `helm dependency list` reports one not ok, and when every published version
  is fetched, the checkout is packaged with `helm package`: 0.3 s. The
  packaged monitoring-logging tgz holds the same 856 files with the same
  contents as the one `helm dependency update` built.
- `fix_up` parsed the render with PyYAML's pure-Python loader: 3.1 s of a
  6.9 s render; libyaml (`CSafeLoader`, `CSafeDumper`) 0.3 s, dumping
  0.5 -> 0.06 s; the loaded documents are equal. A `--full` render
  6.9 -> 3.2 s; deploy renders twice, `replicas` twice.
- The ready wait ran one `kubectl get` per workload per poll: 62 calls,
  2.4 s; now one call for all kinds, 0.2 s.
- Not changed: the storage-hooks render (2.9 s) could reuse the full render.
- The longest step: podiumd's Job `keycloak-repair-client-scopes` ran 304 s
  of the 09:35 deploy (the other Jobs at most 100 s): about 60 `kcadm.sh`
  calls, each a JVM start, 4-5 s at the chart's `cpu: 500m` limit against
  1.2 s in keycloak-0.
- The repair Job's CPU limit is `keycloak-operator.jobs.repairClientScopes.resources`
  in podiumd's values; ExternalsPodiumD and podiumd-infra keep the chart's
  500m. Copies of the Job on the idle cluster: 283 s at 500m, 66 s at 2. Set
  to 2 in values.yaml (requests 50m and memory as the chart): capacity only,
  the Job does the same calls. Recorded as a deviation there.
- The 17:51 deploy: 254 s, exit 0. Its slowest step was the podiumd realm
  import (`import-podiumd-realm-job`, 167 s), which our client-scope repair
  and the chart's repair Job wait for. Of that, 71 s were a Keycloak restart
  (the builder init container's new heap flags): the first import failed with
  `NoRouteToHostException` and the retry waited for Keycloak. The import's
  keycloak-config-cli runs at the chart's `configCliResources` limit 200m:
  copies of the Job took 37 s at 200m, 7 s at 2 (Spring Boot start 21.7 ->
  1.4 s). Set to 2 for both realm imports (podiumd, master); requests and
  memory as the chart; ExternalsPodiumD and podiumd-infra keep 200m.
- Our `keycloak.repair_default_client_scopes` is a podiumd<4.10 leftover (the
  chart's Job does the same since); it waits for the import, then found
  nothing to repair. Skipping it would not shorten the deploy: the wait for
  the chart's repair Job ends later.
- Two consecutive renders differ anyway (CRD order, a random Grafana admin
  password without the lookup), so a render hash cannot compare them.

Deploy times with `--full`, same charts (published podiumd 4.10.0 plus the
combined-4 monitoring-logging checkout), from timestamped deploy output:

| Phase | 17:51 | 18:06 |
| --- | --- | --- |
| Disk check, sync, namespace | 1 s | 1 s |
| Storage hooks, CRDs, Job deletion | 31 s | 31 s |
| Full apply, large ConfigMaps, Gateway, DNS | 25 s | 25 s |
| `repair_default_client_scopes` (waits for the realm import) | 166 s | 32 s |
| OpenBao, prune | 10 s | 15 s |
| Ready wait | 21 s | 61 s |
| Total | 254 s | 165 s |

- 17:51: sync, libyaml, the single ready poll and the repair Job's 2 CPUs in
  place; the realm imports still at 200m, and Keycloak restarted (71 s, see
  above). The 09:35 deploy before these changes took about 6.5 minutes (an
  estimate: its start time was not recorded).
- 18:06: the realm imports at 2 CPUs as well, Keycloak not restarted. The
  imports took 21-28 s (podiumd 28 s, against 167 s at 17:51). The chart's
  repair Job ran 115 s: it waits about 30 s for the podiumd import, then its
  kcadm.sh calls took about 85 s (66 s on the idle node: the other Jobs and
  restarting pods share the CPUs). The ready wait is that Job.
- What remains is the repair Job's one JVM start per kcadm.sh call, which
  only podiumd's chart can change, and about 1 minute before the Keycloak
  steps; the storage-hooks render (about 3 s) is the next small item there.
- Storage-hooks render (user: "reuse the full render for the storage
  hooks"): not reused. podiumd's `<app>-storage.yaml` look up our hostPath
  PV/PVC (`lookup` in podiumd's `_helpers.tpl`), so the full render must come
  after the storage apply: rendered first on a fresh cluster, it would carry
  podiumd's Azure-CSI PV/PVC too. storage-hooks.yaml itself has no lookup, so
  it now renders without `--dry-run=server`: 2.9 -> 1.0 s, the same 21
  documents.
- The repair Job's JVM starts (user: "fix the repair jobs java start"):
  kcadm.sh passes `KC_OPTS` to java (JDK 21). Per call in keycloak-0:
  1040 ms default, 690 ms with `-XX:TieredStopAtLevel=1 -XX:+UseSerialGC`,
  530 ms with an AppCDS archive as well (`-XX:+AutoCreateSharedArchive
  -XX:SharedArchiveFile=/tmp/kcadm.jsa`, written by the first call, 14 MB in
  the Job's /tmp). `manifests.tune_kcadm` sets it on every Job container on
  the Keycloak image: the repair Job and `pabc-keycloak-groups-job`. A copy
  of the rendered repair Job on the idle cluster: 66 -> 44 s.
- 18:45 deploy, with the lookup-free storage render and KC_OPTS: 139 s, exit
  0 (165 s at 18:06), Keycloak not restarted. Phases: sync and namespace
  1 s, storage hooks 10 s (11), CRDs and Job deletion 21 s (20), apply,
  ConfigMaps, Gateway and DNS 25 s (25), client-scope repair 29 s (32),
  OpenBao and prune 12 s (15), ready wait 41 s (61). The repair Job ran 86 s
  (115 s), pabc-keycloak-groups-job 50 s; the realm imports 24-25 s. The
  repair Job is still the last to finish.
- The repair Job's per-client kcadm.sh calls are registered as known issue
  podiumd-chart-26 (podiumd-known-issues 470a014, Low): one listing of all
  clients' scopes would replace about 4 calls per client.

### start-cluster time (user: "measure start-cluster")

`minikube stop` (26 s), then `start-cluster` on the `--full` cluster
(2026-10-26 19:04): 206 s, exit 0. The 10.96.0.0/12 route survived the stop
(`linkdown`), so the tunnel step needed no sudo. Phases: `minikube start` and
node tuning 12 s; pods re-reporting since the boot 5 s; waiting for the
workloads 185 s. Ready after the node was up: ZAC 186 s, Open Inwoner 153 s,
Keycloak 135 s, ZaakBrug 117 s, both Elasticsearch 103 s, the rest by 88 s.

- ZAC: init container `init-solr-zac-core` (curl to Solr) failed with exit 7
  at 18:05:52, the second Solr became Ready; kubelet's back-off retried it 52 s
  later, then ZAC took 63 s to become Ready.
- Keycloak: `keycloak-builder` init container (`kc.sh build` on every start,
  podiumd's `keycloak.podTemplate`, CPU limit 1) 40 s; the server started in
  11 s but became Ready 55 s later: its readiness probe has
  `initialDelaySeconds: 60` (startup probe 30 s, period 10 s).
- Open Inwoner: init `openinwoner-search-index` failed once while its
  Elasticsearch was starting; retried after 11 s.
- Fixups (user's go): `manifests.speed_up_keycloak_start` sets the Keycloak
  container's readiness probe `initialDelaySeconds` 0 (chart 60) and its
  startup probe 0 s delay, every 5 s, 60 failures (chart 30 s, every 10 s,
  30: the same 300 s budget), and `keycloak-builder`'s CPU limit 2 (chart 1;
  request 250m unchanged). `manifests.retry_zac_solr_init` wraps the script of
  ZAC's `init-solr-zac-core` in a retry every 2 s, at most 150 times, then
  exit 1 (tested in sh: success, success on a later attempt, give-up). Start-up
  timing only; ExternalsPodiumD and podiumd-infra keep the chart's probes,
  CPU limit and failing init container.
- The 19:13 deploy (putting these fixups on) failed after 89 s: the Keycloak
  CR changed, so the operator replaced keycloak-0, and our
  `keycloak.repair_default_client_scopes` ran kcadm.sh in it through
  `kubectl exec` just then (exit 137). The realm import it waits for had
  completed against the old pod. The chart's repair Job hit the same restart
  once and retried by itself. Since podiumd 4.10 that Job does the repair, so
  our step now returns when the render has it (`CHART_REPAIR_JOB_PREFIX`); it
  stays for podiumd<4.10. `deploy.jobs` moved to `Render.jobs`, which both use.
- With these fixups (deploy 19:16, 127 s), `minikube stop` and `start-cluster`
  at 19:20: 299 s, exit 0 (206 s before). Keycloak improved: builder 35 s
  (40), Ready 23 s after its server container started (55 s), 60 s after
  the node was up (135 s). ZAC's init container now retried in place and
  ended the second Solr was Ready (no back-off). But ZooKeeper and Solr were
  each killed by their liveness probes during the start: ZooKeeper (500m,
  liveness after 10 s) exited 143 after 67 s and was Ready 100 s after the
  node (27 s at 19:04); Solr's startup probe timed out and its liveness probe
  restarted it after 147 s, Ready 3.5 minutes after the node (70 s at 19:04).
  ZAC, waiting for Solr, was Ready 4.2 minutes after the node. The 19:04 run
  had no probe kills, so this depends on the CPU contention while all pods
  start; one run per change is not enough to compare.
- `manifests.ease_solr_start` (user's go): ZooKeeper's probes through the
  SolrCloud's `zookeeperRef.provided.probes` (the operator's values, liveness
  from 120 s instead of 10 s; all fields set, as the operator takes 0 for an
  unset one), and Solr's startup probe (the operator's `solr api` handler)
  with a 15 s timeout and 60 failures every 5 s (operator: 5 s, 10). Start-up
  only; ExternalsPodiumD and podiumd-infra keep the operators' probes.
- Three `start-cluster` runs after `ease_solr_start` (deploy 139 s; live
  probes checked): 177, 320 and 371 s. In run 3 (log kept for that run only)
  ZooKeeper was not killed, but Solr failed to start:
  `KeeperException$NodeExistsException` in ZkController, "Could not start
  Solr", CoreContainer shut down while Jetty kept running. Its live_nodes
  registration from before the stop still existed: an ephemeral node lives
  until ZooKeeper expires the old session, about Solr's zkClientTimeout
  (30 s) after ZooKeeper is up. Solr's liveness probe (every 20 s, 6
  failures) restarted it 3 minutes later; the second start worked. Solr was
  Ready 275 s after the node, ZAC 340 s. So the start time depends on whether
  Solr connects before the old session expires; a faster ZooKeeper (no
  liveness kill) makes the collision likelier. The other restarts in run 3
  (nginx and api-proxy exit 1, KISS and ITA exit 139, Keycloak, OpenBao,
  Open Inwoner's search-index init) did not delay the end.
- Fix (user's go, option 1 of three): `ease_solr_start` adds the init
  container `wait-for-stale-live-node` (Solr's image, `solr zk ls
  /live_nodes` against `<solrcloud>-solrcloud-zookeeper-client:2181`) after
  the operator's own. It starts Solr once the pod's own live_nodes entry is
  gone, or at once when `/live_nodes` does not exist (a fresh ZooKeeper),
  after at most 45 tries 2 s apart. Tested in the Solr container: entry
  present (waits, then gives up), entry absent (0 s), no `/live_nodes` (0 s).
- Three `start-cluster` runs with the wait (deploy 142 s): 177, 228 and
  188 s (median 188 s; before the start-up fixups 206 s, one run; with the
  probe changes but without the wait 177/320/371 s). No Solr or ZooKeeper
  restart in any run; the wait took 16, 33 and 4 s. Last Ready: Open Inwoner
  144-152 s (its search-index init fails once while Elasticsearch starts) and
  ZAC 137-193 s; in run 2 Solr was Ready at 122 s and ZAC at 193 s.
- After all deploy and start-up changes: podiumd-tests' smoke tier (176
  passed, 9 xfailed, 1 xpassed) and full tier 20261026-192243 (591 passed,
  0 failed, 22 skipped, 30 xfailed, 2 xpassed: podiumd-chart-1 from #481,
  zac-7; 11:45, the same as the 11:53 run before the changes).
- The "Job deletion" phase (12 s at 18:45) was two things: `kubectl delete
  job` of 37 Jobs, 5 s (it waits for each; no Job or Job pod has a
  finalizer, so each is gone at once: 3 throwaway Jobs took 54 ms), and the 4
  upstream Keycloak CRD downloads, one after another (1.5 s now, about 7 s
  then). Now `--wait=false` and the downloads in parallel (0.81 s).
- 20:49 deploy with both: 133 s, exit 0 (139 s at 18:45). Job deletion to
  CRD apply 6 s (12); all 37 rendered Jobs were re-created by this deploy
  (creation times checked). Our client-scope repair step skipped itself. The
  ready wait (61 s) is still the chart's repair Job.

### Fresh provision time (user: "how about cluster bootstrap speed?")

Teardown, `provision-cluster` and a first `deploy --full` on 2026-10-26
21:01 (podiumd-tests agreed; it bootstrapped again afterwards: 49 steps,
smoke 176 passed): teardown 22 s, provision 671 s, deploy 845 s.

- The node no longer lacks registry access: `crictl pull` in the node
  pulled from Docker Hub (2 s). The early rule (plan.md, step 4: "Minikube's
  inner Docker has zero network access") dates from the Docker runtime.
- Provision: `minikube start` 13 s; then 50 s until the control-plane
  tuning, which restarted the four static pods in 103 s; NGINX Gateway Fabric
  22 s; cert-manager and the issuer 26 s; images 450 s: 60 images, 17.8 GB in
  the host's Docker, host `docker pull` per batch 212 s in all, `docker save`
  plus `minikube image load` one at a time 238 s (Open Zaak, 701 MB: save 6
  s, load 4 s).
- Deploy: OpenBao bootstrap 286 s (it runs while the other pods start), the
  wait 506 s. Everything but ZAC was Ready 384 s after the apply. ZAC booted at
  21:17, got 403 from Open Zaak (its authorisations were not there yet:
  `WFLYCTL0080`), WildFly stayed up "started (with errors)", and only its
  liveness probe restarted it 8 minutes later.
- Fix: deploy's ready wait restarts ZAC once when its log shows the failed
  boot, as start-cluster did. `ZAC`, `BOOT_FAILED`, `zac_state` moved from
  `restart` to `deploy`, with `deploy.restart_zac` for both.
- Provision pulls only images the host's Docker lacks for linux/amd64
  (`provision.cached`: `docker image inspect` of `{{.Os}}/{{.Architecture}}`;
  an arm64 copy on Apple Silicon is pulled again). A `docker pull` of a cached
  image still asks the registry: 212 s for 60 images; the check takes 0.9 s,
  and all 60 were cached here.
- Image loading: per batch the `docker save`s now run in parallel and only
  the `minikube image load`s one at a time (6 images: 7.8 -> 3.2 s to save).
- Not changed: the control-plane tuning (103 s). `tune_control_plane`
  already writes the four static pod manifests before waiting once, so they
  restart in parallel; the time is kube-apiserver and etcd restarting.
  minikube passes component flags at start (`--extra-config`), not the
  environment variables GOGC and GOMEMLIMIT.
- Second fresh provision (22:00, podiumd-tests agreed): teardown 23 s,
  provision 391 s (671). The ZAC restart fired at 22:06:37, but
  `openzaak-config` (ZAC's Open Zaak authorisations) completed only at
  22:07:42: the new pod booted at 22:06:54 into the same 403 and failed
  again, and its liveness probe had to restart it. Deploy now restarts ZAC
  only once `openzaak-config` is no longer running (`deploy.OPENZAAK_CONFIG`).
- That deploy then failed after 1241 s: after 900 s Open Inwoner (init
  container in CrashLoopBackOff) and both Elasticsearch clusters (health red,
  primaries unassigned: "isn't allowed to allocate") were not ready.
  `/var/lib/docker` was 95% full (7 GB free; 77% after the first fresh
  provision): Elasticsearch places no shards above its disk watermarks.
  `docker system df`: images 48.6 GB (42.9 reclaimable), local volumes 70.2
  GB, of which the active minikube volume about 67 GB. Not pruned: the user
  decides. Cause of the larger node volume not found yet. The ZAC fix with
  the `openzaak-config` gate (5556ba9) is untested on a fresh install.

### Disk space (user: "what can be done to clean the disk further? and can this be put in the cluster teardown?")

After the user extended `/var/lib/docker` to 148 GB, a second `deploy --full`
completed the fresh install (298 s). On the fresh node 17.8 GB of images took
about 66 GB: containerd snapshots 24 GB, containerd content (packed layers)
19 GB, and 21 GB of tarballs `minikube image load` leaves in
`/var/lib/minikube/images`. Deleted those by hand (82% -> 68%, 82 images
still in the node); provision now deletes them after each batch
(`NODE_IMAGE_TARBALLS`). Host: 39 older tags of the chart's own image
repositories (up to 18 GB before shared layers); provision and teardown now
remove them (`provision.remove_old_tags`, one `docker rmi`, which refuses an
image a container uses). Other repositories' images (19, 9.9 GB, e.g. other
projects), dangling volumes (3.2 GB) and the build cache stay. Not done:
containerd `discard_unpacked_layers` (up to 19 GB; untested for imported
images).

### OpenBao bootstrap no longer blocks the deploy

On the first fresh install of 2026-10-26, `openbao.bootstrap` took 286 s,
nearly all of it `kubectl wait` on the openbao-config Job, which retries until
Keycloak answers through the edge. Prune, the ready wait and with it the ZAC
restart check all waited behind it. Bootstrap now only initialises, mints the
config token and re-runs the Job; `deploy._wait_ready` already waits for every
rendered Job, and calls `openbao.wire_outway` once the Job is no longer
running (the KV put needs the mount the Job creates). Checked helpers:
`_wait_ready`'s Job state (extended, as the ZAC restart's `openzaak-config`
gate), `polling.wait_until`; no separate thread or wait. Verified on the
running cluster: `deploy --full` 128 s, exit 0, the outway's KV entry written
after the Job completed. The gain on a fresh install (estimated up to the
Job's 286 s) is measured at the next fresh provision.

### Third fresh provision: helm fetch retried on network errors

2026-10-27 09:32: teardown 28 s, then `provision-cluster` failed after 20 s:
`helm template cilium --repo https://helm.cilium.io` got "lookup
helm.cilium.io on 127.0.0.1:53: i/o timeout" from the host's dnsmasq; seconds
later every lookup resolved again. `process.fetch` now retries a command for
60 s while its stderr shows a Go network error (dial tcp, i/o timeout, no
such host, TLS handshake timeout, connection reset), and raises any other
error at once. Used where helm downloads with captured output: the Cilium
render, jetstack's `helm repo update`, NGF's `helm show crds`, and the
`helm upgrade --install` of cert-manager and NGF: these capture their output
now and print it once they succeed (`shown`); helm prints nothing during
`--wait` anyway. `helm dependency update` still streams its output and is
not retried.
Checked helpers: `process.output` (wrapped), `polling.wait_until` (the retry
loop); no retry existed before.

### Keycloak's admin user retried in place on a fresh install

Third fresh `deploy --full` (2026-10-27 09:43): podiumd's
`ensure-podiumd-admin-user` Job writes podiumd-admin into Keycloak's database
with SQL, and on a fresh database its `SELECT id FROM realm` failed until
Keycloak had created its tables. The Job's pod back-off spaced the retries
41-162 s apart; the 6th pod passed at 09:51:17, 8 min after the apply. The
Keycloak operator account, the realm imports, the client-scope repair and
the apps' config Jobs waited behind it. `manifests.retry_in_container`
(was `retry_zac_solr_init`, same mechanism) now wraps that container's script
in a retry every 2 s, at most 150 times, as ZAC's Solr init container. Only
the timing changes: the same script runs until it passes, as the Job's own
retries do in ExternalsPodiumD. Checked helpers: `retry_zac_solr_init`
(generalised, no second copy), `_pod_spec`/`_containers`.

### Third fresh install: results

Teardown 28 s; `provision-cluster` 478 s (391 s yesterday; not broken down
yet). First `deploy --full` (09:43:23) reached the ready wait after 169 s,
OpenBao no longer in front of it, but failed after 1078 s:

- `ensure-podiumd-admin-user` passed only at 09:51:17 (see above), and eight
  config Jobs (objecten, openarchiefbeheer, openformulieren, openinwoner,
  openklant, opennotificaties, referentielijsten, ita-nieuw-cv-notify) used
  up their backoffLimit of 6 container restarts (restartPolicy OnFailure)
  meanwhile. Their pods were deleted with the Job, so the cause per Job is
  not in a log; Keycloak not yet usable is the likely one.
- ZAC: the restart at 09:52:56 came after `openzaak-config` but before
  `create-required-catalogi-job`; WildFly failed again on
  `CatalogusNotFoundException` (domein ALG), and the liveness probe had to
  restart it. The restart now waits for both (`deploy.ZAC_JOBS`).

A second `deploy --full` (10:01) passed in 135 s.

### Provision: Cilium from the host, one kubelet restart

The third fresh provision spent 106 s between `minikube start` and the
control-plane tuning, and 118 s in the tuning. Found from the kube-system
events and the node's container start times:

- 106 s: the node pulled Cilium's agent (718 MB) from quay.io itself,
  09:35:47-09:37:02, then the agent took about 25 s to become ready. A host
  `docker pull` of the same image took 270 s an hour later: quay.io's speed
  decides. Now `start_minikube` pulls the Cilium images into the host's Docker
  when it lacks them, and passes them to `minikube cache add` for the start:
  minikube loads its cache into the node before it applies the CNI. The cache
  list is global, so `minikube cache delete` follows, also after a failed
  start. The Cilium chart names its images by tag (`image.useDigest: false`,
  same for the operator): a loaded image does not match the registry digest,
  so the kubelet would pull anyway. Throwaway profile (2 CPUs, 4 GB):
  `cache add` 34 s (from the host's Docker), events "already present on
  machine", Cilium ready 13 s after `minikube start` returned.
- 118 s: the static pods ran with the new env 11-45 s after the write (etcd
  09:37:38, kube-apiserver 09:38:06, controller-manager 09:38:12 after one
  crash), but the kubelet published etcd's mirror pod only at 09:39:18, so
  `_tuned_and_ready` waited for it. On a throwaway profile, two rounds each:
  waiting as before 113 and 100 s (etcd last both times); restarting the
  kubelet right after the write 30 and 33 s. `start_node` now writes the
  static pods, the drop-ins and the kubelet's resolvConf first, restarts the
  changed services once (the kubelet whenever a static pod or its config
  changed), then waits for the control plane. `tune_node_services` and
  `isolate_pod_dns` only write and report what changed;
  `restart_node_services` and `wait_for_control_plane` are new.

Expected on a fresh provision: about 90 s less for Cilium (more on a slow
quay.io day) and about 70 s less for the tuning. start-cluster runs the same
`start_node`: a stopped node loads Cilium from the cache too, and its tuning
restarts the kubelet once instead of twice. The first start-cluster after
this change rolls the Cilium pods once (their image reference changes).

### start-cluster needed helm.cilium.io

The first start-cluster test of 5db06e9 (10:31) failed before `minikube
start`: every start renders the Cilium manifest, and `helm template --repo
https://helm.cilium.io` got "dial tcp 185.199.109.153:443: connect: no route
to host" from the laptop's wifi. That one attempt took 90 s, past
`process.fetch`'s 60 s window, so it was not retried. Now `cni.render`
pulls the chart once into `.cni/cilium-<version>.tgz` (through `fetch`) and
renders that file: a start needs no network for Cilium. `FETCH_TIMEOUT` is
300 s. A second start-cluster at 10:33 went through.

start-cluster after `minikube stop` (10:33:49, still before 38a26ef): 226 s,
exit 0. `minikube start` 32 s; the node logged Cilium's image "already
present on machine" (from the cache). Nothing to tune: a restarted node kept
the tuned static pods (kube-apiserver GOGC 25, GOMEMLIMIT 1200MiB) and the
kubelet's configuration, so no service restarted. Cilium ready 33 s after
the start, the apps 154 s later. The single kubelet restart pays off on
`provision-cluster` only; it awaits the next fresh provision.
`minikube cache delete` leaves `"cache": {}` in ~/.minikube/config/config.json:
harmless.

### Cilium from the minikube cache: reverted

The fourth fresh provision (11:29) failed at once: `minikube cache add`
refuses while the profile does not exist ("minikube profile is not valid:
cluster \"minikube\" does not exist"). The throwaway-profile test passed only
because the main profile existed then. A node started with
`--no-kubernetes` to load the images first keeps that setting: a later
`minikube start` with the CNI stays without Kubernetes. After `minikube
stop` the node keeps its images, so the cache never helped start-cluster
either. Removed: the cache add/delete, the host pull of the Cilium images and
`useDigest: false` (back to the chart's digests). The node pulls Cilium from
quay.io again (75 s on the third fresh provision). Kept from 5db06e9: the
single kubelet restart after the tuning.

### Fourth fresh install: the retry wrapper hid the admin user's failure

Provision 323 s (478 s this morning): `minikube start` 12 s, Cilium (still
pulled by the node) ready 42 s later, tuning plus one restart of
containerd, kubelet and journald 31 s (121 s), Gateway 23 s, cert-manager
24 s, images 186 s. `deploy --full` (11:39) failed after 1062 s: the
`ensure-podiumd-admin-user` Job completed with its first pod, but its SQL had
failed ("relation \"realm\" does not exist") and the script still printed
"Done": a command in an `until` condition runs with `set -e` turned off,
also inside a `( )` subshell, so the script's own `set -e` did nothing. With
no podiumd-admin, ensure-keycloak-operator-sa, the realm imports and every
config Job behind them timed out. `retry_in_container` now runs the script
in a shell of its own (`until sh -c "$1"`, the script as an argument), where
`set -e` holds; a unit test runs a `set -e` script through it.

### Fifth fresh install: a slow network, and images the preload list missed

Teardown 27 s (12:03). The first provision failed after 315 s: the node
could not resolve quay.io for Cilium's image ("Temporary failure in name
resolution"), and once DNS answered again the agent image took from 12:11 to
12:24 to download (the host measured 3 B/s to quay.io at one point; the node
has no IPv6 route, IPv4 works). `minikube start` also warned that
registry.k8s.io was unreachable. With Cilium running, a second
`provision-cluster` took 443 s (cert-manager 2.5 min of it, the network
again). The first `deploy --full` (12:32) failed after 1030 s, the second
(12:51) passed in 907 s: OpenInwoner's search-index init container hit
Elasticsearch before it was ready and then waited out the kubelet's 5-minute
back-off.

Cause of the slow deploys: the kubelet pulls one image at a time, and seven
images the deploy needs were never preloaded, so the node fetched them over
the slow network and every pod behind them waited (eck-operator alone 8
minutes, ZooKeeper 8 minutes, Keycloak queued behind it). `manifests.images`
read only `image:` lines that are not list items, and missed what operators
start from their resources:

- `- image: "docker.elastic.co/eck/eck-operator:3.5.0"` (a list item);
- the Prometheus operator's `--prometheus-config-reloader=...:v0.90.1`
  argument (the list had the chart's v0.81.0 only);
- SolrCloud's `repository:` + `tag:` pairs (`library/solr`, `library/busybox`,
  `pravega/zookeeper`);
- the Open Inwoner `Elasticsearch` resource, which sets only `version: 9.2.0`
  (ECK picks `docker.elastic.co/elasticsearch/elasticsearch:<version>`).

`strip_image_digests` also left the digest in a separate `tag:` field, so
Solr, busybox and ZooKeeper were referenced by digest and pulled even when
loaded by tag. Both now cover these forms. Checked against the running
cluster: every running image is in the list, except those provision installs
before it loads images (Cilium, NGINX Gateway Fabric, cert-manager) and
minikube's own Kubernetes images. Loading those as well would need the image
load to move before the Gateway and cert-manager installs; open.

After setup-tunnel, podiumd-tests' bootstrap passed and its smoke tier (run
20261027-121753) gave 176 passed, 1 skipped, 9 xfailed, 1 xpassed, 0 failed,
the same as after the third install; all 16 Prometheus targets were up.

### Edge and cert-manager images preloaded

provision-cluster now loads the images before it installs NGINX Gateway
Fabric and cert-manager, and the list includes theirs: `gateway.ngf_template`
(the chart's defaults; `ngf_values` sets no image) and
`pki.cert_manager_template` (with `cert_manager_values`, which pins the image
tag). On the fifth install cert-manager took 2.5 minutes of a slow network.
The rendered list matched the five images running in ingress-basic. Cilium
stays pulled by the node: `minikube start` applies it, and the node does not
exist before then (01a4373). Not yet measured on a fresh provision.

### Open Inwoner's search-index init retried in its container

`openinwoner-search-index` (`wait_for_db.sh`, `migrate`, `search_index
--rebuild -f`) fails while its Elasticsearch starts: once per start-cluster
(144-152 s to Ready), and on the fifth install it waited out the kubelet's
5-minute back-off. It is now in `manifests.RETRIED_CONTAINERS`;
`retry_in_container` also takes a script passed as the only arg (this chart:
`command: [/bin/bash, -c]`, script in `args`). All three steps are idempotent.
Live: deploy --full 141 s; with the Elasticsearch and Open Inwoner pods deleted
together, Open Inwoner was Ready in 55 s with no init restart, but
Elasticsearch answered before the rebuild ran, so the retry itself did not run.
The next start-cluster or fresh install shows it.

### Sixth fresh install: preloads verified

Teardown 27 s (14:44), provision-cluster 406 s, deploy --full 471 s (exit 0
at 14:59, first try). Only Cilium's two images came from the network; the
Keycloak and redis-operator "Pulling" events took 1.2-1.5 s (their pull
policy asks the registry; the layers were on the node). So 3a168a2 and
cd1678f hold. The search-index retry (7cb0c4a) did not run: Elasticsearch
was ready before the rebuild, no init restart. Why deploy took 471 s and not
the 298 s of the second install is not investigated. podiumd-tests: bootstrap
exit 0, smoke 20261027-140429 176 passed, 1 skipped, 9 xfailed, 1 xpassed,
0 failed; its f461856 (scrape targets right after a Prometheus start) and
5654674 (Keycloak serverinfo) passed on this fresh install.

### Why the sixth install's deploy took 471 s

Pod timings from the deploy start: `create-required-catalogi-job` and
`create-required-objecttypen-job` failed 6 times while Open Zaak and
Objecttypen were still being configured (`openzaak-config` done at 265 s);
the last failure was at 220 s and the Job's pod back-off put the next try at
387 s. ZAC restarts only after the catalogi Job (`deploy.ZAC_JOBS`), so ZAC
was Ready at 460 s. Both Jobs run a Python script directly, not `sh -c`, so
`retry_in_container` now wraps any command: `sh -c 'until "$@"; ...' retry
<command> <args>`, the command still in a process of its own. Both Jobs are in
`RETRIED_CONTAINERS`. Expected on a fresh install: ZAC Ready about 120 s
sooner. Live: deploy --full 172 s, all five retried containers succeeded on
their first try (the dependencies were up), so the retry itself is again
proven only by the unit test.

### Images imported without their packed layers

minikube's containerd config already has `discard_unpacked_layers = true`,
but that covers only images the kubelet pulls. `minikube image load` imports
with `ctr images import`, which keeps every layer packed in the content store
beside its unpacked snapshot: 21 GB of content next to 24 GB of snapshots on
the sixth install. `provision._load` now copies the tarball to the node
(`minikube cp`) and runs `ctr -n k8s.io images import --local
--discard-unpacked-layers --platform linux/amd64` (`--local` is required
with the flag), then deletes the tarball. Live with `alpine:3.20`: the layer
blob is gone right after the import, the config blob stays, and a pod with
`imagePullPolicy: Never` ran from it. The running node keeps its 21 GB until
the next fresh provision.

### Seventh fresh install: the node's pod limit, more retried Jobs, parallel edge installs

Teardown 37 s (15:26), provision-cluster 598 s, deploy --full 633 s (exit
0 at 15:47). Images without packed layers (aaeaa5b): content store 21 GB ->
1.1 MB, /var/lib/docker 59% -> 45%; provision was 190 s slower than the
sixth (406 s), not from the network (no pulls, no retries): open.

The deploy was slower than the sixth (471 s) because of the kubelet's limit
of 110 pods: finished and failed Job pods stay on the node, 132 pods after
the deploy. Postgres waited 63 s with `FailedScheduling: Too many pods`, as
did Keycloak, both Elasticsearch clusters, Solr, ZooKeeper and redis-ha;
everything else waits for Postgres. The limit was noted before ("Node pod
limit 110: reached during a deploy, left as is") with the rule to raise it
once it costs time; it now does. `provision.MAX_PODS` 150 is passed as
`--extra-config=kubelet.max-pods=150` (AKS sets its own limit, so no
deviation from the estates' behaviour).

Ten Jobs still left failed pods before they succeeded. Retried in their
container now (`RETRIED_CONTAINERS`): `openbao-db-schema` (psql: Postgres
"Host is unreachable"), `openbao-config` (OpenBao not ready) and
`openvtb-config` (setup_configuration failed). Not wrappable without copying
the image's entrypoint, so left to the Job back-off: `pabc-migrations`,
`pabc-seed-job` and keycloak-config-cli's `import-master-realm-job` (no
`command`).

From podiumd-infra's (kees00, QA) speedups: provision applies the Gateway
API CRDs first (`gateway.install_crds`), then installs NGINX Gateway Fabric
and cert-manager in parallel (23 and 24 s one after the other on the fourth
install). Its other speedups do not apply: minikube already polls instead of
`helm --wait` and preloads images; its Keycloak REST change concerns the
chart's kcadm.sh Jobs (podiumd-chart-26); a skip of unchanged deploys would
stop the deliberate Job reruns (Kees's call).

Image import timed under the lock with `dbeaver/cloudbeaver:24.3.0` (712 MB,
not in the chart): `minikube image load` 7 s, `minikube cp` + `ctr import`
over ssh (aaeaa5b) 4 s, `docker exec -i minikube ctr images import ... -`
from the tarball 1 s. So aaeaa5b did not make the seventh provision slower;
the 190 s were most likely the flaky wifi during the node's Cilium pull and
the helm downloads (no timestamps per step to prove it). `_load` now streams
through the docker driver's container (`provision.NODE_IMPORT`); about 3 s
less per image, 70 images. The layer blob is gone within 10 s of the import
(containerd's GC), as with the file import. `NODE_IMAGE_TARBALLS` is gone:
nothing copies tarballs into the node any more.

### Eighth fresh install: 10 minutes

Teardown 27 s (16:00), provision-cluster 230 s, deploy --full 354 s (exit 0
at 16:11): 10 min 11 s, against 21 min 8 s for the seventh and 15 min 4 s
for the sixth. Provision, with a timestamp per line: minikube start and
Cilium 16 s, tuning and restarts 54 s, image list 4 s, 70 image loads 137 s
(streamed, 1db11b2; about 480 s on the seventh), Gateway API CRDs then NGF
and cert-manager in parallel 19 s (47 s one after the other). Deploy: no
`Too many pods` (max-pods 150, 124 pods after the deploy); 5 failed pods
left: `import-master-realm-job` and `pabc-migrations` (no command to wrap),
`openbeheer-config` twice (Postgres not up yet; not seen failing before) and
a `redis-ha-label-master` CronJob run. ZAC still failed its first boot
(WFLYCTL0080) and was restarted at 16:09:41 after its Jobs. podiumd-tests:
bootstrap 5 min 5 s (8 min on the seventh), smoke 20261027-151632 176
passed, 1 skipped, 9 xfailed, 1 xpassed, 0 failed.

After the eighth install:
- `openbeheer-config` joins `RETRIED_CONTAINERS` (failed twice on port 5432).
- ZAC: its Jobs completed at 15:09:30 UTC, the restart followed at 15:09:41
  (one poll), Ready at 15:10:51. Starting ZAC only after its Jobs (replicas
  0, then 1) would save about 10 s plus the CPU of the first, failing boot:
  not worth a scale step in the deploy. Left as is.
- Provision's 54 s of start-up waits: from `minikube start` to the
  tuning restart 26 s (`cni.apply` waits for Cilium, whose image the node
  pulls), then 25 s for containerd, the kubelet and the control plane.
  The image imports need only containerd, so `start_node(while_starting)`
  now restarts the tuned services first and runs the image loads beside
  `cni.apply` and `wait_for_control_plane`; provision derives the image
  list before it starts the node. start-cluster passes nothing and only
  applies Cilium after the restart instead of before.
- The ninth install's first provision failed after 163 s: `cni.apply` ran
  right after the restart, and `kubectl apply` could not download the
  OpenAPI schema from the restarting kube-apiserver ("connection refused").
  Cilium is now applied after `wait_for_control_plane`; the image loads still
  run beside both. The 70 image loads took 136 s beside the waits.

### setup-tunnel without a password (Kees)

`podiumd-minikube setup-tunnel sudoers` builds a sudoers.d rule from
`tunnel.SERVICE_CIDR`, the node IP and the resolved `ip` path (sudoers names
commands by full path; `route_args` uses the same path), checks it with
`visudo -cf`, installs it as `/etc/sudoers.d/podiumd-minikube-tunnel` (sudo
asks once) and verifies with `sudo -n -l` that the route needs no password.
The rule allows only `ip route replace|del 10.96.0.0/12 via <node IP>`.
`deploy` now starts the tunnel when sudo needs no password for the route
(`setup_tunnel(ask=False)`), else it prints the manual step; `start-cluster`
asks only in a terminal. `require_sudo` checks the command itself with
`sudo -n -l` instead of `sudo -n true`, which a rule for one command does not
satisfy. A first README version wrote the rule with a shell redirect; when
`podiumd-minikube` was not on the PATH that produced an empty file, so the
command now installs and verifies the rule itself.
Live on Kees's laptop: `setup-tunnel sudoers` from his own user in a tmux
window (sudo asked once), the file checked as root (`-r--r----- root root`,
`visudo -c` parsed OK). Without a terminal: `sudo -n -l` allows the route,
`sudo -n true` still asks; `setup-tunnel stop` removed the route and
`setup-tunnel` added it again in 2 s; keycloak.local answered 302.

### Ninth fresh install: 9 min 22 s

Teardown 24 s, provision-cluster 181 s (images loaded beside the node's
start-up waits, 8fd62b2 + 56eb874), deploy --full 357 s. No `Too many pods`.
Failed pods: `import-master-realm-job`, `pabc-migrations` (no command to
wrap), `import-podiumd-realm-job` and `openzaak-config` once each, one
`redis-ha-label-master` CronJob run. ZAC restarted once after its Jobs.
podiumd-tests: bootstrap 5 min 9 s, smoke 20261027-154408 176 passed, 1
skipped, 9 xfailed, 1 xpassed, 0 failed.
The in-container retries ran on this install: each retried Job has one pod
and its log holds the failed attempts (lines with Traceback, `psql: error`,
`Error writing` or `ERROR:`): create-required-catalogi-job 118 (done
15:33:34 UTC, 4 s after openzaak-config), create-required-objecttypen-job
60, ensure-podiumd-admin-user 38, openbao-db-schema 13, openbao-config 12
(OIDC discovery 502 until Keycloak answered), openbeheer-config 4; Open
Inwoner's search-index init had none.

`start-cluster` after `minikube stop` (16:55), without a terminal: 183 s
(median before 188 s), exit 0. The control-plane and kubelet/containerd
tuning was intact (no restart needed), the tunnel process had survived the
stop, and keycloak.local answered 302.

### ZAC starts after its Jobs on a fresh install (Kees)

Kees asked to start ZAC only after its Jobs, which the eighth install had left
as is. When `deployment/zac` does not exist yet and the render holds one of
`ZAC_JOBS`, deploy applies ZAC with 0 replicas (`deploy.hold_zac`). The ready
wait scales it to the rendered count once those Jobs no longer run. A
redeploy applies the rendered count as before. The restart on a failed boot
stays for the other cases: a redeploy or start-cluster while Open Zaak
answers 502. The failing first boot no longer takes CPU while the other pods
start.
Live (2026-10-28, after `kubectl delete deployment zac`): `deploy --full`
177 s, exit 0. openzaak-config completed at 08:42:22 UTC, ZAC was scaled up
and its pod created at 08:42:30, Ready at 08:43:41. 0 restarts, no
`WFLYCTL0080` in its log. Not yet seen on a fresh provision.

### Tenth fresh install: 3 image imports at a time, 8 min 44 s

The control-plane tuning (54 s on the eighth install) is no longer on a
critical path: provision imports images beside its waits (8fd62b2), and
start-cluster after a reboot left the tuned static pod manifests in place
(all four started once, 7 s after the node). The image imports were the
longest leg: 136 s for 70 images, one at a time.
The rule "one at a time" came from parallel `minikube image load`s, which
lost 23 images. Imports now stream through `docker exec ... ctr images
import` (1db11b2), so 3 at a time were measured (`IMPORT_WORKERS`).
Tenth fresh install (podiumd-tests agreed), 2026-10-28 UTC: teardown 27 s,
provision-cluster 143 s (181), imports 102 s (136), no image missing after
the loads. deploy --full 354 s. Total 8 min 44 s (9 min 22 s).
The ZAC hold (102f4df) on a real fresh install: its Jobs finished
09:07:11, ZAC scaled 09:07:17, Ready 09:08:27, 0 restarts, no
`WFLYCTL0080`. Failed pods as on the ninth: import-master-realm-job,
import-podiumd-realm-job, openzaak-config, pabc-migrations, one
redis-ha-label-master run. podiumd-tests: bootstrap exit 0, smoke 20261028-091425 176 passed,
1 skipped, 9 xfailed, 1 xpassed (podiumd-chart-1), 0 failed.
kees00 (QA, podiumd-infra, same day) shows the same causes: the config Jobs
fail until the Keycloak realm is complete, create-required-catalogi gets
403 "Client identifier bestaat niet" then KeyError 'results',
create-required-objecttypen 401. ZAC failed with WFLYCTL0080 and stayed
unready until its liveness probe restarted it about 8 minutes later.

### monitoring-logging: 1.0.18 by mistake, back to the checkout

podiumd already ran the published 4.10.0 (the deployed ConfigMap said so
since the tenth install); only monitoring-logging came from the verify
checkout (1.0.19 + #481, `verify/podiumd-4.10.0-combined-4` f0548763).
Asked to deploy "the released 4.10.0", I also switched monitoring-logging
to the published 1.0.18, a step back: kube-prometheus-stack 83.0.0
(checkout 90.0.0), Alloy 1.6.2 (1.12.1), pushgateway 3.6.0 (3.8.0), no
Grafana HSTS (#481), `use_refresh_token: true`, no sidecar requests, and the
kube-controller-manager, etcd, kube-proxy and kube-scheduler scrapers on.
deploy --full 135 s (10:28 CET). podiumd-tests' full tier on it
(20261028-093009): 586 passed, 6 failed, 23 skipped, 32 xfailed, 1 xpassed
(zac-7); 4 failures passed on rerun (Loki brp-personen-mock, 3 Open Inwoner
UI), 2 reproduce: kennisartikel Objecten POST 400 (podiumd-tests
investigates) and test_begeleider_starts_a_samenwerking (flaky).
Kees: back to the checkout until 1.0.19 is published. deploy --full 123 s
(10:44 CET), ConfigMap records the checkout again. podiumd-tests records
that ConfigMap per run ("Deployed build"), so a switch shows in its reports.

### Fresh install: where the Keycloak realm wait goes

On the tenth install the config Jobs succeeded about 3.5 minutes after the
apply, on kees00 the same. Keycloak's pod survived the later deploys, so its
start could still be read (times UTC, apply 09:03:44):

- 09:03:51 keycloak-0 scheduled; 09:04:20 its sandbox and keycloak-builder
  created (29 s, with about 120 pods starting at once).
- keycloak-builder (`kc.sh build`, every start, 2 CPU) 09:04:23-09:04:49.
- Keycloak (Quarkus) started in 25 s, at 09:05:18.
- Database schema (Liquibase) 09:05:23-09:05:55, then Infinispan and the
  master realm: "Bootstrap completed in 45.9 seconds" at 09:06:03.
- Ready 09:06:12; the operator's realm imports from 09:06:15.
- Config Jobs succeeded 09:06:52-09:07:11; ZAC scaled 09:07:17, Ready
  09:08:27.

Ruled out: Keycloak's 1 CPU limit (the chart's, also in ExternalsPodiumD and
podiumd-infra): over its whole life, the start included, the cgroup
throttled it for 0.8 s in 26 periods. Postgres commits: 300 single-row
commits took 145 ms with `synchronous_commit=on`, 45 ms off, so the 32 s
of Liquibase does not wait on fsync. Left: the node's CPU contention
during the start (node CPU pressure `some avg10` 9% while idle), the
builder (26 s on every start, by podiumd's design) and the 29 s before the
pod's first container. The next fresh install samples the node's CPU
pressure and the pod phases every 5 s and keeps the Keycloak operator's
and realm Jobs' logs, to tell these apart.

### Node CPUs from the host; nginx workers from the cpuset

Kees, via podiumd-tests (handoff aad658b): the node's CPUs follow the host,
at most 8, a quarter of the host's (at least 2) left for other applications
(`provision.default_cpus`; 24 -> 8, 12 -> 8, 8 -> 6, 6 -> 4, 4 -> 2;
`MINIKUBE_CPUS` overrides). podiumd-tests' full tier took 634-648 s with 4
pytest workers and 573 s with 6, the minikube container at about 434% of its
600% and 4 more failures from contention. Applied live by `start-cluster`
(16 s, `docker update --cpus=8 --cpuset-cpus=0-7`, nproc 8). On the Ryzen AI
9 HX 370, CPUs 0-7 are 8 distinct cores (4 Zen 5 at 5.2 GHz, 4 Zen 5c at
3.3 GHz; the SMT siblings are 12-23).
Checking what sizes itself by the CPU count: 8 nginx sidecars ran 24 workers
each, although their cpuset had 6 CPUs (`nproc` 6): `worker_processes auto`
counts the host's online CPUs. 212 nginx workers on the node took 264 MiB
(PSS, about 1.2 MiB each). The nginx-unprivileged image's entrypoint sizes
the workers from the CPU limit or the cpuset when
`NGINX_ENTRYPOINT_WORKER_PROCESSES_AUTOTUNE` is set, so `CAPACITY_ENV` sets
it. After `deploy --full` (265 s, every pod restarted): 7 sidecars at 8
workers, all nginx workers 102 and 148 MiB. podiumd's api-proxy mounts a
read-only `nginx.conf` (worker_processes auto, CPU limit 500m), so the
entrypoint cannot edit it: it keeps 24 workers (about 29 MiB). Neither
reference project sets the workers; AKS nodes have fewer CPUs.

Idle CPU on the node, 5 minutes after a full tier (11:23-11:33): 616
millicores in all. containerd 106 m, kubelet 61 m, kube-apiserver 48 m; the
Celery workers 205 m together: Open Formulieren 57, Open Archiefbeheer 39,
Open Zaak 39, Open Klant 22, Open Notificaties 19, Objecten 18 m. Their
liveness probes run `celery inspect ... active` every 50 s (the charts'),
a Python start of 2.7 CPU-s (Open Formulieren) and 1.8 CPU-s (Open Zaak):
53 and 36 m, nearly all of each worker's idle CPU. 22 exec probes run 124
times a minute in all, each also costing containerd an exec.
podiumd's api-proxy: `manifests.limit_nginx_workers` sets `worker_processes
1;` (what the autotune gives for its 500m CPU limit) in ConfigMaps with
`worker_processes auto;` and annotates the pods that read them, since
podiumd's `checksum/config` is computed before the fixup and would not roll
the pod. The ConfigMap rewrite of `route_outbound` and this one share
`_replace_in_configmaps` and `_roll_readers`. Live: api-proxy 1 worker, all
nginx workers 102 -> 79. podiumd-tests on the 8-CPU node: full tier 652 s
with 4 workers (634-648 s on 6 CPUs), 519 s with 6, 498 s with 8; the
failures (2, 2, 5) are all in podiumd-tests' own tests. 57% of its workers'
time went to starting Django shells, which podiumd-tests is cutting.
The Celery liveness probes stay as the charts set them (Kees): a longer
period would deviate from the reference projects for idle CPU only.

### Redeploy and fresh-install timings (8 CPUs)

Redeploy (`deploy --full` on a running cluster, 112 s): render 6 s, storage
Job 8 s, Job deletion and CRDs 12 s, `kubectl apply` of the full manifest
21 s, Gateway, OpenBao and prune 10 s, then 52 s until the last Job:
podiumd's `keycloak-repair-client-scopes` (64 s: about 45 `kcadm.sh` JVM
starts, already C1-only with a CDS archive; the Job before it finished 14
s earlier). Its `kcadm.sh` calls are podiumd-chart-26.

Eleventh fresh install (podiumd-tests agreed), 5 imports at a time:
teardown 22 s, provision 130 s (143 with 3), imports 87 s (102), no image
missing. deploy --full 302 s (354 on 6 CPUs). Times UTC, apply 11:58:55:
keycloak-0 scheduled 11:59:02, its sandbox ready 11:59:28 (26 s),
keycloak-builder 11:59:29-11:59:53, Keycloak started in 13.5 s (25 s on 6
CPUs), Liquibase 12:00:14-12:00:44, bootstrap 38.9 s, Ready 12:00:53. Then
ensure-keycloak-operator-sa 12:01:06, import-podiumd-realm 12:01:26,
openzaak-config 12:01:38 (2 failed pods), create-required-catalogi
12:01:42, ZAC scaled 12:01:49, deploy done 12:03:12. The node's CPU
pressure (`some avg10`) stood at 74-85% from 11:59:20 to 12:00:55, the
whole Keycloak start, and fell below 25% from 12:02. Keycloak, which
everything waits for, competes with about 120 starting pods at a CPU
request of 100m (chart 500m), that is a small cgroup CPU weight.
Keycloak's CPU request back to the chart's 500m (Kees), twelfth fresh
install: Keycloak started in 7.5 s (13.5 s at 100m), keycloak-builder 14 s
(24 s), but the database schema and master realm bootstrap took 42.0 s
(38.9 s), Ready 123 s after the apply began (127 s). The Jobs ZAC waits for
finished 188 s after it (176 s), deploy --full 314 s (302 s). No gain beyond
the noise of one run each: the bootstrap is Liquibase's round trips to
Postgres, which requests 100m under the same contention (CPU pressure
70-80% from 12:24:18 to 12:25:39 UTC). 500m stays: it is the chart's value
and reserves no memory.

Postgres' CPU request 100m -> 500m, thirteenth fresh install (2026-10-28
14:28 CET, apply in parallel since 6de658a): the bootstrap took 32.4 s
(38.9 s at 100m, 42.0 s with Keycloak at 500m), but Keycloak was Ready and
the Jobs ZAC waits for had finished at the same moments as at 100m, 118 and
166 s after the first Job was created (118 and 167 s at 100m, 113 and 178 s
with Keycloak at 500m); deploy --full 294 s (302, 314), of which the
parallel apply alone saves about 17 s. CPU pressure peaked at 77% (86, 81).
No gain: reverted, Postgres keeps 100m.

### helm-charts PR 659 and PR 660 (podiumd 4.10.1), verified

Branch `verify/podiumd-4.10.1-pr659-pr660` (4d5f8def: feature/podiumd-4.10.1
93fbf7c2 with pr-659 310f819a and pr-660 22625a9f), deployed as a redeploy
over 4.10.0 on 2026-10-28 14:55 CET, with our Keycloak fixups still applied.

- PR 659 (`keycloak-repair-client-scopes` reads all client state up front):
  the Job took 19 s instead of 64-71 s, with 4 kcadm JVMs instead of about 45
  when nothing needs a change. Client scopes of all 27 clients identical
  before and after. Repair paths checked with throwaway clients and a copy of
  the Job: a client without default scopes got the 6 realm defaults and
  service_account, and lost optional offline_access (14 JVMs, 11 s); a client
  marked pending with all defaults but email got email and the marker done.
  `kcadm get --fields attributes` shows `{}` for a set attribute; read it as
  `attributes(<key>)`.
- PR 660 (Keycloak probes without initial delays): the rollout restarted
  Keycloak once (pod spec changed; Ready 22 s after creation, no restarts).
  The first attempts of the realm-import and repair Jobs failed with
  `No route to host` during that restart and their retries completed. The
  pod shows startupProbe period 5, failureThreshold 60 (ours: our
  `KEYCLOAK_PROBES` fixup overrides the PR's 66) and liveness without a delay
  (the PR's).
- Redeploy: first one 126 s (the Keycloak restart), next one 87 s (106 s on
  4.10.0); the repair Job is no longer the tail, `openinwoner-configure-kvk`
  is (51 s).
- podiumd-tests full tier on this build, 8 workers (run 20261028-140439):
  593 passed, 0 failed, 23 skipped, 30 xfailed, 2 xpassed, 474 s; the same
  counts as on 4.10.0 (run 20261028-134421, 512 s while a kees00 run shared
  the CPU).

Once 4.10.1 is released with both PRs: `speed_up_keycloak_start` probes,
`tune_kcadm` and the CPU overrides for `repairClientScopes` and
`configCliResources` get `podiumd<4.10.1` markers.

### Parallel `kubectl apply` of the full manifest

`kubectl apply` handles one object at a time: 452 objects of the --full
render took 21.4 s in a server-side dry run, 5.6 s split over 4 processes,
3.5 s over 8. `deploy` now applies in two phases, first what a pod reads at
its creation (ServiceAccounts, Secrets, ConfigMaps, RBAC, PV/PVC), then the
rest, each split round-robin over `APPLY_WORKERS` (8) processes; the output
is joined in chunk order, so the expected-error count is unchanged (a
redeploy applies cleanly, a fresh install shows the 20 immutable PV/PVC
errors, as before). Redeploy: apply 21 -> 4 s, deploy --full 112 -> 106 s.
The Jobs now all start within the same 4 s and the last one,
keycloak-repair-client-scopes, took 71 s instead of 64, so the wait grew
52 -> 63 s; one run each.

### podiumd's 200m CPU limit on its Python config Jobs: no redeploy gain

On the PR 659/660 verify build the redeploy's last Jobs were podiumd's own
Python config Jobs (openinwoner-configure-kvk 51 s, configure-clamav 46 s,
openformulieren-configure-customer-interactions 45 s). Their chart limit is
200m CPU (as ExternalsPodiumD and podiumd-infra keep it); a Django
`manage.py shell` start costs about 6 CPU-seconds: 33 s at 200m, 6.5 s at 1,
no faster at 2 (a copy of the Job's pod on an idle node). With limit 1 on all
six (kvk, both clamav, customer-interactions, create-required-catalogi and
-objecttypen) they took 18-25 s and 10-11 s, but deploy --full stayed 87 s:
the Jobs run in parallel and the deploy now waited for
zookeeper-operator-post-install-upgrade (50 s), a chart hook with a fixed
`sleep 30` that ExternalsPodiumD's `helm upgrade` waits for too. Reverted (the
user's call): a deviation from the reference values without a deploy-time
gain. Breakdown of the 87 s: 31 s render and apply, 52 s Jobs, 4 s finish.

### helm-charts PR 662, 664 and 665 on the verify build

Verify branch at e8dd4efa: feature/podiumd-4.10.1 93fbf7c2 + #659 + #660 +
#662 + #664 + #665; deploy --full 86 s. #664: OpenBao restarted and, with
minikube's static seal, came back unsealed; `X-Content-Type-Options: nosniff`
comes from the pod's 8200 listener itself, not only through the edge. #662
changes `scripts/openbao-activate.sh`, which minikube never runs (no Helm
release: helm template + kubectl apply; `openbao.py` replaces it), so its
preflight cannot be timed here. #665: the podiumd realm went 27 -> 26 clients;
the one gone is `datamigratie`, which values.yaml disables. Before #665 the
import rendered it as a disabled client; now it is not rendered, and
keycloak-config-cli deletes it (IMPORT_REMOTESTATE_ENABLED true, no
IMPORT_MANAGED_CLIENT: the default `full` removes clients it created earlier).

### Frank!Gateway and OpenBao metrics (podiumd-tests handoff 7951281)

podiumd-tests' test_metrics found no frankgateway and openbao metrics in
Prometheus. The metrics profile (`chart.METRICS_SETS`) now sets, as the
chart's values-enable-observability.yaml: `frankgateway.metrics.enabled` and
its serviceMonitor, `openbao.serverTelemetry.serviceMonitor.enabled` and the
9101 `metrics` ports on the server and its Service (the render fails without
them). Intervals are the chart defaults, the same as that file. The live
render has ServiceMonitors frankgateway-outway and podiumd-minikube-openbao;
`templates/openbao-podmonitor.yaml` renders nothing with one HA replica (no
standby). `NO_METRICS_SETS` turns off only the switches, so a deploy without
metrics sets no 9101 ports that would point at a missing listener.

### Deploying with Helm releases, as podiumd-infra: fixup inventory

Why minikube uses `helm template | kubectl apply`: the first `helm install`
(step 4) failed because Helm stores each release as a Secret holding the whole
chart, capped at 1 MiB. Measured 2026-10-28 (base64 of the gzip, the size Helm
stores): the umbrella chart (podiumd + monitoring-logging + our templates)
3,245,724 B; podiumd alone with our values and --full 769,984 B; kees00's
podiumd release 772,900 B (podiumd-infra-6b). The umbrella cannot be a
release; podiumd alone can. Without a release podiumd-tests cannot test what
needs one: `scripts/openbao-activate.sh` (helm-charts #662), hook order,
`helm get`/`helm status`, upgrade and rollback.

podiumd-infra's way (`helm_deploy.py`, `grafana.py`, `operators.py`): release
`podiumd` from the published chart with `--skip-crds`, in two passes
(Keycloak and Infinispan with `--wait`, then everything else); release
`monitoring` (monitoring-logging) in its own namespace; CRDs applied
server-side beforehand; default Secret storage, Helm 4.3; no post-renderer.
What no chart exposes is a `kubectl patch` after Helm (`_after`: ZaakBrug's
role mapping, ZAC's progressDeadlineSeconds); Helm's server-side apply does
not own those fields, so later upgrades keep them.

What each `manifests.fix_up` step becomes:

| Group | Fixups | With Helm releases |
|---|---|---|
| A: gone | `mark_release_owner`, dropping test/delete hooks, `scrape_only_from_prometheus` (monitoring in its own namespace, as kees00), `drop_duplicate_env` (a kubectl warning), server-side apply of large ConfigMaps, `keep_finished_jobs` with `_rerun_jobs` | Helm does it, or the cause is gone |
| B: chart value, to check per chart | `allow_rolling_updates`, `is_unused_zac_collector`, `route_through_nginx`, `limit_nginx_workers`, `route_outbound` | values.yaml |
| C: `kubectl patch` after Helm, as podiumd-infra | `mount_zaakbrug_role_mapping` (podiumd-infra `_patch_zaakbrug`), `tune_keycloak`, `speed_up_keycloak_start` (Keycloak resource), `tune_solr`, `ease_solr_start` (SolrCloud), `disable_service_links` | on a fresh install these pods start once without the patch, then restart |
| D: no podiumd-infra solution | `strip_image_digests`, `trust_ca`, `serve_postgres_tls`, `limit_runtimes`, `tune_kcadm`, `retry_in_container`, `fixup_merged_objecten` | must be in the manifest before anything is created (Jobs are immutable; every pod needs them from its first start): only Helm's `--post-renderer`, in Helm 4 a plugin |

Open: whether a post-renderer plugin is acceptable for group D (the user's
call); without it minikube stays on `kubectl apply`.

Jobs (the user's decision, 2026-10-28): ExternalsPodiumD's way, also for
podiumd-infra. Its pipeline (`pipelines/application.yml`, "Delete stale
one-shot Jobs") deletes the 13 fixed-name Jobs in
`upgrade.EXTERNALS_DELETED_JOBS` before every `helm upgrade`; Jobs with a
content-hash or revision suffix re-run only when their content changes. Pros:
the config Jobs restore lost configuration on every deploy, as test,
acceptance and production do. Cons: they cost 30-50 s of CPU per deploy, and
the list is kept by hand: a new fixed-name Job (now `openbeheer-config`)
fails `helm upgrade` on its immutable spec until it is added. podiumd-infra
deletes only Failed Jobs (`clear_failed_jobs`) and skips an unchanged
upgrade, so a successful Job never runs again.

Decision (the user, 2026-10-28): group D goes into a Helm post-renderer
plugin; minikube moves to Helm releases. Spike (Helm 4.3.0): a plugin is a
directory with `plugin.yaml` (`apiVersion: v1`, `type: postrenderer/v1`,
`runtime: subprocess`, `runtimeConfig.platformCommand[].command`), found
through `HELM_PLUGINS`; `--post-renderer <name>` pipes the manifest through
its command. `helm plugin install <local dir>` symlinks into the default
plugin directory and ignores `HELM_PLUGINS`, so the deploy sets
`HELM_PLUGINS` to the repository's plugin directory instead of installing.

Build order:

1. `podiumd-minikube post-render`: stdin manifest -> group D fixups ->
   stdout; the plugin directory in this repository; unit tests.
2. Releases as podiumd-infra: `podiumd` (the selected podiumd chart, values
   from `values.yaml` `podiumd:`), `monitoring` (monitoring-logging, its own
   namespace, as kees00), and this chart's own templates; CRDs server-side
   first (`crds`), `--skip-crds`.
3. Group B as values, group C as `kubectl patch` after Helm, group A removed.
4. Jobs: delete `upgrade.EXTERNALS_DELETED_JOBS` before every upgrade.
5. Two passes as podiumd-infra (Keycloak and Infinispan with `--wait`, then
   the rest); readiness gate after.
6. Fresh install, `tests/`, README, podiumd-tests full tier.

Step 1 done: `manifests.post_render` holds group D (`tune_kcadm`,
`retry_in_container`, `limit_runtimes`, `trust_ca`, `serve_postgres_tls`,
`fixup_merged_objecten`), with `strip_image_digests` in front through
`_chunks`; `fix_up` calls it last, so today's render is unchanged (compared
byte for byte, apart from a generated password). `podiumd-minikube
post-render [--ca-trust] [--objecten-merged]` runs it on stdin; plugin
`helm-plugins/podiumd-minikube` calls `bin/post-render`. Checked through
`helm template --post-renderer podiumd-minikube` with
`HELM_PLUGINS=helm-plugins`: digest stripped, CAPACITY_ENV, GOMEMLIMIT and
the CA added. A deviation from both reference environments, which run no
post-renderer: each fixup in it exists only for a minikube cause (no registry
access, the local CA and Postgres, the laptop budget, start-order races on one
node, the merged objecten shape).

Decision (the user, 2026-10-28): follow ExternalsPodiumD fully, and
podiumd-infra is asked to do the same for kees00. ExternalsPodiumD
(`pipelines/application.yml`, `pipelines/monitoring.yml`): release `podiumd`
in namespace `podiumd` (chart dimpact/podiumd, or a helm-charts branch after
`helm dependency build`), one `helm upgrade` with `--timeout 15m
--server-side=true --force-conflicts`, resetValues, no second pass, no
--wait; before it the 13 one-shot Jobs are deleted, after it
podiumd-zaakbrug is patched. Release `monitoring-logging` in namespace
`monitoring` with `--reset-values --create-namespace --timeout 10m --wait`.
So minikube: namespace `podiumd-minikube` -> `podiumd` (every
`*.podiumd-minikube.svc` address, object names without the
`podiumd-minikube-` prefix), monitoring in `monitoring`; this chart's own
templates become a third release `podiumd-minikube` in namespace `podiumd`
(Postgres, Mailpit and the mocks stand in for Azure services the apps reach
by short name).

Found while sizing the third release: with `podiumd.enabled=false` its
templates lose podiumd's chart defaults (Helm merges a subchart's defaults
into the parent only while the subchart is enabled) and three of them read
`.Subcharts.podiumd` (openklant and openarchiefbeheer create-superuser Jobs:
the image tag's AppVersion fallback; keycloak/acc-mock-realm.yaml: Keycloak's
values). The third release gets podiumd's defaults merged under `podiumd:`
in a values file, and those three read values instead of `.Subcharts`.

Refinement (the user, 2026-10-28): "exactly is too much". minikube follows
ExternalsPodiumD's releases, namespaces, Helm flags and one-shot Job list,
and keeps deviations that serve its own purposes: a low footprint (memory
first, then CPU), a very fast bootstrap and (re)deploy, debug facilities,
suitability for developers. So every current fixup stays, in the
post-renderer (group C included: patching chart-set fields after Helm would
restart Keycloak and Solr on every deploy); `.claude/memory/reference-environments.md`
records the rule.

Step 2 design (in progress):
- `releases.releases(helm_args)`: `podiumd-minikube` (this chart, namespace
  `podiumd`, `podiumd.enabled=false metrics.enabled=false`, podiumd's
  coalesced defaults from `chart.podiumd_defaults` under `podiumd:`; 341 KB
  stored), `podiumd` (charts/podiumd-*.tgz, values.yaml `podiumd:`, the
  `podiumd.` sets without prefix), `monitoring-logging` (namespace
  `monitoring`, with the metrics profile). The `--full` renders of the three
  hold the same objects as the umbrella render (names aside).
- Helm flags: ExternalsPodiumD's (`--timeout 15m --server-side=true
  --force-conflicts --reset-values`; monitoring `--timeout 10m --wait`),
  `--post-renderer podiumd-minikube` with `HELM_PLUGINS=helm-plugins`.
- Helm 4 post-renders hook manifests too (checked with a post-install Job).
- values.yaml: `*.podiumd-minikube.svc` -> `*.podiumd.svc`; NetworkPolicy
  `monitoringNamespace: monitoring` (kees00); Prometheus
  `kube-prometheus-prometheus` via `kube-prometheus-stack.fullnameOverride:
  kube-prometheus` and `crds.enabled: false`, Loki `{{ .Release.Name
  }}-loki-gateway`, `logCollectionNamespaces` podiumd and monitoring (all
  as ExternalsPodiumD dimp test monitoring.yml).
- Still to do: deploy.py flow (own release first: storage hooks are its
  pre-install hooks and podiumd's storage templates look them up; Postgres
  steps; CRDs; delete the 13 one-shot Jobs and our own Jobs; podiumd;
  monitoring-logging; zaakbrug and the rest as now), hold_zac as a
  post-renderer flag, docs carry their release's namespace for gateway
  routes (Grafana is in `monitoring`), `prune` removed (Helm deletes what
  drops out of a release), reset-namespace removes the old
  `podiumd-minikube` namespace, src/tests/README for the new names, then a
  fresh install with podiumd-tests.

Review of step 2 (independent agent, before the first live install), fixed:
- The wait list came from `helm template`: it names `.Release.Revision` Jobs
  `-1` (pabc-migrations, keycloak-repair-client-scopes are `-2`, `-3` live)
  and keeps hook Jobs Helm deletes after success
  (zookeeper-operator-post-install-upgrade); every deploy would have timed
  out. The wait, the deploy record and the chart counts now come from `helm
  get manifest` (`releases.installed`).
- storage-hooks.yaml's PV/PVC were `pre-install,pre-upgrade` hooks: Helm
  deletes a hook before re-creating it (`before-hook-creation`), which the
  PVCs' in-use protection blocks. Now plain objects of this chart's release,
  installed before podiumd's; the deploy waits for storage-permissions-fix
  again before installing podiumd.
- reset-namespace missed the Keycloak and ZooKeeper operators' ClusterRoles
  (no instance label; the old `mark_release_owner` annotation names
  podiumd-minikube), on which podiumd's first install would fail: it now
  also matches Helm's release annotation.
- monitoring-logging gets `--skip-crds` (Helm would install
  podlogs.monitoring.grafana.com, one of the 12 unused CRDs).
- OpenBao's seal key no longer goes to this chart's release; deploy refuses
  extra helm arguments it cannot route to a release (only `--set*` pairs);
  a missing monitoring-logging tarball with the metrics profile is an error.
- The openbao.local Ingress pointed at `podiumd-minikube-openbao-active`
  (`.Release.Name` of this chart): `podiumdRelease` in values.yaml.
Known, left: `openbao.bootstrap` re-runs openbao-config, now also a Helm
hook (it exits 0 without its token Secret, so twice is harmless);
`chart.merged` keeps a key Helm would delete on an explicit null (no nulls
in values.yaml).

First reset after the switch (2026-10-28 17:54 CET) hung: namespace
podiumd-minikube stayed Terminating on a RedisReplication
(redisReplicationFinalizer) and a SolrCloud (storage.finalizers.solr.apache.org),
whose operators went with the namespace. reset-namespace now does what
podiumd-infra's reset.py does (2bcd70e): per namespace, in parallel, `helm
uninstall --no-hooks` of its releases (zookeeper-operator's pre-delete hook
holds an uninstall 120 s), clear the finalizers of every object left (one
`kubectl get` over all namespaced kinds), force-delete the pods without grace,
then delete the namespace with a 120 s timeout and name what holds it.

First live install as Helm releases (2026-10-28 18:07 CET) found:
- Two templated CRDs from the kubectl-apply deploys
  (zookeeperclusters.zookeeper.pravega.io in this chart,
  podlogs.monitoring.grafana.com) kept `meta.helm.sh/release-namespace:
  podiumd-minikube`; Helm refuses to adopt them. reset-namespace now also
  deletes CRDs whose release annotation names one of our releases (Helm's
  uninstall deletes templated CRDs too). By annotation only: ECK's CRDs
  (podiumd's crds/) carry instance label podiumd and belong to no release.
- `templates/openbao/keycloak-secret.yaml` and podiumd both render Secret
  keycloak-podiumd-realm-secrets (with kubectl apply the later document won).
  podiumd's has openbao-oidc-secret with the same value since minikube runs
  the Keycloak operator: ours removed. The other overlap, storage-hooks'
  PV/PVC, is safe: podiumd's `podiumd.storagePVC` skips them by `lookup`.
- ECK's CRDs are templates (eck-operator-crds/templates/all-crds.yaml), the
  only templated ones in podiumd. Deploy pre-applies them (Helm cannot map
  KISS's Elasticsearch objects in the same install before their CRD exists),
  so they had no Helm ownership and podiumd's install refused them.
  `deploy.apply_crds` now gives the CRDs from templates
  (`Render.templated_crds`, by their `# Source: .../templates/` line) the
  podiumd release's ownership label and annotations, so Helm adopts them.
- podiumd's post-install hook Jobs (objecten-config, openzaak-config) failed
  their OIDC discovery at keycloak.local: the edge routes and CoreDNS hosts
  came after the upgrades, and Helm waits for its hooks (with kubectl apply
  the Jobs retried until the routes existed). The routes left on the cluster
  pointed at the old namespace. Deploy now applies the Gateway and CoreDNS
  hosts before the upgrades.
- NGINX Gateway Fabric kept the old target of the edge's ExternalName
  Services after `kubectl apply` changed `externalName` in place to the new
  namespace (20 upstreams still at `*.podiumd-minikube.svc`, "no live
  upstreams", 502 on every host). gateway.apply now deletes a Service whose
  live target differs before it applies, so NGF sees a new one.
- The outway answered 503 (`OPENBAO_TOKEN is not set`): `_wait_ready` wired
  it only when openbao-config was among the installed Jobs, and as a Helm
  hook it is in no release's manifest. openbao.bootstrap now says whether it
  re-ran the Job; `_wait_ready` then waits for it and wires the outway.
- tests/test_keycloak_realm.py expected no PKCE on the zac client. podiumd
  4.10's `zac.auth.enablePkce` defaults to true and sets both sides (ZAC's
  AUTH_ENABLE_PKCE and the client's S256); neither reference sets it. The
  test now checks that the client matches what ZAC sends.
Result: deploy --full exit 0 (redeploy 2 min 52 s), releases podiumd-minikube,
podiumd (namespace podiumd) and monitoring-logging (monitoring) deployed;
live suite passes except test_memory (baseline keys carry the old namespace).

Memory baseline after podiumd-tests' full run 20261028-175815 on the Helm
releases (598 passed): containers 12990 -> 13502 MiB. Most of it is
kube-apiserver 705 -> 1126 MiB working set (live heap 704 MB; was 325-540,
GOMEMLIMIT 1200MiB, 2 GC cycles a minute); 17 Helm release Secrets hold
10 MB. Cause not found yet (server-side apply's managedFields, the release
Secrets in the watch cache, or the deploy-day churn); to investigate. Open
Zaak +82, Open Inwoner +75, Solr +64 MiB; Loki -71, Grafana -40.
`helm status podiumd` 1.4-1.5 s, `helm get metadata` 0.17 s, `helm get
hooks` 0.16 s on this cluster (openbao-activate.sh preflight, helm-charts
ffe01736).

## OpenBao through podiumd's openbao-activate.sh (2026-10-28)

Kees: run the chart's scripts/openbao-activate.sh on minikube, with a local
stand-in for Azure Key Vault, instead of minikube's own init. How the
estates do it: podiumd-infra (kees00) runs that script after every deploy
(`podiumd-infra openbao-activate`, infra.yaml openbaoActivate) and writes the
outway's keys with a temporary root token from generate-root;
ExternalsPodiumD has OpenBao only on feature/ontw-dim1-podiumd-4.10.0, with
its own openbao_bootstrap.py (operator, once) and openbao_unseal.py (every
deploy), not the chart's script.

- `keyvault.py`: `az keyvault secret show|set|set-attributes` on files in
  `.openbao/keyvault/` (0600); any other az call fails, so a new call in the
  script shows. `shim_dir` puts an `az` that runs it first on the script's
  PATH.
- `openbao.activate`: placeholder item `openbao-unseal-key` when missing,
  the script from the selected chart directory or helm-charts tag
  podiumd-<version> (sparse clone; a published chart leaves scripts/ out),
  run with KUBE_CONTEXT minikube, NAMESPACE podiumd; then the outway's
  kvk_api_key with a generate-root token, revoked. Replaces `_initialise`,
  `_mint_token`, `bootstrap`, `wire_outway` and the ready-wait hook.
- The root token is no longer kept: the script revokes it. podiumd 4.9.x has
  no script: the frankgateway profile then stops with an error.
- Migration of this cluster: the recovery key went into the stand-in by
  hand, the stored init root token was revoked, `.openbao/root-token*` and
  `recovery-key*` moved to `.openbao/old/`. Run on the existing vault: all 7
  steps OK, outway keys stored.
- Fresh install after reset (2026-10-28 19:29 CET): the script initialised
  the vault, stored the recovery key in the stand-in and read it back, then
  all 7 steps OK; outway keys stored; deploy --full exit 0 in 10 min 5 s
  (kubectl-apply deploys: 8 min 44 s); live suite 37 passed. Timeline:
  podiumd's `helm upgrade` 19:30:04, waiting for its hook Jobs, until
  monitoring-logging at 19:36:41; activation and ready wait to 19:39:36.

## Faster deploys: skip unchanged releases, parallel upgrades (2026-10-28)

Fresh install 10 min 5 s (kubectl apply: 8 min 44 s), redeploy 2 min 52 s
(was 87 s). From the Job times of the fresh install: Keycloak's start is the
critical path (realm imports done after about 4 min, every hook waits on it),
then 7 post-install hooks one by one (50 s), then monitoring-logging's
`--wait` (about 1.3 min, sequential), activation about 15 s.

Kees chose two changes:
- Skip a release whose render is unchanged, as podiumd-infra's
  helmSkipUnchanged (fingerprint.py, a digest kept in a ConfigMap). Here the
  digest is of the fixed-up render plus the post-renderer flags
  (`releases.digest`): the render covers chart, values, --set and fixups, and
  is deterministic with lookups (two renders of each release compared equal).
  Stored in the deployed ConfigMap (`deployed.record`, `last_digests`). A
  release without a deployed revision is always upgraded; `deploy
  --every-release` upgrades all. As podiumd-infra, an unchanged podiumd on an
  unsealed vault skips openbao-activate.sh.
- podiumd and monitoring-logging upgrade together, after this chart's release
  (it creates the PV/PVC pairs podiumd looks up): separate namespaces, as
  ExternalsPodiumD's separate pipelines.
- podiumd-tests run 20261028-184614 (597 passed, 1 failed): the Keycloak
  operator's CRDs were the subchart's older ones. deploy.apply_crds applied
  upstream 26.8.1 first, then Helm 4's install server-side applied the
  subchart's crds/ over them (managedFields: `helm Apply` at the install).
  Upgrades leave crds/ alone, so it showed only after a fresh install. The
  podiumd and own releases now get `--skip-crds`, as monitoring-logging
  (ExternalsPodiumD and podiumd-infra run install-keycloak-operator-crds.sh
  before their deploy).
- Measured (2026-10-28 CET): redeploy #1, every release upgraded (no
  digests recorded yet), podiumd and monitoring-logging in parallel: 2 min
  41 s (was 2 min 52 s). Redeploy #2, nothing changed: all three skipped,
  no activation: 20.7 s (kubectl apply: 87 s). openbao-activate.sh by hand on
  the operational vault: 12.7 s in total; preflight helm check 0.17 s
  (`helm get metadata` + `helm get hooks`), the openbao-config Job 10.3 s.

## Keycloak start on a fresh install (2026-10-28 20:25 CET, logs captured)

Fresh deploy --full 6 min 8 s (earlier fresh install 10 min 5 s; this one
with the parallel upgrades and a quicker Keycloak, so not one cause). The
Keycloak chain, CET:
- 20:26:27 podiumd install; 20:27:16 Keycloak started (Quarkus 7.1 s). The
  earlier run's Keycloak needed 1 min 43 s to Ready: start time varies with
  the node's load at install.
- ensure-podiumd-admin-user: its SQL fails ("relation realm does not exist")
  until Keycloak has created its schema, retried every 2 s
  (retry_in_container); admin user at 20:27:53.
- ensure-keycloak-operator-sa's init container: first 10 x 5 s for an SA that
  cannot exist on a fresh install (not on the critical path), then a
  podiumd-admin login every 10 s: authenticated 20:28:04 (11 s after the
  user). SA ready 20:28:08.
- import-podiumd-realm-job: 401 at 20:28:19.566, the same millisecond as
  import-master-realm-job's 401; then 409 on realm role 'behandelaars' while
  pabc-keycloak-groups-job created roles; third attempt OK at 20:29:04. The
  Job back-off (10 s, 20 s) and the reruns cost about 55 s. Sent to
  podiumd-tests as a known-issue candidate.
- Realm podiumd ready 2 min 37 s after the install.
- Kees chose to retry the racing Jobs in their container: import-podiumd-realm-job,
  import-master-realm-job (kc-config-cli) and pabc-keycloak-groups-job join
  RETRIED_CONTAINERS (2 s instead of the Job back-off of 10 s, then 20 s). A
  name matches with its hash suffix. kc-config-cli sets no command: its
  image's ENTRYPOINT (`/bin/sh -c "exec java $JAVA_OPTS -jar
  /app/keycloak-config-cli.jar"`, from crictl inspecti) is in
  `manifests.IMAGE_ENTRYPOINTS`. On a running cluster the hash-named Jobs keep
  their name, so their changed pod template needs them deleted once before
  the next deploy (a Job's template is immutable). The race itself is
  podiumd-chart-31 (known-issues fcc2cf3).
- Live: after deleting the two hash-named Jobs once, redeploy 2 min 37 s;
  import-master-realm-job, import-podiumd-realm-job and
  pabc-keycloak-groups-job ran through the retry wrapper, succeeded, no
  failed pods; live suite 37 passed; the next redeploy skipped all three
  releases (19.2 s). The first redeploy after a fresh install also upgraded
  monitoring-logging: its render at install time differs from the next one
  (lookups find what the install created), once. The gain on a fresh install
  is not measured yet (needs a reset).

## kube-apiserver memory after the Helm switch (2026-10-28 21:00-21:50 CET)

Before: live heap 675 MB, RSS 1230 MB (GOMEMLIMIT 1200MiB), working set 1101
MiB (705 before the switch). Heap profile (`/debug/pprof/heap?debug=1`,
scaled): about 40% CRD handling (structural schemas, per-CRD OpenAPI),
20% etcd3 decode, 9% response encoding; the stored objects are only about
15 MB, the 64 CRDs 5.5 MiB of spec, none of the 12 unused monitoring CRDs.
- Restart (crictl stop, 21:01): live 347 MB, RSS 633 MB, flat for 6 min.
  The growth is accumulated, not a steady cost.
- No-change deploy: +100 MB the first time after the restart (lazily built
  caches), then flat. Three renders and `helm get manifest`: +20 MB,
  temporary. CRD re-apply (podiumd's 23 + monitoring's): no growth.
- `deploy --every-release`: +70-85 MB live each time (445 -> 516 -> 602).
  monitoring-logging and podiumd-minikube upgrades alone: no growth;
  podiumd alone: +46 then -10 MB (noisy). The day's many full upgrades
  ended near 675 MB: it looks bounded (caches), not proven.
- Mistake while measuring: one upgrade of monitoring-logging ran without the
  post-renderer; repaired with `deploy --every-release` (its digest still
  matched, so a plain deploy would have skipped it).
- Option 2 (Kees): heap profiles before and after one podiumd upgrade
  (22:07-22:10 CET): live 577 -> 634 MB. The diff (scaled, by stack) spreads
  over response encoding (+14), watch decoding (+10, +7) and the CRD OpenAPI
  v3 builder (+29 in several small stacks). No CRD's resourceVersion changed
  during the upgrade, so not CRD churn; at a 1 MiB sampling rate those small
  stacks are within the noise. podiumd's release history: 9 revisions,
  8.6 MB of release Secrets (Helm keeps 10). Conclusion: no single structure
  found; the growth is spread over kube-apiserver's own caches and buffers
  and levels off (347 after a restart, 600-680 after a day of upgrades).
  Left as is; test_memory.py and the GOMEMLIMIT of 1200MiB bound it.
- reset-namespace (22:18 CET) left namespace podiumd Terminating on a
  RedisReplication and a SolrCloud: their deletionTimestamp was the
  namespace delete, after clear_finalizers had run, and their operators,
  still terminating, had put the finalizers back. `_empty` now deletes the
  namespace without waiting and clears finalizers on every 5 s poll until it
  is gone (120 s).
- helm-charts #666 (ccbcd2f3, podiumd.retryCommand around the realm imports,
  repair-client-scopes and create-required-*, pabc-keycloak-groups-job
  skipped when the import creates the roles) tested on a fresh install
  (22:26 CET, verify branch verify/podiumd-4.10.1-pr659-pr660-pr666): deploy
  --full 6 min 8 s, 0 failed pods in every Keycloak and create-required Job,
  import-master 1 in-container retry (401), realm ready about 2 min 30 s
  after the install. retry_in_container now leaves a command alone that
  already retries itself (`until "$@"`), so podiumd's own retry is not wrapped
  twice; ours stays for podiumd without #666.

## helm-charts #660 verified (2026-10-29 19:15-19:50 CET)

For podiumd-tests: #660 (9b82acea) drops the keycloak-builder init container
and the keycloak-build-data volume, and sets `startOptimized: false`
(podiumd-chart-36). Checkout `helm-charts-podiumd-4.10.1-pr660`.

- Fresh install, `--full`: keycloak-0 (26.8.1, no init containers) took
  64 s from container start to Ready. The kc.sh build at start took 22 s,
  with Quarkus augmentation 16.3 s at the chart's 1 CPU limit. The empty
  database's schema init kept /health/ready down until 56 s.
- Upgrade 4.9.4 (26.7.3) to #660 (26.8.1): keycloak-update-job failed.
  The operator builds its `actual` container from the deployed pod template:
  26.7.3 with `--optimized` and keycloak-build-data (emptyDir, no builder)
  mounted over `/opt/keycloak/lib/quarkus`. That gave
  `NoSuchFileException: .../quarkus-application.dat`, as podiumd-chart-36.
  The operator recreated Keycloak (40 s to Ready) and left
  `RecreateUpdateUsed` "Unexpected update-compatibility command exit code
  (1)" on the CR. So #660 fixes only the version changes after it is
  installed. Evidence is in `infonl/pr660-upgrade-evidence/`.
- Found on the way, ours: deploy of podiumd 4.9.4 failed in the
  every-profile render (templates/openvtb, no openvtb subchart in 4.9.4).
  `chart.full_profile_sets` leaves openvtb out then (5c57ba6).
- Found on the way, ours, open: an upgrade 4.9.4 to 4.10 stops on Ingress
  `objecttypen`. Release podiumd (4.9.4's objecttypen subchart) owns it,
  and podiumd-minikube, upgraded first, renders it in the merged shape
  (`templates/objecten/ingress-objecttypen-alias.yaml`). Worked around by
  deleting the Ingress by hand. Fixed 2026-11-02 (b05d953): before this
  chart's release upgrades, deploy deletes each object it renders that
  release podiumd installed and podiumd's new render drops
  (`deploy.taken_over`); Helm does not adopt another release's object.
  The "Kind/name" key, built in three places, is now `manifests.key_of`.
  Not yet run live on a 4.9.4 to 4.10 upgrade.
- 4.9.4 with `--full`: frankgateway needs podiumd 4.10's
  openbao-activate.sh, so its seed hook failed. That marked the upgraded
  release podiumd `failed`.
- After #660 installed (podiumd-tests' follow-up, 20:05-20:17 CET): fresh
  install of #660 with `--set podiumd.keycloak.image.tag=26.7.3` (podiumd's
  values need the `podiumd.` prefix, `releases._split`), then a deploy
  without it (26.8.1). Both keycloak-update-job containers ran without
  `--optimized` and without build-data mounts. `actual` (26.7.3,
  `update-compatibility metadata`) exited 0. `desired` (26.8.1, `check`,
  kc.sh build first, augmentation 7.4 s) exited 3: "Rolling Update is not
  available. 'feature-compatibility.login-failures' is incompatible". The
  Job shows Failed (exit 3 is non-zero). The operator read that as a
  recreate: `RecreateUpdateUsed` "Incompatible changes detected", Keycloak
  26.8.1 Ready 25 s after its container start. So #660 fixes
  podiumd-chart-36 for version changes once it is installed.

## Upgrade 4.9.4 to 4.10 without manual steps (2026-11-02)

Three live runs of 4.9.4 `--full` followed by helm-charts #660 (9b82acea)
`--full`. Each found something; the third upgraded in 5 min with deploy
exit 0.

- Run 1 (b05d953 only): the Ingress `objecttypen` was deleted before this
  chart's release took it over, but podiumd's upgrade deleted it again: its
  old manifest still lists it. cf6a2a7 upgrades this chart's release once
  more after podiumd's, also when podiumd's fails (the next deploy no longer
  sees the object as moved, and this release's digest is unchanged).
- Run 1, objecten: Open Object 4.3.0 refused to start, "Upgrading from 3.6.2
  to 4.3.0 is not possible": the objecttypes were not imported. 97083d1:
  `objecten.import_objecttypes` runs podiumd-infra's import snippet in
  objecten and podiumd's `scripts/migrate-objecttypen-tokens.sh --apply`
  when podiumd's upgrade drops Deployment objecttypen, as the chart's
  4.9.5-to-4.10.0 upgrade guide and podiumd-infra do.
- Run 1, frankgateway etcd: "open /etcd-data/member/.touch: permission
  denied". 4.10 runs etcd as uid 1001 with fsGroup 1001 (OnRootMismatch);
  4.9 ran it as root, and minikube's hostPath volumes ignore fsGroup. The
  guide names a one-off `chown -R 1001:1001` for such storage. 97083d1:
  `volumes.apply_fs_groups` gives the existing hostPath volumes of each pod
  template with an fsGroup that group (chgrp, g+rwX, setgid directories)
  before the upgrade, only when the volume root's group differs: what the
  kubelet does on Azure disks. Deviation from the estates: minikube only.
- Run 2: the import got 401 from https://objecttypen.local/api/v2/.
  `gateway.apply` had already routed that host to objecten (the new
  render's routes), so objecten asked itself. 224ec86 runs the import
  before `gateway.apply`.
- Run 3 (10:21-10:33 CET): import `OK`; the token script reported
  objecten-wins 5, skipped 1 (minikube's values give the clients objecten's
  tokens already); `check_for_external_objecttypes` OK on Open Object 4.3.0;
  12 volumes got their fsGroup, frankgateway-etcd-0 Running; release podiumd
  revision 2 deployed; Ingress `objecttypen` owned by podiumd-minikube.
  keycloak-update-job failed in `actual` (exit 1, podiumd-chart-36, fixed by
  #660 only after it is installed); RecreateUpdateUsed "Unexpected
  update-compatibility command exit code (1)", Keycloak Ready after the
  recreate. First attempts of frankgateway-outway-seed (etcd starting),
  keycloak-repair-client-scopes (Keycloak restarting) and the zac-sig-del
  CronJob failed and their retries succeeded.

## podiumd 4.10.1 branch (2026-11-02)

Kees: test helm-charts `feature/podiumd-4.10.1`; fetch it before each use,
PRs keep landing. Worktree `dimpact-samenwerking/helm-charts-podiumd-4.10.1`
(local branch podiumd-4.10.1-test); monitoring-logging stays 1.0.19
(4.10.0-verify; the branch has 1.0.18).

- bb2a68e2 (with #660), fresh `--full` 10:35-10:43 CET: every Job
  Complete, Keycloak 26.8.1 without init containers. podiumd-tests: full
  tier 598 passed, 0 failed, 7m25s.
- cc440fde (adds #662 faster openbao-activate.sh, #663 docs, #664 OpenBao
  nosniff), fresh `--full` 10:56-11:05 CET: openbao-activate.sh from start
  to the outway's keys stored 16 s (11:03:21-11:03:37);
  https://openbao.local answers `x-content-type-options: nosniff`.
  openzaak-config needed 4 failed attempts before it completed (2 on the
  earlier installs), the known startup race.
  podiumd-tests full tier on cc440fde: 598 passed, 0 failed, 7m29s; new
  XPASS test_security_headers[openbao] (podiumd-chart-23, fixed by #664).
- The branch was rebased onto a newer main (docs #671, #607, #676);
  cc440fde is now 7ad8bc3a. 19c17367 (adds #665 realm clients only for
  installed components, #666 configuration Jobs retry in the container),
  fresh `--full` 11:54-12:03 CET: one failed Job pod in the whole install
  (openzaak-config, once; 4 on cc440fde). #665 on render: default profile 11
  realm clients (still `monitoring`, although monitoring-logging is a
  separate release), `--full` 23. podiumd-tests full tier 598 passed, 0
  failed, 7m42s, as on 7ad8bc3a.
- Keycloak client `monitoring` without monitoring-logging (Kees: not
  intended). podiumd's chart cannot see the separate release; helm-charts
  #679 (open) renders a client only when its flag is not false and its
  oidcUrl is set. Ours: `keycloak.config.clients.monitoring.enabled: false`
  in values.yaml, true in `chart.METRICS_SETS` (works on every podiumd
  version, unlike dropping the oidcUrl, which fails the render before #679).
  Render on 4.10.1: default profile without the client, metrics with it.
- helm-charts #681 (14a74814, podiumd-chart-28 redis-ha replicas), fresh
  `--full` with redis-ha 3 from the start, 14:49-14:57 CET: podiumd-tests
  saw errorstat_READONLY 4 on redis-ha-1 (startup only), no app
  connections on replicas; full tier 598 passed, 0 failed.
- helm-charts #682 (826736c0, podiumd-chart-30): our deploy's hold_zac
  hides the case on a fresh install (the new
  zac-restart-after-openzaak-config Job logs "nothing to do"). Rerun with
  hold_zac and zac_boot_failed overridden in-process, 15:18-15:25 CET: ZAC
  started 15:20:58, WFLYCTL0080; openzaak-config done 15:23:21; the Job
  restarted deployment/zac; new pod Ready 15:24:38, 77 s later, no liveness
  kill. Once podiumd with #682 is the oldest deployed, hold_zac and
  restart_zac go (deploy.py's zac-8/podiumd-chart-30 note).
- helm-charts #684 (kiss-2): KISS's logboek token (the Objecten item
  `contact`) gets read_only on the Activiteitenlog 2eb81bd1. Its script
  skips our values.yaml silently: kiss.enabled is false there (--full sets
  it); with KISS on it adds exactly the 2 lines now in values.yaml. #684
  changes no templates.
- 4.10.1 RC (local merge a3a12212: c941e189 with #673, #674, #683, #686 +
  #684 2c881c46 + #681 + #682), fresh `--full`, redis-ha 1, hold_zac off,
  15:52-15:58 CET: zac-restart-after-openzaak-config restarted ZAC, Ready
  67 s after openzaak-config. Job retries: openzaak-config 3,
  pabc-seed-job 1 (duplicate key on pg_type_typname_nsp_index, new),
  redis-ha-label-master's first run. podiumd-tests: full tier 596 passed,
  3 failed: test_kiss_reads_itas_logboek a strict XPASS (#684 works), two
  UI flakes (Open Archiefbeheer login, Open Inwoner document) that pass
  on rerun.
- The local merge resolved a docs conflict with `--ours`; rerere (one
  rr-cache for all helm-charts worktrees) probably replayed it into
  podiumd-f6's rebases of #679/#681/#682, dropping a doc section.
  helm-charts now has rerere.enabled false.
- RC2 (local merge 30c49de8: 81a99d22 with #685 + #678, #679, #681,
  #682, #684 at their rebased heads; the docs conflicts of #681/#682 kept
  both sections, rerere off), fresh `--full` 16:34-16:40 CET: tree
  993cc5c3, identical to podiumd-infra's test/podiumd-4.10.1-rc2
  (12722299) on kees00. ZAC Ready 81 s after openzaak-config through the
  restart Job; retries: openzaak-config 2, redis-ha-label-master's first
  run. podiumd-tests: full tier 598 passed, 1 failed (the strict XPASS of
  test_kiss_reads_itas_logboek, #684), no flakes.
- Footprint check after the RC2 day (16:01 UTC): node 15.8 GiB of 17,
  containers 13.1 GiB, no container above its tolerance. Measured, no
  saving: containerd 118 MiB itself (its cgroup's 549 MiB is 82 shims of
  about 5 MiB); Keycloak heap committed 150 MiB of -Xmx512m, Solr 185 of
  512m (tenured 94% used). kube-apiserver live heap 687 MiB vs 325 after
  its last restart; object counts small (1074 events, 121 pods), cause not
  found. Of the node's kernel memory about 1.75 GiB is reclaimable slab
  (dentries/inodes after 7 installs), which docker stats counts:
  show-cluster-status now prints it under the Node line
  (status.reclaimable_kernel_mib). Not freed on a timer: drop_caches is
  host-wide; memory.reclaim on the container would only move the number.
- kube-apiserver heap profile (`kubectl get --raw /debug/pprof/heap`, read
  with `go tool pprof` in a golang:1.24 container), 17:09 CET, 627 MB in
  use: per-CRD serving info 74 MB, aggregated OpenAPI v2 58 MB, CRD
  OpenAPI v3 43 MB, etcd watch decoding 122 MB, Helm release Secrets
  19 MB, watch cache 10 MB. 64 CRDs (6.0 MiB JSON); 43 without objects
  (2.8 MiB: Redis cluster/sentinel/standalone, solrprometheusexporters,
  Cilium policies, Gateway TLS/GRPC routes, cert-manager issuers and
  challenges, keycloakrealmimports, 11 ECK kinds). Not filtered: about
  70-90 MiB at 24 MiB heap per MiB CRD JSON, and several operators fail
  without the kinds they watch. What grows after a restart (325 -> 687 MiB
  live): a second profile diffed with `pprof -base`.
- Second kube-apiserver heap profile, 20:22 CET, after three podiumd-tests
  full tiers (17:52, 18:30, 19:30 CET; 597/1 flake, 598/0, 598/0) and no
  deploy: 561 MB in use (627 at 17:09). `pprof -base`: -63 MB, all in
  request handling at the first sample (list responses being encoded
  -42 MB, gzip writers -17 MB); no function grew by more than 1 MB.
  go_memstats_heap_alloc_bytes 669 MB. So the heap does not grow under
  test traffic and shows no leak; the 325 -> 687 MiB after a restart
  more likely comes with the deploys (not measured: it would need a
  profile before and after one install). No change.
- kube-apiserver heap before and after deploys, 2026-11-03 (host reboot,
  `start-cluster` 09:20 CET, RC2 30c49de8 unchanged): profile A 09:35 CET
  (10 minutes after the restart, no deploy), then `deploy --full
  --every-release` 09:35-09:38, profile B 09:48, a second identical
  upgrade 09:51, profile C 10:01. pprof in use 365 -> 505 -> 531 MB
  (go_memstats_heap_alloc_bytes 415 -> 574 -> 664 MB). Growth by call path
  (`pprof -traces -base`):
  - A -> B +141 MB: 99 MB the aggregated OpenAPI v2 spec
    (kube-aggregator's Downloader and cached.listMerger, built from a
    request's ServeHTTP). kube-apiserver builds the merged v2 spec only
    when a client first asks for /openapi/v2 and keeps it (LastSuccess); no
    CRD changed (apiextensions_openapi_v2_regeneration_count 0 for every
    CRD). B -> C: +0.5 MB, so it is paid once per kube-apiserver start, at
    the first deploy.
  - Helm release Secrets: +17 MB of decoded Secrets per upgrade (etcd
    watch decode and the update requests). Each upgrade of the three
    releases adds revisions of 989 + 444 + 430 KiB (base64); Helm keeps 10
    per release (default `--history-max`; ExternalsPodiumD's pipelines set
    none), so this levels off after about 10 upgrades at roughly 170 MB
    above a fresh install.
  So the 325 -> 687 MiB after a restart is the OpenAPI v2 spec plus the
  Helm history, not a leak. Not changed: `--history-max` below 10 would be
  a deviation from ExternalsPodiumD (about 120-140 MB saved at 2-3); the
  OpenAPI v2 spec cannot be dropped while a client asks for it.
- `--history-max 2` on the three releases (f581886, Kees' call): a
  deviation from ExternalsPodiumD (Helm's default 10) for kube-apiserver
  memory, one rollback still possible. Live 10:40 CET: `deploy --full
  --every-release` pruned each release to revisions v3 and v4.
- helm-charts #690 (9932a339, the KISS crawler hook's NetworkPolicy peer)
  for podiumd-tests, 14:20-14:27 CET: (a) without a KISS website the
  podiumd-elasticsearch policy has the `batch.kubernetes.io/job-name:
  contact-crawler-index-template` peer; (b) with one website the hook's only
  pod logged `{"acknowledged":true}` (reached Elasticsearch on 9200). Smoke
  green after both. Our values already had phase 1 NetworkPolicies on.
  Meanwhile feature/podiumd-4.10.1 merged #679, #681, #682, #684 (f8f3a0b7):
  its chart equals RC2 30c49de8.
- KISS website as ExternalsPodiumD's dimp ontw and test (sourceName
  "Website", https://www.dimpact.nl, "0 7 * * 1-5"), Kees' request through
  podiumd-tests, which crawls it in an e2e test. kiss-chart 3.2.0's
  crawler-index-template Job is a pre-install,pre-upgrade hook that PUTs to
  kiss-es-http: on a fresh install Elasticsearch does not exist yet, so the
  install fails (podiumd-infra kees00 adds the website only after the first
  install). An upgrade works. Known issue kiss-3 (podiumd-known-issues
  0947286); podiumd-20 documents the workaround in helm-charts' install docs.
- 4.9.6 -> 4.10.1 side-path guide (helm-charts #694, b032712e) for
  podiumd-tests, 2026-11-03. Fresh published 4.9.6 `--full` without the
  KISS website (kiss-3), 14:49-14:59 CET; Frank!Gateway and OpenBao off on
  4.9.6 (no openbao-activate.sh before 4.10.0). Guide steps A1-A3, C1, C4,
  C5, C8, D1-D3 run by hand as an estate would, then `deploy --full`
  15:08-15:25 with the IN-2784 permission in objecten's data
  (`--set-file`). Findings sent to podiumd-tests for podiumd-20:
  install-redis-operator-crds.sh not executable (mode 100644); the
  openarchiefbeheer permission script always writes the SSC placeholder
  REP_ZAC_PRODUCTAANVRAAG_UUID_REP; keycloak-update-job fails on every
  upgrade from a builder-era Keycloak (the operator's "actual" container
  runs 26.7.3 `--optimized` without the build: NoSuchFileException
  quarkus-application.dat; recreate fallback, Keycloak Ready), not in the
  guide. Our values.yaml is already 4.10.1-shaped, so
  migrate-objecten-4.1.0.py stops on it (DuplicateKeyError); on
  ExternalsPodiumD dimp test it migrates and a second run is unchanged.
  Ours, a mistake: `--set podiumd.zac.maxFileSizeMB=null` also drops the
  chart default (zac-nginx `client_max_body_size ;`); to imitate removing
  a key, set the chart default.
- Open for Kees: values.yaml lacks the IN-2784 permission (Open
  Archiefbeheer read_and_write on the productaanvraag objecttype), and
  keeps ZAC's 150 MB (ExternalsPodiumD on 4.9.1; the 4.10.1 guide removes it).
- ZAC upload size: chart default (maxFileSizeMB 500, nginx
  client_max_body_size 600M), as the 4.10.1 guide's B2 (Kees). A deviation
  from ExternalsPodiumD while it runs 4.9.1 with 150. Live since the #694
  upgrade (set there with --set).
- Open Archiefbeheer's objecten token gets read_and_write on the
  productaanvraag objecttype 11a5f7fd (IN-2784, helm-charts #673; Kees).
  #673 cannot change an environment's objecten data: it ships the migration
  script, which our values never got (only kiss-2 was applied by hand,
  0ac4f42). Live since the #694 upgrade (--set-file); the values now render
  the same data.
- One token per objecttypen client (Kees: Open Object merges objecttypen
  into objecten, so there is one token): objecttypen's tokenauth and every
  client's Objecttypen service use the client's objecten token (formulier,
  integratieteam, omc, zaak, openbeheer-token). Found on the #694 upgrade:
  OMC sent objecttypenOmcToken, which Open Object does not know, also on
  fresh 4.10.1 installs. manifests.MERGED_OBJECTTYPEN_TOKENS (rewrote Open
  Formulieren's and Open Beheer's header on the merged shape) removed: the
  values give the same token now. On 4.9.x both tables hold the same value.
- Same upgrade, filed through podiumd-tests: openbeheer-config is a
  fixed-name plain Job, never rerun by helm upgrade (Open Beheer kept the
  objecttypen token: 401); the 4.10.1 catalogi Job's new e2e zaaktype
  version (with roltype Behandelaar) leaves ZAC on the old version. Ours
  hid that on fresh installs: templates/zac's seed Job ran before the
  catalogi Job on the upgrade and does not rerun. Both Jobs rerun by hand.
- After the #694 run: OMC token fix live 16:26 CET (revision 7);
  podiumd-tests smoke 177/0, OMC 2 passed + omc-1 xfail, its new
  test_destruction_deletes_the_productaanvraag_of_the_zaak passed (ce743b2
  works). Known issues filed: podiumd-chart-37 (ZAC keeps the old e2e
  zaaktype version; keep the catalogi Job's and ZAC's logs on a repeat) and
  podiumd-chart-38 (openbeheer-config not rerun).
- The website back on #694 + tip 88e18ae9 (local merge 07cbe7a4, with
  #690): in one deploy with #690 the crawler hook met the old
  podiumd-elasticsearch policy (curl 28 to kiss-es-http:9200, the 15m
  timeout), as #690's upgrade note says. A deploy without the website, then
  one with it: `{"acknowledged":true}` 16:49 CET. So a first install and
  the deploy that brings #690 both go without the website (kiss-3).
- manifests.keep_finished_jobs removed (Kees): it dropped every Job's
  ttlSecondsAfterFinished, from the kubectl-apply era when deploy deleted
  and reran every Job itself (deploy._rerun_jobs, gone with the Helm
  releases switch f13453f). Since then fixed-name Jobs stayed forever and
  helm upgrade never reran them (openbeheer-config on the #694 run: most of
  chart-38 on minikube). The chart's 600 s TTL now applies as on the
  estates; deploy's wait counts a Job the TTL deleted as finished.

## ZAC's Solr with 3 nodes (2026-11-04)

- podiumd-tests (Kees's choice over keeping 1 node, handoff de14870):
  `podiumd.zac.solr-operator.solr.replicas: 1` removed, so the chart
  default of 3 Solr nodes applies, as ExternalsPodiumD (no value set).
  ZAC's init-solr-zac-core creates `zac` with numShards 2 and
  replicationFactor 2; on one node both replicas of a shard shared the
  node, and at 09:55 CET Solr rejected updates ("Request says it is coming
  from leader, but we are the leader", zac_shard2_replica_n6) while ZAC
  answered a zaak create with HTTP 500 msg.error.search.indexing.exception.
  That colocation caused it is podiumd-tests' reading; not reproduced here.
- Live 11:26 CET (podiumd revision 13, helm-charts 0286636c). No
  MOVEREPLICA needed: the solr-operator's scale-up balancing moved one
  replica of each shard to the new nodes (shard1 on -0 and -2, shard2 on
  -0 and -1; leaders on -0).
- Per-node heap and resources unchanged (-Xmx512m, 512Mi/768Mi). Measured
  right after: the three nodes 816 MiB together (one node 387 in the
  baseline), node 14.5 -> 15.2 GiB of the 17.0 budget. The baseline is
  refreshed after podiumd-tests' next full tier.
- Solr's Collections API needs the operator's basic auth (Secret
  zac-solr-solrcloud-basic-auth); anonymous calls get 401.

## kiss-3 in deploy: the website after the first install (2026-11-04)

- Kees chose option 1: deploy does the two steps itself. `kiss.website_hook_blocked`
  reads the rendered crawler hook (`contact-crawler-index-template`, its
  ELASTIC_BASE_URL host `kiss-es-http`) and says why it cannot reach
  Elasticsearch now: the Service does not exist (first install), or a rendered
  NetworkPolicy admits the hook's `batch.kubernetes.io/job-name` peer while
  the live one does not (the deploy that first brings helm-charts #690). Then
  deploy runs once with `--set podiumd.kiss.settings.syncJobs.website=null`
  (chart default `[]`: no hook; podiumd still renders the policy peer), and
  once more without it. podiumd-infra (kees00) does the same by hand: the
  website only after its first install.
- Checked against the real 4.10.1 --full render on the live cluster: hook
  found, not blocked (Service and peer present); with website=null the hook
  is gone and the policy peer stays. A fresh install with it is not run yet.

## Memory baseline after Solr 3 nodes (2026-11-04 11:55 CET)

- Refreshed after podiumd-tests' full tier (20261104-102646, 599/0) and its
  large-document runs (490 MiB ZAC upload, Open Formulieren 45 MB
  attachments, office converter conversions; last run 11:48). Node 16271 ->
  15770 MiB; Solr 387 -> 891 MiB (3 nodes); Loki 169 -> 231; Postgres 450 ->
  408; ZaakBrug 693 -> 647.
- Office converter kept at 89 MiB, not the 471 measured: after the large
  documents soffice.bin held about 600 MiB RSS (anon 462 MiB), which
  LibreOffice keeps until Gotenberg restarts it (after a number of
  conversions); a full tier does not reach it. Pod restarted (rollout restart, stateless)
  so test_memory.py passes; node 15.0 GiB after it.
- Fresh install 12:01-12:17 CET (Kees: 4.10.1 + all open PRs: local merge
  f8d3fc67 = feature/podiumd-4.10.1 695929e2 with #695, plus #698 7f17e0fa,
  #699 e1d4a821, #700 43742bc3; docs-only conflicts in
  4.10.0-to-4.10.1-upgrade.md and images-4.10.1.yaml, branch tip's side).
  `reset-namespace -y`, then `deploy --full`: deploy printed "Service
  kiss-es-http does not exist yet: first without the website" and installed
  without the hook. That first pass then failed on openklant-config (Admin
  OIDC step: oidc_op_discovery_endpoint "Something went wrong while
  retrieving the configuration"): keycloak-0 waited 4 min for its image pull
  behind #699's new images, Ready 12:09, the Job gave up at 12:10. Not the
  kiss change; a fresh install with cached images did not show it. So the
  automatic second pass did not run; a second `deploy --full` (not blocked:
  Service and peer live) ran the hook: Job completed in 2 s, index template
  kiss-crawler-website present. A failed first pass leaves the website off
  until the next deploy, which brings it; left as is.
- Node killed at 12:36:09 CET during a fresh #703 install: not memory. A
  PackageKit update (kvv, 12:35:51-12:36:11, /var/log/apt/history.log)
  upgraded docker-ce 29.9.2 -> 29.9.3; dockerd restarted at 12:36:09
  (process start time) and, without live-restore, killed every container
  (exit 137). Docker's `OOMKilled=true` misled: it reflects the node
  cgroup's oom_kill counter, which the office converter's pod-level OOM
  (podiumd-chart-39, before #698) had raised; the host kernel logged no
  other OOM since boot (`dmesg`, read by Kees). Docker's event log starts
  at the daemon restart. Prometheus here scrapes no container or node
  memory, and the node's journal (tmpfs) is lost with the node. Fix on the
  host: `"live-restore": true` in Docker's daemon.json.
- kiss-3 two-pass, live on the next fresh install (13:38-13:56 CET,
  8437fc15 = f8d3fc67 + helm-charts #703): deploy ran without the website,
  then "Deploying again, with KISS's website", exit 0.
- #703 (Maykin config Jobs backoffLimit 6 -> 12, podiumd-chart-31), for
  podiumd-tests: 16 of the 4.10.1 images removed from the node first;
  keycloak-0 waited 4m59.9s for its pull, Ready 13:48:36. openklant-config
  needed 7 restarts (Complete 13:53:54), more than backoffLimit 6 allows;
  openzaak-config 5 failed pods, objecten-config 3 restarts, the other
  config Jobs none. Recorded every 10 s by a scratch script (the chart's
  600 s TTL deletes finished Jobs).

## Grafana's Keycloak login (2026-11-04)

- podiumd-tests (handoff 982b129, Kees's 4.10.1 verification via podiumd-70),
  for monitoring-logging 1.0.19's #697 (relink of a recreated Keycloak
  user): grafana.ini auth.generic_oauth as ExternalsPodiumD's dim1, mayk and
  info monitoring.yml (origin aedfa87): realm podiumd, client monitoring
  (the chart's realm config, enabled by the metrics profile, secret
  keycloakMonitoringClientSecret), PKCE, monitoring_roles role mapping,
  oauth_auto_login. URLs on https://keycloak.local. Deviation: anonymous
  admin access stays (ExternalsPodiumD: off), a debug facility;
  enforce_domain stays false.
- Live 14:58 CET (monitoring-logging upgraded only): /login/generic_oauth
  redirects to keycloak.local's auth endpoint with client_id=monitoring and
  a code_challenge; Grafana trusts the local CA through SSL_CERT_FILE
  (manifests' CA trust). The login itself is podiumd-tests' test.
- podiumd-tests' test_recreated_keycloak_user_logs_in_to_the_same_grafana_user
  passed (run 20261104-135810): Keycloak login, user recreated, same Grafana
  user, role from the new token. The full login works with the CA trust.

### Upgrade to the latest 4.10.1 (227d8510)

- 2026-11-04 16:51 CET, Kees via podiumd-tests: podiumd worktree to
  origin/feature/podiumd-4.10.1 227d8510 (#699 merged after #700, #701,
  #704; branch podiumd-4.10.1-227d8510), `deploy --full`: revision 3, all
  workloads and Jobs ready at 16:54. Against 3619dde1 the render differed
  only in Open Inwoner's 2.5.0 digest (a14a626c -> 079c98ce, a rebuilt
  image) and the validations.yaml guard for a templated extraEnvVars.
- Gap found: `manifests.strip_image_digests` drops the digest, so a
  rebuilt image under the same tag changes no pod spec; with
  IfNotPresent the pods kept a14a626c. The node's tag already resolved to
  079c98ce (`crictl inspecti`), so a `rollout restart` of the 5 Open
  Inwoner Deployments sufficed (16:57). Its config Jobs ran on a14a626c.
  Not fixed in code yet: deploy does not notice a digest change behind an
  unchanged tag.
- Fixed (Kees: "digests change more often than versions"): deploy now acts
  on a digest change as on a version change. `manifests._loaded` records
  the digests it strips in pod-template annotation
  `podiumd-minikube/image-digests` (Deployments, StatefulSets, DaemonSets,
  CronJobs; Keycloak's and ECK's podTemplates, SolrCloud's podOptions;
  other resources on their metadata), so the release digest changes and
  the pods roll. Not on Jobs: fixed-name release Jobs (openklant-create-
  superuser, pabc-migrations-3, ...) stay, and their pod template is
  immutable. Before the upgrades `provision.stale_images` compares each
  pinned image with the node's digest for its tag (crictl repoDigests;
  for an image loaded from the host, which has none on the node, the
  host's RepoDigests), and `refresh_images` pulls the stale ones by digest
  on the host, tags and loads them. Live (read-only, during podiumd-tests'
  run): 49 pinned images, 0 stale, 32 matched through the host; Open
  Inwoner's old a14a626c is reported stale. The first deploy with this
  restarts every annotated workload once.
- Live 17:16 CET, `deploy --full` after podiumd-tests' full tier: 0 stale
  images; podiumd upgraded (revision 4) only for the new annotations, 56 of
  77 Deployments/StatefulSets/DaemonSets annotated (the rest pin no
  digest), Open Inwoner's with 079c98ce; monitoring-logging's render
  unchanged (it pins no digests), not upgraded. All pods ready. The one-time
  restart of everything made openzaak-config fail once and
  frankgateway-outway-seed twice (APISIX: "has no healthy etcd endpoint
  available" while its etcd restarted); both succeeded on retry.
- podiumd-tests' full tier on 227d8510 after the digest-aware deploy
  (revision 4): 619 passed, 0 failed (2026-11-04, evening).

### Open Inwoner: uWSGI threads and recycle as ExternalsPodiumD

- podiumd-tests' handoff (d5bc3a8, Kees, 2026-11-04): on kees00 Open
  Inwoner requests hung until uWSGI killed the worker ("NO MERCY"); the
  leading hypothesis is a thread deadlock under the image's 8 threads,
  which minikube's `threads: 2` and `UWSGI_MAX_REQUESTS=1000` hid.
  ExternalsPodiumD sets no uWSGI values for any app (checked); podiumd-infra
  neither for Open Inwoner (values/kees00). The image's /start.sh: 4
  processes, 8 threads, max-requests 100 (checked in the pod). Removed both
  overrides; `processes: 1` stays (laptop budget). Cost: a recycled worker's
  first request takes 2.5-6 s every 100 requests, as on the estates.
- Live 19:22 CET (revision 5): the openinwoner container's env has only
  UWSGI_PROCESSES=1, so /start.sh's defaults apply (8 threads, recycle
  every 100); all pods ready.

### uWSGI threads as ExternalsPodiumD for four more apps

- podiumd-tests' handoff (d534e86, Kees, 2026-11-04): Objecten, Open
  Notificaties, Open Formulieren (`settings.uwsgi.threads: 2`) and Open
  Archiefbeheer (`UWSGI_THREADS=2`) run their image's threads; ExternalsPodiumD
  and kees00 set none. Image defaults (/start.sh, checked in the pods):
  Objecten and Open Notificaties 4 x 4, Open Formulieren and Open
  Archiefbeheer 4 x 1. With `processes: 1` the last two would be 1 x 1;
  Kees chose 2 processes x 1 thread (same threading as the estates,
  concurrency 2) over 1 x 1 or keeping 2 threads.
- Live 19:38 CET (revision 6): Objecten and Open Notificaties `--processes 1
  --threads 4`; Open Formulieren UWSGI_PROCESSES=2 (master, http, 2
  workers), Open Archiefbeheer `--processes 2 --threads 1`. Web containers
  (2 h warm before, 2 min after): Open Formulieren 428 -> 521, Open
  Archiefbeheer 142 -> 194, Objecten 241 -> 235, Open Notificaties 196 ->
  194 MiB. Memory baseline to refresh after podiumd-tests' next full tier.

### Memory baseline after the uWSGI changes

- Refreshed after podiumd-tests' full tier (19:44-19:52 CET, revision 6,
  619 passed): Open Formulieren 432 -> 595 MiB and Open Archiefbeheer
  139 -> 219 (2 processes x 1 thread); Open Inwoner 414 -> 268 (fresh pod,
  8 threads); node 15770 -> 16200 MiB, under the 17 GiB budget.
- Office converter kept at 89 MiB (217 measured): LibreOffice holds memory
  after conversions, as at the last refresh; pod restarted (stateless).
- Loki kept at 231 MiB, so test_memory.py flags it (370 measured, pod up
  since 14:29 CET): GOGC 50 applies, heap in use 307 MiB, next GC 317, so
  about 210 MiB live (152 in use at the last check), only 223 in-memory
  chunks. Growth of live data over a day of tiers, cause not found yet;
  not taken into the baseline to keep it visible.

### Loki after a full tier: the pattern ingester, not a leak

- At 21:15 CET (85 min after the tier): working set 244 MiB, next GC at
  187 MB, so about 125 MB live (210 right after the tier): the live heap
  falls back once the tier's logs age out.
- Heap profile (`/debug/pprof/heap` through the API server's pod proxy,
  read with `go tool pprof` in `golang:1.25-alpine`): 121 MB in use, of
  which 51 MB the pattern ingester (`pkg/pattern/drain`, log patterns for
  Grafana's Logs Drilldown), 30 MB the ingester, 10 MB the log buffer, 8 MB
  the query frontend. 58 streams and 59 chunks in memory.
- The pattern ingester is on in the chart, ExternalsPodiumD and
  podiumd-infra (`pattern_ingester.enabled: true`), so it stays. Its
  patterns grow with the tier's log lines and age out, so Loki peaks right
  after a full tier: the 362 MiB measured at the 19:52 refresh is the
  post-tier value the baseline rule asks for, now in the baseline (231 ->
  362 MiB).

### podiumd 4.10.1 released, deployed from the repository

- Tag podiumd-4.10.1 (513c5fd2, 2026-11-05, #675). Chart files against the
  deployed 227d8510: only `files/frankgateway/openbao-client.lua`
  (`invalid_stale = true`, IN-3417) and the release table; the rest docs.
  podiumd-minikube was down since a host reboot; `start-cluster` brought
  revision 6 back in 4 minutes (10:00-10:04 CET, 2026-11-10).
- Bug found live: after `set-podiumd-version 4.10.1` the deploy said
  "render unchanged" for podiumd. charts/podiumd-4.10.1.tgz was still the
  package of the 227d8510 checkout (same name as the published tarball;
  sha256 26a162e3 instead of the repository's a64673c1), so
  `dependency.sync` skipped `helm dependency update`. Fixed in 04a78f4:
  `versions.select` removes the chart's tarballs when a selection changes
  from path to version. The stale tarball was removed by hand once (the
  recorded selection was already `version`).
- Revision 7 (10:10 CET): ConfigMap frankgateway-lua has `invalid_stale`.
  monitoring-logging stays the 1.0.19 checkout (the release ships 1.0.18).
- Markers (cc94021): 4.10.1 exports the same KC_OPTS in
  `podiumd.kcadmLogin` and wraps the realm imports, PABC's groups Job, the
  admin user Job and the catalogi and objecttypen Jobs in
  `podiumd.retryCommand`; `tune_kcadm` and those RETRIED_CONTAINERS entries
  are marked `podiumd<4.10.1`. The Keycloak probe and builder CPU speed-up
  has no counterpart in 4.10.1 and stays unmarked.
- podiumd-tests smoke on revision 7: 20261110-091502 (10:15 CET) 179
  passed, 0 failed, 2 skipped, 7 xfailed, 1 xpassed (Grafana HSTS,
  podiumd-chart-1: fixed in the monitoring-logging 1.0.19 checkout).
  OpenBao's security headers pass without xfail (podiumd-chart-23, fixed in
  4.10.1).

### podiumd-chart-37 reproduction for podiumd-tests (2026-11-10)

- zacSeed.enabled (0acb0ba) leaves templates/zac's seed Job out, so the
  upgrade shows what ZAC does itself. Cycle 1 (16:06-16:42 CET): fresh
  published 4.9.6 `--full` without Frank!Gateway, OpenBao (no
  openbao-activate.sh before 4.10.0) and the seed Job; the seed Job applied
  once by hand (16:30, zaaktype version c7dbdf7b), then `deploy --full` to
  4.10.1. podiumd's helm upgrade 16:34:04; create-required-catalogi-job
  created 16:34:18, published version 5979d2a5 and notified at 16:37:35,
  complete 16:37:40; new ZAC pod scheduled 16:34:23, Ready 16:38:14, old
  pod failing its probes from 16:36:50 and killed 16:38:14. podiumd-tests:
  the notification reached the OLD 4.9.6 ZAC (Open Notificaties 204), which
  copied the parameters: no reproduction in this order (known-issues
  8f6ac65).
- Cycle 2 (2026-11-03's order, the Job only after ZAC 5.9.1 is Ready):
  4.9.6 and seed done 17:06 (zaaktype version 3f71a59e); step 2 deploys
  4.10.1 with podiumd.openzaak.create_required_catalogi_job.enabled=false
  (drops the Job, its Secret and ConfigMap) and applies those three,
  rendered from the 4.10.1 release, after the rollout. Scripts and evidence
  in infonl/chart37-repro/.
- Cycle 2 run 2026-11-11 (after a host reboot, start-cluster 09:33): step 2
  09:34; podiumd upgrade 09:36:13-09:42:31 (revision 3), ZAC 5.9.1 pod
  created 09:36:30, Ready 09:39:40; deploy (two passes, KISS website) done
  09:47:50; catalogi Job applied 09:48:17, complete 09:48:29. podiumd-tests:
  Open Notificaties delivered create and partial_update of version e2cb5fab
  to ZAC 5.9.1 (204), ZAC copied the parameters: not reproduced in this
  order either. Back to normal: removed the hand-applied Job, Secret and
  ConfigMap (Helm cannot adopt them), `deploy --full` 09:49-09:53 (podiumd
  revision 5). The upgrade left keycloak-update-job in Init:Error
  (NoSuchFileException quarkus-application.dat, exit 1: podiumd-chart-36);
  Keycloak Ready.
- Found live, ours: cycle 1's deploy was still in its second pass (KISS
  website) when cycle 2's reset ran; reset-namespace deleted the namespaces
  and PVs and only then refused on the lock. Cause: 9105bf0 (WPS213 helper
  extraction) left `@lock.holding("reset-namespace")` on the first extracted
  helper, `_clear_host_paths`. Fixed 2026-11-11: the decorator is back on
  `reset_namespace`; a unit test checks it refuses before any call.
- The helm-charts worktree helm-charts-podiumd-4.10.0-verify (our
  monitoring-logging 1.0.19 checkout) was deleted again by someone (second
  time after 2026-11-04); recreated detached at 0f40c6df.
- Deploy timings from the timestamped logs: fresh 4.9.6 --full pre-steps
  2m21, podiumd helm upgrade 5m47, readiness wait 6m27; upgrade to 4.10.1
  pre-steps 2m06, helm upgrade 7m19, rest 0m51. As on kees00
  (podiumd-infra: 329 of 376 s in the helm upgrade). Phase timings in the
  deploy, as podiumd-infra 0471a55, are next (Kees's yes).
- Done 2026-11-11: `timing.timed` (a copy of podiumd-infra's) prints each
  phase's seconds; the readiness wait prints each workload and Job as it
  settles. First live run, no-change `deploy --full`: 62 s, of which render
  16 s and Postgres, edge, CoreDNS and node images 32 s.
- The 32 s, profiled per process (no-op): Postgres checks 3.3 s (25 kubectl
  calls), hosts.chart_hosts 5 s (helm template 1.6 s, fix_up 3.4 s),
  gateway.apply 18 s, of which 15 s one client-side `kubectl apply` of the
  edge's 50 objects (75 requests and the 9 MB OpenAPI v2 spec); as a
  server-side dry run 2.1 s. Every apply now goes through `kube.apply`
  (server-side, --force-conflicts; it merged four copies). Live: the first
  deploy migrated the field managers without errors; the next no-change
  deploy: pre-steps 11 s, deploy 36 s (was 62). Left: render 15 s, of
  which helm template 6 s.
- The render's 15 s, profiled: chart.podiumd_defaults 5 s (member_text
  opened and gunzipped podiumd's 3.5 MB tarball once per file, 26 times,
  and parsed with pure-Python yaml.safe_load, 12x slower than libyaml);
  manifests.images parsed every document again (2 s per render) to find
  the Elasticsearch resources. Now: the tarball is read once per process
  (cached on path and mtime), every single YAML document goes through
  objects.parse_yaml/serialize_yaml (libyaml), and images parses only
  Elasticsearch documents. The three release renders and the hosts list
  hash the same before and after. Live no-change deploy: render 9 s,
  deploy 26 s (was 36; 62 this morning). What is left is mostly helm
  template (6 s) and one parse of the render (1.5 s).
- Memory baseline refreshed 2026-11-11 11:35 CET on published 4.10.1
  --full, 5 minutes after podiumd-tests' full tier
  20261111-101457_minikube_full_26111110141a59 (708 passed, 3 failed,
  15m22s): node 16200 -> 15473 MiB, containers 14345 -> 14328 MiB. Down:
  kube-apiserver -129, Loki -58, etcd -37 MiB; up: Alloy +147 (log-file
  cache after the 15-minute tier), office converter +70, Open Formulieren
  worker +38, cert-manager webhook +35, Grafana +32 MiB.
- That tier's 3 failures (ITA afdeling forward; Open Inwoner search read
  timeout 15 s; Open Inwoner submit button click timeout 30 s) raised the
  question whether Open Inwoner's 1 uWSGI process (our capacity setting)
  changes what the tests see. A second full tier right after it, nothing
  changed (20261111-105041, 11:50-12:05 CET): 715 passed, 0 failed; all
  three passed. Kept at 1 process; revisit if they come back.
- Alloy's +147 MiB in that baseline (62 -> 209 MiB) checked, 12:1x CET
  after the second tier: memory.current 234 MiB = anon 65 + file 164
  (active_file 146) + kernel 4. The growth is the page cache of the log
  files Alloy tails (the working set counts active file pages); anon is
  as before (74 MiB in the memory-tuning table). No leak; nothing changed.
- helm-charts worktrees: the helm-charts session removed
  helm-charts-podiumd-4.10.0-verify in Kees-approved cleanups (nobody knew
  it was ours). Agreed with it (Kees: coordinate everything in helm-charts
  with its session): unreleased charts come in with `git archive <ref>
  charts/<chart>` into the gitignored .chart-sources/<chart>-<ref>/, read
  from its clone, no worktrees; fallback: it creates
  ../claude-worktree-helm-charts-minikube-<purpose> on request. Switched
  monitoring-logging to .chart-sources/monitoring-logging-0f40c6df (the
  same commit, feature/monitoring-logging-1.0.19 with #697; 1.0.19 is not
  published); all three release digests unchanged.
- Pre-upgrade leftovers (Kees: inefficient, worth doing): postgres.prepare
  checks presence and finds the pod once, reads major, owners and roles
  with one query (postgres.server, again only after a step changed
  something) and every RENAMES column with one psql script (`\if` skips a
  table an app has not migrated yet): 25 processes, 3.3 s -> 5, 0.6 s.
  hosts.chart_hosts parses only the Ingresses (no fixup changes a host;
  manifests.of_kind, which images uses for Elasticsearch too): 3.5 -> 1.7
  s, same hosts. Live no-change deploys at 14:01 ran on a host at load 44,
  so their totals (39 and 49 s) say nothing; the process counts do.

### Python checks harmonized with podiumd-tests and podiumd-infra (2026-11-10)

- flake8 with wemake-python-styleguide, bugbear B907/B042,
  class-attributes-order CCE001 (magic methods after __init__, as WPS338),
  functions-names FNE005/FNE008; ruff PL with preview rules, D401,
  ANN201/202; basedpyright strict plus reportExplicitAny (one Any, in
  objects.Doc) and seven more; coverage branch and precision 2; deptry;
  ruff target py312 (the minimum, Kees). About 400 findings fixed; the
  --full render is unchanged (only the passwords Helm generates without a
  lookup differ).
- pip-audit only warns in run_python_checks and runs weekly in its own
  workflow; run_python_checks runs every step at once (podiumd-tests
  875251e): 58 s -> 16 s on 24 cores.

### WAF in front of NGF (2026-11-11)

- podiumd-infra's design (branch feat/aag-equivalent 6146921, docs/waf.md,
  proven on kees00), ported to `waf.py`: nginx with ModSecurity v3 and CRS
  3.3 (owasp/modsecurity-crs:3.3.10-nginx-202610180210-lts), DetectionOnly,
  paranoia 1, in place of ExternalsPodiumD's Application Gateway WAF_v2.
  Always on (Kees: no switch, the default profile too). Its limits come from
  gateway.py's NGF policies; its pitfall fixes are copied (runAsUser 101,
  no gateway LABELS on its objects, ALLOWED_METHODS with PUT/PATCH/DELETE,
  audit log parts AHZ, NOFILES limit = body limit, the three exclusions on
  this cluster's hosts: zac., grafana., openinwoner.).
- The WAF's Service `waf` holds 10.96.0.200 (EDGE_SERVICE); NGF's Service
  became a ClusterIP and NGF reads the client from X-Forwarded-For trusting
  the pod CIDR (ExternalsPodiumD trusts its gateway subnet). gateway.apply
  deletes NGF's Service once while it still holds the edge IP (NGF
  recreates it); waf.apply runs after gateway.apply in deploy;
  provision-cluster preloads the image.
- Deviations: one replica; no preStop sleep or minReadySeconds (they wait
  for Azure's load balancer probes). Idle memory 21 MiB with 2 or 1 nginx
  workers (docker, measured locally), so 2 workers as podiumd-infra.
- Validated in the image first (`nginx -t`: 933 rules loaded). Switch
  2026-11-11 14:16 (gateway.install for NGF's values, then a no-change
  deploy; edge away about 10 s): zac.local 302 over http and https,
  in-cluster calls go through the WAF (CoreDNS points at it), an XSS probe
  logged 941100/941110/941160/949110 and passed. podiumd-tests switched
  access.ingress_service to ingress-basic/waf.
- Open: inway mTLS with the frankgateway profile (needs
  frankgateway.networkPolicies.enabled and ingressNamespace ingress-basic,
  the test CA and identities in keyvault.py, the 7-case check), and the
  WAF's log after podiumd-tests' full tier.
- WAF under podiumd-tests' full tier (2026-11-11 14:41-14:59 CET, 23267
  requests): the WAF's own time (`seconds` minus `upstream_seconds`, the
  latter logged for this) is p50 0 ms, p99 9 ms, max 157 ms; both nginx
  workers carry half the load and half the slow requests. All 255 requests
  over 5 s wait on the upstream: Open Inwoner 14:41-14:46 (pages and its
  static bundles 16-26 s, one uWSGI process with 8 threads while the node
  ran at 440-780% of its 800% CPU cap), ZAC 14:50-14:53. The WAF needs no
  change; its timeouts in the first tier came from upstream, not from
  ModSecurity's body inspection. Audit log: one 920340 on ZAC's WebDAV.
  The container log rotates at 10 MiB (about 20 minutes of a full tier):
  read the rotated file on the node, not `kubectl logs`.
  podiumd-tests' run 20261111-134108_minikube_full_2611111341957b: 744
  passed, 2 failed (first tier through the WAF: 8 read timeouts). One is a
  15 s ReadTimeout on Open Inwoner's document download (the upstream above);
  the other is a ZAC zaaktype version without zaakNietOntvankelijkResultaattype,
  made on podiumd-tests' side, not the WAF.
- WAF memory after the full tier (2 nginx workers): working set 52 MiB,
  memory.current 57 MiB (anon 54); request 256Mi, limit 512Mi; CPU limit 1,
  throttled 35 of 9359 periods (0.4 s). Added to tests/memory-baseline.json
  alone: the other containers stayed within the tolerance (node 15473 ->
  16169 MiB, warm caches after a second tier), so their entries stay.
- Open Inwoner's web pod has no CPU limit (request 200m) and was never
  throttled (nr_throttled 0). Its slow requests come from one uWSGI process
  (8 threads behind one GIL, at most one core of Python) while the node ran
  at its 8-CPU cap; Prometheus does not scrape cAdvisor, so its per-minute
  CPU in the tier is not recorded.

## Inway mTLS (frankgateway profile), 2026-11-11

As podiumd-infra's kees00 (branch feat/aag-equivalent: waf.py, waf_check.py,
values/kees00): ExternalsPodiumD's dim1 ontw runs the inway (a mock /hello
route, HTTPRoute to an ExternalName frankgateway-inway:9080, no client
certificates); podiumd-infra adds the Application Gateway's mTLS in its WAF.

- values.yaml: `frankgateway.instances.inway` on with kees00's route
  (`/echo/*`, openbao-consumer-auth on `frankgateway/consumers`, allow
  partner-a, upstream fg-echo:8080); `frankgateway.networkPolicies` on with
  `ingressNamespace: ingress-basic` (the chart's NW-06: only NGF's data plane
  may reach the inway, so only the edge sets the identity headers). The
  outway's policy allows its in-namespace targets (brp-personen-mock, the BAG
  mock) and 443 outside the private ranges (KvK); test_frankgateway passes.
- templates/frankgateway/ingress-inway.yaml: `inway.local` ->
  frankgateway-inway:9080; gateway.py makes the HTTPRoute as for every host.
- waf.py: a server per host of an Ingress to frankgateway-inway, with
  `ssl_verify_client on` against Secret ingress-basic/waf-client-ca and the
  identity headers (SHA-1 hex, RFC 2253 subject, SUCCESS); every other
  server removes them. No mTLS server without the inway, as podiumd-infra.
- pki.py: test client CA `.pki/client-ca.{crt,key}` (podiumd-infra keeps it
  in Key Vault `waf-client-ca-<env>`); the cluster gets the certificate only.
- `podiumd-minikube openbao-consumers`: podiumd-infra's command of the same
  name, writing name: fingerprint with a temporary root token.
- Split (test-scope.md): tests/test_waf_mtls.py covers the edge (no
  certificate 400, another CA 400, a client-CA certificate with forged
  headers reaches the inway verified); podiumd-tests owns fg-echo, the
  identities partner-a/b/c, their registration and the consumer cases (on
  kees00 podiumd-infra's waf-mtls-check --setup owns them, confirmed by
  podiumd-infra).
- Memory: one more APISIX pod (the outway's is 93 MiB), profile frankgateway.
- Live 15:50 CET: deploy --full, live suite 39 of 40 (KISS Elasticsearch
  yellow: index search-website has 1 replica on one node, not this change).
- Found on the way: `.chart-sources/` (1b298b4) was not in .helmignore, so
  the podiumd-minikube release Secret exceeded 1 MiB ("Too long: may not be
  more than 1048576 bytes") on its first upgrade since.

## Open Inwoner without --lazy-apps, 1 uWSGI process (Kees, 2026-11-11)

- Cause of the 15-26 s Open Inwoner responses and podiumd-tests' read
  timeouts under a full tier: its /start.sh runs uWSGI with --lazy-apps, so
  every recycled worker (every 100 requests, static files included: 23 an
  hour in a tier) loads the app itself, 11-20 s under load, and the single
  worker leaves nothing serving. The other Maykin apps load the app in the
  master and fork, so their recycles are free (Open Zaak 16 in 6 h). CPU was
  not the limit: the web container has no CPU limit, nr_throttled 0.
- Tried first: 2 processes (+250 MiB: lazy-apps workers share nothing);
  both reached 100 together under even load. `UWSGI_MAX_REQUESTS_DELTA` 100
  (limits 200/300): still a gap, the remaining worker hit its limit while
  the other reloaded. 1000 requests only makes the gap rarer.
- Kept: `manifests.fork_open_inwoner_workers` starts the container with
  /start.sh minus `--lazy-apps` (Kees: a deviation from prod, but the app
  then behaves as the other Django apps), 1 process, the image's 8 threads
  and recycle every 100. Upstream restored --lazy-apps on 2026-09-02 for
  Python 3.13 workers that segfaulted when forked; Open Inwoner is the only
  app on 3.13 (3.13.18; the others 3.12).
- Live: recycles under 350 requests, worst 2.3 s (first request of a fresh
  worker), container 325 MiB. podiumd-tests' full tier
  20261111-152549 (16:25-16:44 CET): 20 recycles, no segfault, no restart,
  no 500/502/timeout from Open Inwoner; slowest Open Inwoner request 10.9 s
  (OIDC callbacks and mijn-zaken status pages, which call other apps).
- The /search/ 404 in podiumd-tests' runs is not this: Open Inwoner raises
  Http404 while SiteConfiguration.search_enabled is false
  (search/views.py:49); in that tier every /search/ request answered 404
  from 15:27:57 to 15:28:20 UTC and 200 before and after, without a worker
  restart or an admin request, so something outside the web requests
  flipped the setting (handed to podiumd-tests). The `--lazy-apps` race
  reproduction (Kees's go) is moot.

## Elasticsearch: no replicas on the single node (Kees, 2026-11-11)

- KISS's and Open Inwoner's Elasticsearch were yellow: KISS's crawler
  indexes (search-website) and Open Inwoner's products and cms_pages take
  Elasticsearch's default of 1 replica, which a single node never assigns;
  ExternalsPodiumD runs 3 nodes. podiumd-tests only starts the crawler
  CronJobs, so the index settings are ours.
- `manifests.no_replicas_kiss`: the chart's pre-upgrade hook
  contact-crawler-index-template gets `number_of_replicas: 0` in its
  search-* template and a second PUT on the existing search-* indexes
  (allow_no_indices); it stops the deploy when the chart's template text
  changes. `manifests.no_replicas_open_inwoner`: the search-index init
  container PUTs a template for products and cms_pages before its
  `search_index --rebuild` (its script is the init container's command).
- Live 17:20 CET: both green.

## Edge: ExternalsPodiumD's response headers

- ExternalsPodiumD's HTTPRoutes all set Strict-Transport-Security
  max-age=31536000 and X-Content-Type-Options nosniff
  (ResponseHeaderModifier); ours did not (mailpit had neither, ZAC sent its
  nginx's max-age=15768000, Open Zaak nosniff twice). gateway.RESPONSE_HEADERS
  now on every route, as podiumd-infra's.
- The WAF's own responses (the inway's 400 without a client certificate,
  413) never reach NGF: the WAF adds the same headers when
  $upstream_status is empty, as podiumd-infra c21a612 (podiumd-tests'
  test_security_headers[inway]).
- Live: zac, mailpit, openzaak and the inway's 400 carry one copy each.
- Memory after the day's deploys: node 17531 MiB, over the 17408 budget
  right after a deploy; otel-collector 35 -> 174 MiB and OpenBao 29 ->
  101 MiB above the baseline. To re-measure settled.

## Open Zaak 2 processes, Open Inwoner 2 forked processes, --full budget 17.5 GiB (Kees, 2026-11-11)

- ZAC's read timeouts in full tiers came from Open Zaak's capacity: at
  16:36-16:38 CET ZAC made about 1000 Open Zaak calls a minute (mostly while
  handling notification callbacks from test setup and cleanup) and Open Zaak's
  response times summed 1157 s in one minute (19 requests in flight on 1
  process x 4 threads, one core of Python). Open Zaak back to podiumd's 2
  processes (our override removed). Tier 20261111-161334: ZAC read timeouts
  8 -> 1, the tier 19 -> 15 minutes.
- Open Inwoner in the same tier: a stall of about 70 s from 17:15:57 CET and a
  liveness kill. The worker reached its 100 requests while an eHerkenning
  callback hung (35 s+); uWSGI lets a recycling worker finish its running
  requests before it forks the next, so the single process accepted nothing
  ("The work of process 2724 is done", no respawn, then SIGTERM). Without
  --lazy-apps a second worker is cheap (forked from the loaded master), so 2
  processes again: right after the deploy the container used 407 MiB.
- KISS's company search timeouts (16:17-16:22 UTC): the outway waited 15 s
  on KvK's external test API (api.kvk.nl/test); 0.15 s again afterwards.
  Not ours.
- Memory, settled after the day's deploys: node 17.1 GiB, of which 1.2 GiB
  kernel caches. OpenTelemetry collector and OpenBao own memory unchanged
  (anon 34 and 30 MiB); the rest is their program text (341 MB and 182 MB
  binaries, 141 and 72 MiB mapped), now counted as active. New: the WAF
  52 MiB, the inway about 90 MiB. --full budget 17 -> 17.5 GiB
  (memory.FULL_BUDGET_MB); baseline refreshed after the next full tier.

## Memory budget without reclaimable kernel caches; Solr heap free ratios (Kees, 2026-11-11)

- The node's working set counted 1.2 GiB of reclaimable slab (dentries and
  inodes, freed under memory pressure); Open Formulieren alone held 264 MiB
  of it. `tests/test_memory.py` now checks the node without it
  (`status.budgeted_mib`); show-cluster-status prints both numbers.
- Solr's serial GC kept its peak heap committed. `GC_TUNE` adds
  `-XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30` (`manifests.SOLR_ENV`),
  as Keycloak. After podiumd-tests' full tier 20261111-171820 (14 min 48 s,
  no timeouts, nothing Solr-related among its 3 failures): the 3 nodes
  1006 -> 771 MiB, java RSS 261-294 MiB per node.
- Baseline refreshed after that tier: node 16733 MiB against the budget
  (17.5 GiB = 17920 MiB), containers 16552 MiB.

## Python bytecode cache, per-container check without kernel caches, Open Archiefbeheer's patch back (Kees, 2026-11-11)

- Open Formulieren's +218 MiB above the baseline was no leak: web 522 MiB
  anonymous (two uWSGI workers 173-186 MiB PSS, normal) plus 294 MiB
  reclaimable slab; the worker 277 + 142 MiB. The worker's slab grew about
  340 KiB a minute while idle: each liveness probe (`celery inspect active`,
  every 50 s, a fresh Python process) added about 287 KiB. The web
  container's slab did not grow idle or under 500 plain requests; it comes
  from something the full tier does.
- tests/test_memory.py's per-container check now leaves out each
  container's own slab_reclaimable too (`status._reclaimable_bytes`, one
  `grep -r` over the kubepods cgroups), as the node check does.
- The probes: the images of Open Zaak, Open Formulieren, Open Archiefbeheer
  and Open Inwoner ship 322 .pyc files for 5000-11000 site-packages modules,
  in root-owned directories, so every new Python process compiles the
  libraries again. Probe CPU per run, cold -> with a cache: Open Formulieren
  6.3 -> 1.5 s (every 50 s), Open Archiefbeheer 3.5 -> 1.3 s (every 30 s),
  Open Zaak 4.1 -> 1.4 s, Open Inwoner 1.2 -> 0.4 s; all seven worker probes
  used about 0.46 of a core, the fix saves about 0.24. Objecten, Open Klant
  and Open Notificaties ship their bytecode: no change there.
  `PYTHONPYCACHEPREFIX=/tmp/pycache` through `extraEnvVars` (the charts'
  deployment.yaml passes it to web, worker and beat); a manifests fixup
  would have pushed manifests.py over pylint's 1000 lines.
- Found on the way: our `openarchiefbeheer.extraEnvVars`, `extraVolumes`
  and `extraVolumeMounts` replaced podiumd 4.10.1's lists, so minikube ran
  without podiumd's open-archiefbeheer#1103 patch (sitecustomize.py from
  ConfigMap openarchiefbeheer-patches: process_review_response queued only
  after the commit). podiumd's values say an environment that sets these
  keys must repeat the items; they are repeated now. Open Zaak's new
  `extraEnvVars` repeats podiumd's OPENZAAK_PORT.
- Open Formulieren's slab over podiumd-tests' full tier 20261111-181056
  (19:10:56-19:22:51 CET, first tier after the bytecode cache), sampled
  every 30 s: web 28 -> 29 MiB, worker 22 -> 24 MiB. Before the cache the
  web container had 294 MiB after a day of tiers; with it the growth per
  tier is about 1 MiB, so nothing left to chase. The web container's
  anonymous memory peaked at 920 MiB at 19:21 CET (during the tier's Open
  Formulieren submissions) and was back at 494 MiB 1 minute later.
- The cache files stay inactive page cache (Open Formulieren web 190 MiB,
  the other containers 31-73 MiB): neither docker stats nor crictl's
  working set counts them.
- Baseline refreshed after that tier: node 17217 MiB against the 17920 MiB
  budget (16733 after the previous tier; reclaimable kernel caches 1.4 GiB),
  containers 15628 MiB without their kernel caches.

## ITA's and KISS's Open Zaak secrets over 32 bytes (podiumd-tests, 2026-11-11)

- podiumd-tests' new K3 test (run 20261111-181056): KISS GET
  /api/zaken/zaken answered 500, and ITA's koppel-zaak failed. The Open Zaak
  secrets of clients `ita` (9 characters) and `contact` (13) are too short
  for .NET's HS256 (IDX10720, IDX10653: over 256 bits). kees00's KISS keys
  have 32 characters. Both now over 32 bytes, in Open Zaak's
  vng_api_common_credentials and in ITA's zaakSysteem.key and KISS's
  registers[0].zaaksysteem.clientSecret, as contactAdapterSecret before.
  Live: a JWT with the new secrets gets 200 from Open Zaak's zaken API;
  the old ita secret 403 (the config Job updated the credential).
- ITA's reminder CronJob (verlopenContactverzoekHerinneringNotificatie)
  stays off: podiumd 4.10.1 sets it false (DRT-726), ExternalsPodiumD keeps
  that, podiumd-infra has it commented out on kees00 and jim00.

## The node's 484 MiB rise after the bytecode-cache deploy: page cache of gone pods (Kees, 2026-11-11)

- Node against the budget after podiumd-tests' full tier: 16733 MiB at
  18:34 CET, 17217 MiB at 19:27 CET (17215 at 19:45). Same 93 containers;
  their working sets (with their slab, as the old baseline) 16552 -> 16198
  MiB, Open Formulieren web -287. containerd 132 MiB anonymous, its 87
  shims 478 MiB, kubelet 153 MiB: in line with earlier numbers.
- The rise is outside the containers: the kubepods cgroups held 700 MiB of
  active page cache no running container owns (kubepods-burstable 476 MiB,
  kubepods-besteffort 224 MiB; all containers together 1043 MiB active).
  A file page stays charged to the cgroup that read it first; when that
  container goes away, the charge moves up to the parent and stays there,
  active while running containers keep using the page. Today's two deploys
  (19:07 replaced 16 Maykin pods, whose old copies had read all their
  site-packages sources to compile them), the config Jobs and ITA's
  CronJob put it there.
- The bytecode cache is not it: the running containers wrote those files
  and hold them as inactive cache, which the budget does not count.
- No change: clean file cache, freed under memory pressure, limited to the
  image files in use; mostly program files running containers really use,
  as OpenTelemetry's and OpenBao's binaries before, so not subtracted from
  the budget. The check stays somewhat strict after a day of deploys; a
  cluster restart resets it. Not measured: which files the 700 MiB hold and
  each deploy's share (no cgroup numbers from before 18:34).

## Dropped: transparent huge pages madvise for the JVMs (Kees, 2026-11-11)

- The laptop kernel's transparent_hugepage is `always`; GODEBUG=disablethp
  covers the Go runtimes, the JVMs and Elasticsearch still got huge pages:
  Open Inwoner Elasticsearch 460 of 529 MiB anonymous, KISS Elasticsearch
  264 of 532, ZAC 254 of 759, ZaakBrug 228 of 631, Solr about 70 of 275
  per node (after full tiers). Java has no per-process opt-out and the
  images have no prctl tool; minikube's /sys is read-only, so only the
  host can switch it.
- Experiment: Kees set the host to `madvise` (21:00 CET), Open Inwoner's
  Elasticsearch restarted at 21:04, podiumd-tests' full tier
  20261111-200741 (21:07:41-21:21:51 CET, no timeouts). After it: 488 MiB
  anonymous, 0 in huge pages (529 / 460 under `always`); working set 560
  MiB (601 before, baseline 588). KISS's Elasticsearch, still on its huge
  pages, stayed at 532 MiB: the tier itself moved nothing.
- About 40 MiB, 9% of the huge-page share; over all JVMs (about 1.4 GiB in
  huge pages) an estimated 125 MiB. Not worth a laptop-wide kernel setting
  on every cluster start. Dropped; Kees sets the host back to `always`.

## WAF client certificates in passthrough, as the Application Gateway (podiumd-infra, 2026-11-12)

- podiumd-infra's request (its PR #228, branch feat/waf-mtls-passthrough,
  Kees's go): the Application Gateway runs mTLS in passthrough mode
  (IN-3287). It asks for a client certificate, checks none, and forwards it
  in four headers; the inway decides on the fingerprint. ExternalsPodiumD's
  dim1 inway route (feature/ontw-dim1-podiumd-4.10.0-frankgateway-hello-routes)
  already calls consumer_auth without verificationHeader, so both reference
  projects agree.
- waf.py: the inway host's server has `ssl_verify_client optional_no_ca`
  and no client CA or verify depth. It sets X-Client-Cert
  ($ssl_client_escaped_cert), -Fingerprint, -Subject and -Issuer
  ($ssl_client_i_dn); every other server removes all four. No
  X-Client-Cert-Verification. The access log has client_fingerprint
  instead of client_verify. The waf-client-ca Secret, its mount and its
  share of the config hash are gone; the live Secret was deleted by hand
  after the deploy. pki.ensure_client_ca and .pki/client-ca.* are unused
  (the files stay on disk, gitignored).
- values.yaml: the inway's echo route drops verificationHeader.
- Live (deploy 10:43-10:48 CET, podiumd upgraded, 311 s):
  tests/test_waf_mtls.py: no certificate 401 client_certificate_required;
  forged headers over http removed (401 or 301); a self-signed certificate
  with a forged fingerprint 401 unknown_client_certificate (was nginx's 400
  in both cases).
- podiumd-tests' run 20261112-095001 after the deploy: its 5 inway consumer
  cases passed (registered but not allowed 403, allowed 200; its forged
  headers over http now accept 401 client_certificate_required, its
  38843a1).

## Dropped: the bytecode cache for Open Klant, Objecten and Open Notificaties (Kees, 2026-11-12)

- Open Klant's worker liveness probe (`celery inspect ... active`, every
  30 s) took a full core in a host snapshot. Measured in the container
  (CPU of the probe command, 4 runs each, host under load 40-60): without
  PYTHONPYCACHEPREFIX 1.3-2.1 s, with it 1.2-1.8 s (after the first run,
  5.7 s while it filled the cache). The ranges overlap: within the noise.
- Why: unlike Open Zaak (629 .pyc for 8023 .py), these images ship
  bytecode for their site-packages: Open Klant 6314 .pyc for 6575 .py,
  Objecten 6493/6736, Open Notificaties 6492/6685. /app/src belongs to the
  app user, so Python writes its .pyc there once. The probe's cost is
  importing Django and Celery itself, about 0.05 core for Open Klant (30 s)
  and 0.03 each for Objecten and Open Notificaties (50 s).
- No change: the cache saves nothing here, and a longer probe period would
  differ from the charts and both estates.

## The lock file: flock the hold, guarded break (podiumd-tests, 2026-11-12)

podiumd-tests db3e058 keeps an exclusive flock on `.minikube-lock` for its
whole hold and takes over a stale line only under a flock on
`.minikube-lock.guard`; its handoff (eba303e) asked the same of `lock.py`.

- `take` creates the file (O_EXCL) and flocks it under the guard; the open
  file stays in `_FLOCKED` until `release`, so `cluster-lock run` and every
  `@lock.holding` command are live holders. A hold taken with
  `cluster-lock take` ends its process, so it is not live.
- `current()` sets `Hold.live` from a non-blocking shared flock; `describe`
  adds ", running" and leaves out the stale hint for a live hold.
- `break_lock(expected, force=)` re-reads under the guard, removes only the
  hold the user confirmed, and refuses a live one without `--force`
  (before: any hold, also a running podiumd-tests run's). `release` and
  `release_held_by` compare and unlink under the guard too.
- Checked live on a private lock file: inside `cluster-lock run` the file is
  flock-ed, `status` says "running", `break --yes` refuses; free after.

## WAF memory 1536Mi, BAG self links via the api-proxy (podiumd-tests, 2026-11-12)

- WAF `limits.memory` 512Mi -> 1536Mi, as podiumd-infra #234 (merged): a
  500 MB + 1 byte ZAC upload OOMKilled the WAF. libmodsecurity 3.0.17 reads
  a body nginx buffered to a file whole into memory
  (`Transaction::requestBodyFromFile`) before `SecRequestBodyLimit`; v3 has
  no `SecRequestBodyInMemoryLimit`. Room for both workers at 500 MB; the
  request stays 256Mi, settled usage unchanged. Unit test as podiumd-infra's.
- BAG: the vendored bodies link to `bag-wiremock.local:8080`, which Open Zaak
  cannot resolve, so ZAC answered 400 to a zaak with `bagObjecten`. podiumd's
  `apiproxy.locations.bag.urlRewrite` (sub_filter of `targetUrl` to
  `internalUrl`) is on, as ExternalsPodiumD's info/ontw and icat/ontw (off
  in dim1-3, dimp, mayk; podiumd-infra does not set it); the bag-mock's nginx
  rewrites its links to `targetUrl`, as the Kadaster's point at itself.
  `manifests.route_outbound` also rewrites the api-proxy's own ConfigMap, so
  with frankgateway the links are outway URLs, like every other app's BAG
  URL. Live: `tests/test_bag_mock.py` passes on --full; Open Zaak fetches the
  link (200).
- First deploy attempt refused: the shared kubeconfig's current context was
  `podiumd-kees00-aks` (switched by another session); deployed with a
  private kubeconfig minified to context minikube.

## KISS management information key of 32+ bytes (podiumd-tests, 2026-11-12)

`kiss.settings.managementInformatie.apiKey` was the 27-character placeholder
`kissManagementInformatieKey`; KISS signs with it (HS256, at least 32 bytes),
so `/api/contactmomentendetails` answered 401 "The signature key was not
found". Now 42 characters; the reference projects set it per environment from
a secret (kees00: 48). Live: contact-web restarted with the 42-character
`MANAGEMENTINFORMATIE_API_KEY`.

- Correction (podiumd-tests' rerun, run 20261112-174626): Open Zaak refused
  `http://bag-mock:8080/...` with 400 "Voer een geldige URL in.": Django's
  URLValidator accepts no single-label host but localhost, so `http://api-proxy/`
  fails too. `internalUrl` is now `http://api-proxy.podiumd.svc.cluster.local/...`
  (as info/ontw), and the outway's `apiproxy-bag` route rewrites the links to
  `http://frankgateway-outway.podiumd.svc.cluster.local:9080/` with
  `response-rewrite` `filters`, removing `Accept-Encoding` (as kees00,
  podiumd-infra #233). route_outbound leaves the FQDN alone: with frankgateway
  the apps reach the BAG through the outway, not the api-proxy. Live: both
  paths in `tests/test_bag_mock.py` pass; the outway link passes URLValidator
  in the Open Zaak pod and answers 200.

## WAF TLS 1.2 ciphers: NCSC good/sufficient only (podiumd-tests, 2026-11-13)

The WAF had no `ssl_ciphers`, so nginx's `HIGH:!aNULL:!MD5` accepted 16 TLS
1.2 suites outside the NCSC guidelines (static RSA, CAMELLIA, ARIA).
`waf.TLS12_CIPHERS` now lists the six ECDHE suites with AES-GCM or
ChaCha20-Poly1305, with `ssl_prefer_server_ciphers on`; TLS 1.3 unchanged.
Deviation: podiumd-infra's WAF (kees00) sets no ciphers either, and the
Application Gateway's SSL policy is in no repository; this only removes
weak suites. Live: AES256-SHA, CAMELLIA256-SHA, ARIA256-GCM-SHA384 and
ECDHE-RSA-AES128-SHA fail the handshake; ECDHE-RSA-AES256-GCM-SHA384 and
TLS 1.3 connect.

## OMC: besluit, taak and bericht scenarios for podiumd-tests' zaaktype (podiumd-tests, 2026-11-13)

ExternalsPodiumD (dim1, icat) whitelists `niet-bestaande-id` for taskAssigned
and decisionMade; podiumd-infra comments the whitelist out (chart default
"*") and sets placeholder objecttype uuids. minikube now whitelists only
`ptest-bootstrap-klacht`, so real zaaktypen keep ExternalsPodiumD's
behaviour and the scenarios are testable as on podiumd-infra. Added: email
templates taskAssigned and messageBox (the Notify mock accepts any),
`decisionInfoObjectType.uuids` 320da3a6-... (informatieobjecttype
ptest-bootstrap-bijlage) and `taskObjectType.uuid` 81a4f784-... (objecttype
ptest-bootstrap-taak), both uuid5 values podiumd-tests' bootstrap creates.
`whitelist.message.allowed: false` stays as ExternalsPodiumD writes it; the
chart's `default "true"` renders "true" (omc-7), as on the estates.
OMC's Objecten token gets no permission on the taak objecttype here: the
Objecten token step fails when an objecttype does not exist yet (before
podiumd-tests' bootstrap); podiumd-tests' step grants it (update_or_create
leaves unlisted permissions alone). Live: ConfigMap `omc` holds the values.
- Follow-up (Kees's yes, via podiumd-tests): `messageObjectType.uuid`
  9ce7e670-... (objecttype ptest-bootstrap-bericht, uuid5) and `version: 1`
  (the chart defaults to 2; podiumd-tests publishes one version). OMC stores
  a besluit as a bericht object of it; podiumd-tests' step grants token "omc"
  read_and_write. Live: ConfigMap `omc` holds both.

## BAG mock: postcode and huisnummer lookup (podiumd-tests, 2026-11-14)

Open Formulieren looks addresses up with GET .../adressen?postcode=&huisnummer=;
the bag-mock answered 404 (kees00's Kadaster answers). `files/bag-mock/`
holds the answer for 1012JS 1: `_embedded.adressen` with the vendored Dam 1
body (generated from `bag-adressen-0363200003761447-body.json`); nginx maps
"$arg_postcode $arg_huisnummer" to it, other postcodes 404. The q search is
unchanged. Live: `tests/test_bag_mock.py` (3 passed); 9999XX answers 404.

## Open Zaak DB connection pooling: one comparison run (podiumd-tests, 2026-11-15)

helm-charts' `openzaak-db-connection-pooling.md` asks for verification under
load before `dbPool` is turned on. uwsgi was already the doc's 2 x 4 with
max requests 1000 (podiumd's values), so only `dbPool` differed (enabled,
min = max = 4, maxLifetime 1800, maxIdle 300), deployed uncommitted for one
podiumd-tests perf run (16 users, 5 min) and reverted after. Off
(20261115-001911) vs on (20261115-003106): 51 -> 75 requests per Open Zaak
endpoint, p95 down on every call (oz_zaken 1300 -> 760 ms, oz_zaak_create
1400 -> 830, oz_document_patch 3400 -> 2500, oz_zaken_expand 5700 -> 4600),
0 failed calls and no restarts in both, 11 -> 12-16 Postgres connections,
web RSS 520 -> 462 MiB. One run each on a laptop: a direction, not a
measurement. minikube stays on the reference values (pooling off) until the
estates turn it on.

## podiumd 4.11.0 verify deploy with #719-#722 (podiumd-tests, 2026-11-16)

podiumd-tests needs ZAC 5.12.0 for the ZAC Sprint 83 acceptance scenarios.
helm-charts-a4 merged origin/feature/podiumd-4.11.0 (a963e638) with #719
(ZAC 5.12.0), #720 (Open Zaak 1.31.1), #721 (OMC 2.4.1) and #722 (Open Klant
2.19.2) in its worktree `claude-worktree-helm-charts-minikube-4.11.0-verify`,
uncommitted (helm-charts commits only with Kees's go), so `git archive` had no
ref: `charts/podiumd` was copied as is into
`.chart-sources/podiumd-4.11.0-a963e638-pr719-722/` (diff -r identical) and
selected with set-podiumd-version; monitoring-logging unchanged (0f40c6df).
Upgrade in place from 4.10.1 (podiumd revision 26), `deploy --full` 304 s,
no manual steps. #720's `openzaak.extraDeploy` creates
`openzaak-celery-liveness` (open-zaak-19); the worker started and is Ready;
no unapplied Open Zaak migrations. The first frankgateway-inway-seed pod
failed on APISIX 503 "has no healthy etcd endpoint available"; its retry
completed (the outway's etcd was not ready yet; the Job's backoff covers it).

### ZAC 5.12: the zaakafhandelparameters seed (zac-42, 2026-11-16)

ZAC 5.10+ Flyway V103-V105 (ran at 11:37:35 in the 4.11.0 upgrade) dropped
the niet-ontvankelijk resultaattype of every configuration made on 5.9.1
(zac-42, filed by podiumd-tests), so zaaktype-voor-e2e-testen was no longer
valid. Our seed Job did not repair it, for two reasons:

- It ran at 11:35:24, before the podiumd release replaced ZAC: the
  podiumd-minikube release upgrades first and its wait-for-zac accepts the
  old ZAC. It reruns only when its spec changes, so after a ZAC upgrade it
  does not run again on the new ZAC. Fixed 2026-11-17: the Job carries
  `ZAC_VERSION` (podiumd's `zac.image.tag` without the digest), so a ZAC
  version change changes this chart's render and deploy reruns the Job; the
  script logs in and waits until `GET /rest/health-check/build-informatie`
  reports that `versienummer` before it seeds. podiumd-infra's seed-zac runs
  after its helm upgrade instead; here the podiumd-minikube release upgrades
  first, so the Job waits. Live: deploy --full 57 s, the Job finished after
  11 s on 5.12.0, valide.
- ZAC 5.11 changed the API: PUT /rest/zaakafhandelparameters/{uuid} (was
  without the uuid: 405), processDefinition {processEngine, key} replaces
  caseDefinition, isValide replaces valide
  (ZaaktypeConfigurationRestService, RestZaaktypeConfiguration in v5.12.0).
  The script now picks the shape from what the GET returns, so it works on
  5.9.1 and 5.12.0. podiumd-infra's zac.seed still PUTs the old way.

Rerun on 5.12.0 at 14:10: the current version is valid again. As
podiumd-infra, only the current zaaktype version is seeded; the ended
version keeps the configuration that Flyway left.

## Host reboot 2026-11-16 18:27: start-cluster found two bugs (2026-11-17)

`start-cluster` brought revision 27 back in 4 minutes, but:

- `minikube tunnel` exited at once: "another tunnel is already running ...
  Pid: 58472". `~/.minikube/tunnels.json` still held the tunnel the reboot
  killed; minikube's own cleanup keeps an entry whose PID is alive, and after
  15 hours of uptime that PID belonged to another process. `setup_tunnel`
  still printed "Tunnel is up": the edge's recorded external IP survives a
  dead tunnel. It now deletes the registry before it starts a tunnel (none
  runs at that point) and refuses when the tunnel process is gone after the
  IP check.
- `show-cluster-status` raised `KeyError: 'memory'`: right after the node
  start, `crictl stats` lists containers without a memory sample. Those are
  skipped.

## Open Klant's Celery worker at concurrency 1 (2026-11-17)

After the reboot, show-cluster-status showed openklant-worker at 379 MiB,
228 above the baseline: Open Klant's chart defaults to `worker.concurrency:
4` and values.yaml had never set it to 1, as for the other Maykin workers.
Set to 1: the worker settled at 150 MiB 9 minutes after the restart (-229
MiB). The setting is in Open Klant's shared ConfigMap, so its web pod
restarted as well (deploy --full 262 s, podiumd release only).

Open Klant's PYTHONPYCACHEPREFIX, measured the same day: not set. Its
image ships bytecode for 6956 of 7234 .py files (Open Zaak, Open
Formulieren, Open Archiefbeheer and Open Inwoner ship none for
site-packages). Its worker's liveness probe (`maykin-common
worker-health-check`, every 60 s) used 0.49-0.59 CPU s per run without the
prefix, 0.37-0.39 with it once cached (1.86 s for the first run, 9.1 MiB
in /tmp): 0.15 CPU s a minute, 0.25% of a core. The web pod has HTTP
probes only. The other four saved 2-5 CPU s per probe.

## OMC compared with ExternalsPodiumD icat (podiumd-tests, 2026-11-17)

Key by key against icat/ontw's omc block (feature/ontw-icat-podiumd-4.11.0).
Besides podiumd-tests' test settings (Notify mock, whitelists, test
objecttypes, Open VTB) only the image (icat's ACR mirror), Sentry (icat's
own sentry.io project), the omc.local ingress (podiumd-tests posts to
/Events/Listen) and hosts differ; the first two are now named in
values.yaml (d497d9c). A separate Objecttypen token for OMC, as kees00's
secret, was tried and reverted the same hour: the token went into the
podiumd<4.10 objecttypen block (off), so merged Open Object answered 401 for
5 minutes. On merged Open Object one token per client stays (586bf3a);
podiumd-tests withdrew the request and externalspodiumd-4.

start-cluster restarts Open Inwoner's workers (2026-11-17, Kees's choice):
after the 11-16 reboot they started at 09:51:36 while CoreDNS did not
resolve "postgres" yet; django-cms kept an empty apphook list, so every case
mail failed with "'cases' is not a registered namespace" (podiumd-tests: 14
times, 2 portal-notification tests; known issue open-inwoner-6, second
trigger). restart.restart_open_inwoner_workers runs after every workload is
ready, for the worker Deployments that exist.

## Footprint check 2026-11-18, Elasticsearch C1 only (user: "what about the footprint?", "do both")

Read-only checks on the settled cluster found nothing new to cut without a
behaviour change:
- Celery workers all run one child (Open Notificaties: one process with a
  100-thread pool).
- uWSGI web pods: each worker holds 55-127 MiB private (USS), the app
  itself. The http router holds about 9 MiB private per pod (about 80 MiB
  over 9 pods); dropping it changes how the nginx sidecars talk to uWSGI.
  Kept.
- Open Inwoner celery-monitor (235 MiB) is a podiumd chart default that
  ExternalsPodiumD leaves on. Kept.
- Fewer instances or processes (Solr 3 nodes, Open Formulieren and Open
  Inwoner 2 uWSGI processes, Open Zaak 2 x 4 threads) would save 100-400
  MiB each, but each count is there because fewer broke something or slowed
  the tests. Should not be done (user).

Elasticsearch (KISS, Open Inwoner) got `-XX:TieredStopAtLevel=1` in the shared
`ES_JAVA_OPTS` anchor (2b64e81), as their launcher, ZAC, Keycloak and
ZooKeeper already had. Deployed 11:36 CET; podiumd-tests' full tier
10:37-12:09 UTC+1 (1385 tests: 1274 passed, 5 failed, under investigation
there). Five minutes after the tier, working set against the baseline: KISS
607 -> 508, Open Inwoner 588 -> 512 MiB; server process PSS 553/521 (3 days
up, before) and 555/560 (after a full tier, 2026-10-22) -> 467/452 MiB. Node
15.3 of 17.5 GiB without reclaimable caches; no container above the
tolerance. Only the two Elasticsearch entries of `tests/memory-baseline.json`
were updated: a full refresh would have lowered peak-after-tier values that
depend on uptime or on which documents were converted (kube-apiserver 1020
-> 711, office-converter 295 -> 91, Loki 387 -> 288 MiB).

### Config Jobs run one at a time as Helm hooks (user: "would it be possible to fix it in podiumd helm?")

Today's one-value deploy: `helm upgrade podiumd` took 221 s, of which 137 s
went to the nine Maykin config Jobs (objecten 11, openarchiefbeheer 12,
openformulieren 20, openinwoner 28, openklant 8, opennotificaties 10, openvtb
23, openzaak 18, referentielijsten 6 s), strictly back to back: their charts
hard-code `helm.sh/hook: post-install,post-upgrade` in
`templates/job-config.yaml`, and Helm 4.3 runs hooks one at a time. No value
turns the hook off, and podiumd cannot change a subchart's annotations.
Maykin's openbeheer 0.1.3 already renders its config Job as a plain Job.
Every environment pays this on every podiumd upgrade. Routed through
podiumd-tests: a known issue for upstream (a value to render the Job without
the hook), and an interim fix proposed to helm-charts. The interim fix
disables the subcharts' Jobs and renders plain Jobs named
`<config>-<release revision>` from one podiumd template that calls each
subchart's helpers. Its risks: the Jobs start during the rollout (backoffLimit
0 in the charts), and the copy drifts from the charts' template. Not changed
on minikube: a post-renderer that strips the hooks would differ from the
estates.
Decision (user, 2026-11-18): no interim fix in podiumd. helm-charts pointed
out that a failing hook is the estates' only signal: ExternalsPodiumD runs
`helm upgrade` without `--wait` and checks no Job afterwards, and Helm always
waits for hooks; plain Jobs would fail silently there. That point and
helm-charts' others (hooks are not release-tracked, so the switch leaves the
old Jobs; an initContainer looping `manage.py migrate --check` instead of a
backoffLimit) go into known issue podiumd-chart-50 for the upstream request.

### Measured redeploy 2026-11-18 (user: "find other deploy time improvements")

`deploy --full --every-release` without a render change, 14:07:35-14:12:24
CET, 291 s; Job start/completion times from a `kubectl get jobs -w`:
- chart dependencies 2, render 9, Postgres/edge/CoreDNS/node images 6, CRDs
  and one-shot Jobs 24, podiumd-minikube 3, monitoring-logging 17 s.
- `helm upgrade podiumd` 212 s: pre-upgrade hooks and apply 19 s (openbao-db-schema
  3 s); Frank!Gateway seeds 10 s (one after the other); the nine Maykin config
  hooks 135 s (podiumd-chart-50); `zookeeper-operator-post-install-upgrade` 34 s,
  of which 30 s are a hard-coded `sleep 30` in pravega's zookeeper-operator
  0.2.15 chart (inside the zac chart) before it checks that the
  ZookeeperCluster CRD exists; no value turns it off; openbao-config 12 s.
- deploy record, Keycloak client scopes, OpenBao 28 s: podiumd's
  `openbao-activate.sh` step 5 deletes and reruns openbao-config (13 s) right
  after the hook ran it. ExternalsPodiumD does not run that script (its
  pipeline uses its own `openbao_unseal.py`).
- `zac-restart-after-openzaak-config` waits for openzaak-config and restarts
  ZAC only when ZAC started too early: no ZAC restart on this upgrade.

### PR #740 tested; fresh install found a seed bug (2026-11-18)

helm-charts PR #740 (openbao-activate.sh step 5 reuses the hook's
openbao-config run of the current release revision) tested on minikube in
five cases, all as expected; results in the PR. On the fresh install of case
5 our seed Job zac-productaanvraag-zaakafhandelparameters failed (backoff
limit): on ZAC 5.11+ a zaaktype without zaakafhandelparameters answers GET
without a `processDefinition` key, so the script took the pre-5.11 branch and
PUT the collection URL (405). Upgrades never showed it: the parameters
existed. The branch now keys on `isValide`, which ZAC 5.11+ always returns.
podiumd-tests' bootstrap step zac-email-confirmation had failed on the
same missing parameters.

### CPU during a full tier (2026-11-18, user: "find test time improvements")

Sampler (crictl stats every 15 s, Open Zaak's uWSGI processes from /proc)
during podiumd-tests' full tier with 8 workers, 15:24:00-15:54:29 CET (1814 s;
the run before at the default worker count 1880 s):
- node total: mean 5.57, p95 7.06, max 7.47 of 8 cores;
- Open Zaak web: mean 1.42, p95 2.14, max 2.80 cores; each of its 2 uWSGI
  processes mostly 0.6-0.95 core (Python's GIL), recycled after 1000 requests
  (a new pid about every minute): the saturated component;
- not saturated: ZAC (p95 0.73, no throttling), Solr's 3 nodes (p95 0.33),
  Postgres (p95 0.70); bursty: Open Formulieren web (max 4.69), objecten
  (max 2.87).
Before it, podiumd-tests shortened its longest test (859 s, 100 zaken -> 40,
podiumd-tests 5e06111). podiumd-tests keeps its default worker count: more
workers only add contention. Open: more Open Zaak processes and/or node CPUs
(the user's call; both differ from the estates or cost laptop capacity).

### Open Zaak 3 processes; helm-charts #742/#743 measured (2026-11-18)

Open Zaak with 3 uWSGI processes (`--set`, not kept): podiumd-tests' full tier
with 8 workers 16:02:05-16:29:06 CET, 1619 s against 1814 s with 2 (-11%; its
kees00 tier ran from the laptop at the same time). Node mean 5.57 -> 6.07,
p95 7.06 -> 7.25 of 8 cores (now the limit); Open Zaak's workers summed p95
1.84 -> 2.15; web container 393 -> 561 MiB; node 14.9 -> 15.5 of 17.5 GiB.
Back to podiumd's 2 processes pending the user's decision.

helm-charts #742 (zookeeper-operator rendered by podiumd, no 30 s hook) and
#743 (Maykin config Jobs as plain `<app>-config-<rev>` Jobs plus one waiting
hook), applied on 8de27656: `helm upgrade podiumd` 212-228 -> 96 s, deploy
286-291 -> 151 s; config Jobs together 62 s (each 26-62 s from contention);
peaks 118-257 MiB per Job, about 1.5 GiB together for a minute. Findings sent
to helm-charts: #743 fails to render while `<app>.configuration.job.enabled`
is true (ExternalsPodiumD and our values.yaml set it); its template path
`<Chart.Name>/charts/<app>/...` breaks under an umbrella (our render;
`$sub.Template.BasePath` works); a broken configuration crash-loops
(backoffLimit 12, OnFailure) and the waiting hook only fails at helm's 15 m
timeout without printing the Job's log, as the old hook. Leftovers of the
failed upgrade (waiting hook, `<app>-config-5`) removed by hand.
Decision (user): Open Zaak keeps 3 uWSGI processes on minikube (values.yaml
`podiumd.openzaak.settings.uwsgi.processes`), a deviation from podiumd and the
estates (2) for test speed; recorded in values.yaml and memory-tuning.md.
#743 rerun on 49e5f669 (fixes for the three findings), 2026-11-18 17:04-17:28:
helm upgrade 131 s without #742 (zookeeper hook 34 s and openklant's own hook
11 s included); an app left at `configuration.job.enabled: true` (openklant)
keeps its sub-chart hook and is not in the wait hook's list; plain Jobs carry
TTL 3600. A broken configuration: the wait hook reports each restart, but
`kubectl logs --previous` fails on this node ("unable to retrieve container
logs"); fixed in bbda0a68 (falls back to the current container's log).
Measurements recorded in podiumd-known-issues (zac-49, podiumd-chart-50) by
podiumd-tests. Cluster restored to 8de27656 with Open Zaak at 3 processes.

### helm-charts #745 (Open Zaak 2 replicas, podiumd-chart-51) measured (2026-11-18)

8de27656 plus #745's values diff (replicaCount 2, preferred podAntiAffinity,
requests cpu 1), our replicaCount 1 and uWSGI 3 set aside for the run. Full
tier with 8 workers 18:30:16-18:55:37 CET: 1507 s (1 x 3: 1618 s, 1 x 2:
1814 s; all three overlapped with podiumd-tests' kees00 tier on the laptop).
Node mean 6.19, p95 7.25 of 8 (as 1 x 3); Open Zaak workers summed p95 2.25,
per pod p95 1.12 of 2: not saturated. Postgres connections: openzaak 7 -> at
most 19, total at most about 175 of 500 (opennotificaties' 100-thread worker
holds 101-106 throughout). Memory: both web containers 848 MiB (1 x 3: 561);
node 16.2 of 17.5 GiB. Same CPU as 1 x 3 but 7% shorter: probably less
queueing behind a busy or recycling worker (inference).
Decision (user, via podiumd-tests, 2026-11-18 evening): minikube keeps Open Zaak
at 1 pod x 3 uWSGI processes, also after #745 merges (values.yaml replicaCount
1, uWSGI 3, CPU request 250m instead of #745's 1 core). 1 x 3 costs +168 MiB
for -196 s per full tier; 2 x 2 another +287 MiB for -111 s more and leaves
about 1.3 GiB free on the node, less than the config Jobs' ~1.5 GiB during a
deploy. Restored 19:29-19:33.
#743 at 1b03f6f2 (the wait hook gates each config Job on the Keycloak CR Ready,
the podiumd realm import, and the app's rollout, then fails after 2 more
restarts), 2026-11-18 19:47-20:14 CET: fresh install after a namespace reset
without a false failure (config Jobs restarted up to 5 times before the realm
import completed, all Complete); forced upgrade 125 s (zookeeper hook still
in); a broken configuration fails the deploy after 2 min 57 s with the
ParserError in the hook log, instead of at helm's 15 m timeout; no forbidden
errors. Restored to 8de27656 with Open Zaak 1 x 3.

## Disk: old images on the node (2026-11-19, user: "memory savings, disk savings, speed improvements?")

`/var/lib/docker` (host volume that is also the node's `/var`) at 66%, 93 of
148 GB. The node held 139 images, 62 of them not used by any container (19 GB
compressed; containerd's snapshots 53 GB): minikube writes the kubelet's
`imageGCHighThresholdPercent: 100`, so the kubelet never removes an image, and
every version switch (4.10.1, 4.11.0 branches, ZAC 5.4-5.12) left its images
behind.
- `provision.KUBELET_SETTINGS`: image GC at 85/80%, the kubelet's defaults,
  which AKS keeps (minikube's 100 is its own). Written by `tune_kubelet` (was
  `isolate_pod_dns`) beside `resolvConf` on every start_node.
- `provision.remove_old_node_images`: removes the node's images whose tags
  are all older tags (`old_tags`) of the repositories in every profile's
  render (`chart_images`), or that have only a digest of such a repository,
  and that no container uses (`crictl ps -a`, terminating pods included);
  after deploy's readiness wait (a failure only warns), and in
  provision-cluster beside the host's `remove_old_tags` (`remove_old_images`).
  Other repositories (podiumd-tests' images) stay. A switch back to an older
  version pulls its images from the registry again. crictl calls go through
  `kube.crictl` (was `status._crictl`; `stale_images` used `docker exec`).
- Found live: `crictl rmi <tag>` removes the whole image with all its tags
  (containerd's CRI), so the first version, which listed every old tag, made
  `rmi` exit 1 on a second tag of an image already gone, and an image with a
  current and an old tag would have lost the current one. Now one name per
  image, and only when all its tags are old. Live run 09:20 (ledger booked):
  51 images removed, `/var/lib/docker` 93 -> 85 GB used; every chart image
  still on the node.
- `~/.minikube/cache/images`: 9.4 GB of copies from July/August (the
  `minikube image load` era) deleted by hand; only minikube's own Cilium
  copies remain (320 MB).

## podiumd 4.11.0 tip with the open PRs (2026-11-19, user: "switch to the 4.11.0 tip plus all non-draft PRs", then "also include pr 745 and draft pr 738", then "add the 2 zac PRs 719, 736")

helm-charts-8e's local merge on branch verify/minikube-4.11.0-tip, worktree
claude-worktree-helm-charts-minikube-4.11.0-tip; archived into
`.chart-sources/podiumd-<sha>` (charts/podiumd + charts/mi-data).
- Revision 6 (10:02), ef668a52: tip 762a212c + #743 + #723 (docs conflict
  only) + #745 + #738 (cherry-picked: its branch sits on the old release
  base). The tip has no #719, so ZAC went from 5.12.0 back to 5.9.1 on the
  database 5.12 had migrated (Flyway: version 108, validated; ZAC started).
  Our seed Job waits for ZAC_VERSION 5.12.0 and failed after 261 s ("ZAC runs
  5.9.1, waiting for 5.12.0"). Missed before the deploy: the image tags of the
  old and the new render were not compared.
- Revision 7 (10:32), 567861b0: ef668a52 + #719 (4 commits cherry-picked) +
  #736. Before deploying: `chart_images()` of 8de27656 and 567861b0 compared,
  all 66 image tags identical. Deploy 313 s (helm upgrade podiumd 244 s,
  with ZAC's version change and the other PRs' object changes, so no clean
  measure of #742/#743); seed Job valide; no failing pods.
- Open Zaak stays 1 pod x 3 uWSGI with a 250m request (values.yaml, a44d271)
  over #745's 2 replicas with 1 CPU.
- Render check of #738: Open VTB ServiceAccount without token mount, PDB
  maxUnavailable 1 (the PDB rendered only after `dependency.sync`: openvtb
  0.2.0's pdb template).
- After revision 7 (podiumd-tests): smoke 226 passed; ZAC's BPMN process
  definition (podiumd-tests' bootstrap step zac-bpmn-process) was gone after
  the 5.9.1 interlude, and with it PATCH /rest/zaken/zaak/{uuid} answered
  405. Their bootstrap (10:37) recreated it; ZAC taak/zaakspecifiek tests 9/9,
  the 405 gone. Nothing else found.

## Open VTB Celery worker and beat, Open VTB to Open Notificaties (2026-11-19 12:00-12:30 CET)

podiumd-tests asked (IN-3501, IN-3532: Open VTB bericht -> Open Notificaties
-> OMC -> Notify) for helm-charts' draft #746 and for Open VTB's link to
Open Notificaties.

- #746 adds templates/openvtb-celery.yaml: openvtb-worker and openvtb-beat,
  the web pod's image, Secret and ConfigMap. Image list of the render
  unchanged (66 tags) for 5450b2b6 and 5d235d51.
- Found live on 5450b2b6 (revision 8): openvtb-worker "Cannot connect to
  redis://redis-ha-master:6379/20: Timeout". The podiumd-redis-ha
  NetworkPolicy listed openvtb and openvtb-config only. helm lint and
  template cannot see it. Reported to helm-charts; fixed in a39def49.
- Found by reading the 0.2.0 image: notifications_api_common's
  process_cloudevent returns early ("no_notification_source_set") while
  NOTIFICATIONS_SOURCE is empty, Open VTB's default; the openvtb chart has no
  key. The web pod sends bericht-geregistreerd, the worker
  bericht-gepubliceerd (beat task send_berichten_events). a39def49 sets it
  in openvtb.extraEnvVars and gives the worker and beat that list. Our
  values.yaml replaces the list (PYTHONPYCACHEPREFIX), so it repeats
  NOTIFICATIONS_SOURCE.
- Wiring in values.yaml, as our other apps (no reference environment runs
  Open VTB's notifications): Open VTB's setup_configuration service
  notificaties-api (ZGW client openvtb) and notifications_config; Open Zaak
  Applicatie "Open VTB" (heeft_alle_autorisaties, as every Applicatie here);
  Open Notificaties credential openvtb.
- Revision 9 (12:26), 5d235d51 = 567861b0 + #746 with a39def49: deploy
  294 s (helm upgrade 249 s), worker ready, beat runs. Checked live:
  Open VTB's NotificationsConfig client is opennotificaties.local, Open
  Zaak's Applicatie and Open Notificaties' JWTSecret exist.
- OMC's CloudEvents abonnement (type_substring "nl.overheid.berichten.") is
  podiumd-tests' bootstrap's, as its zaken abonnement.
- Revision 8's stopped deploy left its cluster lock; `cluster-lock break`
  asks for confirmation on stdin (use -y in a non-interactive shell).
- Revision 10 (14:35), 0d65435b: 5d235d51 + #746 3b5bf6a7 (worker 320Mi,
  beat 256Mi requests) + helm-charts' uncommitted OMC change, committed only
  in its local verify branch. Its render guard needs
  omc.settings.zgw.endpoint.documenten while endpoint.openVtb is set: added
  as https://openzaak.local/documenten/api/v1 (neither reference
  environment sets it yet). Images unchanged; deploy 293 s; no failing pods.

### helm-charts #743 fix 02726e2e (86a21b26) tested (2026-11-19 14:48-14:54 CET)

86a21b26 = 0d65435b + 02726e2e (the wait hook counts failed pods of Jobs
with restartPolicy Never). Images unchanged. Both upgrades with
`--set podiumd.<app>.configuration.job.enabled=false` for openzaak,
openklant, openinwoner and openarchiefbeheer (our values.yaml has true).
- Revision 11, `--set-string podiumd.openzaak.configuration.data='broken: ['`:
  deploy 14:48:00, wait hook 14:49:00-14:50:36 (96 s), deploy failed
  14:50:36. Hook log: "openzaak is rolled out; fails after 2 more
  restart(s)", "restarted 1/2/3 time(s)" each with the ParserError, then
  "restarted 2 time(s) after its gate opened: failing". No forbidden. The
  failed upgrade leaves openzaak-config-11 and
  zac-restart-after-openzaak-config-11 running; the next upgrade's
  configuration let openzaak-config-11 complete (4 Error pods stay until
  its TTL).
- Revision 12, configuration restored: deploy 197 s (helm upgrade 154 s),
  every `<app>-config-12` Job and zac-restart-after-openzaak-config-12
  Complete, hook succeeded.

## helm-charts #749 (Open VTB Berichten API only, IN-3500) on minikube (2026-11-19 16:24-16:48 CET)

Request from podiumd-tests (Kees's go for IN-3500). helm-charts built a fresh local branch
`verify/minikube-4.11.0-tip2` at 3f96338f (worktree `claude-worktree-helm-charts-minikube-tip2`, not
pushed): #749 c79fe707 on the rebased #746 e6e6efd5 and #743 (incl. 02726e2e), plus #723, #738,
#719 and #736 as before. A merge into the old verify branch would have conflicted on every rewritten
#746 commit. Chart images: identical to 86a21b26 (66).

- Our `values.yaml` sets no `openvtb.extraVolumes`/`extraVolumeMounts`, so the chart's
  ConfigMap `openvtb-podiumd-settings` mount stays; `omc` `zgw.endpoint.documenten` stays.
- Revision 13 (default `openvtb.conf.podiumd_berichten`): 287 s; web, worker and beat run with it.
  podiumd-tests: IN-3500, Open VTB, OMC and IN-3532 tests 33 passed. Its first run OOM-killed the
  openvtb pod (768Mi): podiumd-tests' parallel Django shells, fixed there (one shell at a time).
- Revision 14 (`--set podiumd.openvtb.settings.djangoSettingsModule=openvtb.conf.podiumd_all`):
  283 s; the next normal deploy returns to `podiumd_berichten`.

## helm-charts #754 (redis-ha Sentinel, podiumd-chart-24) and #755 (maykin-common-1) on minikube (2026-11-23 15:31-18:00 CET)

Request from podiumd-tests. helm-charts built `verify/minikube-4.11.0-tip3` (local only) by
cherry-picking #754 onto ead8d7f8 (#738, #743, #746, #749, #751; #752 excluded on Kees's word): #754
alone would have dropped ZAC 5.12 (#719) and PKCE (#723). Chart images vs tip2: only nginx 1.31.9,
plus the Sentinel image with 3 pods. Each head archived as `.chart-sources/podiumd-<sha>`.

- Probe access: podiumd-tests' probe pod could not reach Redis through NetworkPolicy
  `podiumd-redis-ha`. Kees decided we add `ptest-redis-probe` (ingress to `app=redis-ha` on 6379
  from `app.kubernetes.io/part-of: podiumd-tests`) by hand, not `extraFrom.redis` in values: that
  takes effect only with a deploy and puts test wiring into the deployed config. Deleted after the tests.
- Revision 15 (0a8718f5, `--set podiumd.redis-operator.redis-ha.replicaCount=3`): 327 s; Redis
  outage 28 s while the pods became a replication set; 100 of 100 keys kept.
- Labeller bug: kubectl 1.37.2 ignores the in-cluster config when `--request-timeout` is given, so
  every call of `redis-ha-labeller` went to localhost:8080. Fixed in 652fb517 (`timeout 5`, no
  `--request-timeout`); revision 16, 322 s, only the labeller rolled.
- Chaos runs: Celery workers failed their liveness probe after a Redis reconnect (the image's
  event-loop file stops updating). #755 checks liveness with the broker ping only: Open Zaak through
  `CELERY_MAX_AGE` in `openzaak.extraEnvVars`, guarded at render time. Our values set their own
  `openzaak.extraEnvVars` (Helm replaces lists), so a082686 repeats it.
- Revision 17 (9073abe0: #754 fencing, #755): 334 s; rolled the labeller, Open Zaak and the Open
  Inwoner and Open VTB workers. Revision 18 (449fb653: fence by pod IP, close connections before
  REPLICAOF): 339 s, labeller only. pabc rolls on every deploy: its pod template names the Job
  `pabc-migrations-<revision>`. podiumd-tests: takeover with write-loss check, Redis restart under
  load and #755's restart test all green.
- Revision 19 (449fb653, no `--set`, step 4): 331 s; 1 Redis pod, label CronJob back, labeller
  and sentinel NetworkPolicy gone; podiumd-tests doctor clean, smoke 228 passed. Finding: StatefulSet
  `redis-ha-s` (owned by RedisReplication `redis-ha`) and its 3 sentinels stay: the operator does
  not remove them when `spec.sentinel` goes away. Reported to helm-charts; deleted once it has seen it.
- Revision 20 (a7d8c6df, 1 pod): 282 s; the label CronJob deletes a leftover sentinel StatefulSet
  and labels only `role=replication` pods; `redis-ha-s` gone, smoke 228 passed. Revision 21
  (a7d8c6df, 3 pods): 286 s. Finding: the labeller's listeners never subscribed
  (`/tmp/fenced/.listener-*` missing), so 13 of 284 writes were lost in the takeover test.
  Fixed in b059af1f.
- Revision 22 (b059af1f, 1 pod): 294 s. Finding: a label Job failed with "status.masterNode not
  set" when it ran while the operator recreated `redis-ha-0`. Fixed in 59c1ea86 (exit 0 and retry
  at the next run). Revision 23 (b059af1f, 3 pods): 286 s. Revisions 24 and 25 (59c1ea86, 1 and
  3 pods): 296 and 290 s; the race was not hit; smoke 229 passed.
- Revisions 26 and 27 (ba146973, 1 and 3 pods): 293 s each. On 26, CronJob run 29924366 hit the
  race window and completed. On 27 both labellers had 3 listener files, redis-ha-0 master, -1 and
  -2 slaves. podiumd-tests: takeover, sentinel replacement and restart under load green.
- Revision 28 (ba146973, 1 pod, step I): 299 s; sentinels, labeller and sentinel NetworkPolicy
  gone, label Job "Labels correct: redis-ha-0 is master". Each 3->1 switch recreates `redis-ha-0`:
  about 35 s Redis outage and a FailedPreStopHook on the removed pods (sent to helm-charts for the
  upgrade notes).
- The labeller runs 2 pods (`redis-operator.redis-ha.sentinel.labeller.replicaCount`, for node
  failure). Left at the chart's 2: Sentinel runs here only for these tests, through `--set`.

## helm-charts #756, #757, #758 on minikube (2026-11-24 10:36-10:52 CET)

Request from podiumd-tests (Kees approved). helm-charts built `verify/minikube-4.11.0-tip4`
(ac67fbfb): tip3 ba146973 plus cherry-picks of #756 and #757 (the PR heads also carry #752);
monitoring-logging at #758's head 9f70b286. Archived as `.chart-sources/podiumd-ac67fbfb` and
`.chart-sources/monitoring-logging-9f70b286`.

- #756 (pabc H1): with `pabc.settings.apiKeys: [""]` the render fails with the guard's message;
  our values (one key, equal to `zac.pabcApi.apiKey`) render.
- #757 (podiumd-chart-53): podiumd drops OPENZAAK_PORT and OPENNOTIFICATIES_PORT. Our
  `openzaak.extraEnvVars` repeated OPENZAAK_PORT; dropped too: the openzaak chart sets
  `enableServiceLinks: false` in 1.14.2 (podiumd 4.9.4, 4.10.1) and 1.16.0, so Kubernetes
  injects no OPENZAAK_PORT. We never set `opennotificaties.extraEnvVars`.
- #758 (podiumd-chart-47): no change in our render, so `deploy` skipped the monitoring-logging
  upgrade. Our values set both Grafana sidecars' limits, and Loki runs SingleBinary (no compactor
  or ruler).
- The host had rebooted at about 08:32; the first deploy failed with "no route to host" (minikube
  stopped). `start-cluster` took 5 minutes; ZAC's CronJobs `zac-signaleren` and `zac-sig-del`
  failed 8 pods while ZAC booted, then succeeded at 10:44. Revision 29: 313 s.
- Revision 30 (tip5 946d64cf: tip4 plus a cherry-pick of #759, open-zaak-21): 367 s. Open Zaak
  web and worker have `CELERY_RESULT_BACKEND=disabled`, the web pod `UWSGI_HARAKIRI=300`; our 3
  uWSGI processes stay. We set no Open Zaak result backend, so nothing to change here.

## helm-charts 4.10.2 all-PRs round on minikube (2026-11-26 12:22-12:56 CET)

Request from podiumd-tests (Kees's 4.10.2 round, via helm-charts-96): fresh install of
`verify/kees00-4.10.2-all` 332f6017 (feature/podiumd-4.10.2 d2cf6a94 plus #763, #765, #767, #769,
#771, #773, #775, #777, #779). Archived podiumd, mi-data and monitoring-logging from that commit as
`.chart-sources/podiumd-332f6017`; monitoring-logging 1.0.18 moves off 9f70b286 with it.

- The host had rebooted at 09:33, so minikube was stopped. The first `reset-namespace -y` printed
  "does not exist" for every namespace and failed only at the PersistentVolume step ("no route to
  host"); nothing was deleted. `teardown._empty` reads an unreachable cluster as an absent
  namespace (`kube.is_present`). Fixed: after the confirmation, `kube.require_reachable`
  (`kubectl get --raw /readyz`) stops it with "minikube's API server is unreachable: run
  `podiumd-minikube start-cluster`".
- start-cluster 12:25:56-12:30:12, reset 12:31:21, `deploy --full` until 12:54:22: helm install of
  podiumd 1036 s, monitoring-logging 171 s. Revisions: podiumd 1, monitoring-logging 1,
  podiumd-minikube 1.
- create-required-catalogi-job failed with DeadlineExceeded (activeDeadlineSeconds 900, 12:34:03 to
  12:49:03). Keycloak became Ready only at 12:42:37 on the CPU-bound node (7.4 of 8 cores). openzaak-config
  failed 6 times on "Realm does not exist" and completed at 12:48:57, 6 s before the catalogi Job's
  deadline; that Job needs the client that openzaak-config creates. Re-created by hand from the release
  manifest (`kubectl replace --force`), complete within a minute. Only seen right after a
  start-cluster; earlier fresh installs on a settled node finished the Job in time.
- Revision 2, 13:44-13:50 CET: helm upgrade to `verify/kees00-4.10.2-all-2` 5756e23f (332f6017 plus
  #780: keycloak-repair-client-scopes gives default scope kc-admin-api to the podiumd realm's
  service-account clients that hold realm-management roles; on revision 1 ZAC got 401 because
  zac-admin-client lacked it). `deploy --full` 369 s, podiumd helm upgrade 299 s, no failed Job. The Job
  logged "pabc-admin-client: added default scope kc-admin-api" and the same for zac-admin-client.
  Archived as `.chart-sources/podiumd-5756e23f`.

## helm-charts #759 on minikube, revision 3 (2026-11-30 13:45-13:54 CET)

Request from podiumd-tests (Kees approved the open-zaak-21 interim fix): #759 head 3b03cfa2 on
feature/podiumd-4.11.0, for its Redis restart tests. Deployed the PR head itself, not
5756e23f plus #759's two settings. Archived podiumd and mi-data as `.chart-sources/podiumd-3b03cfa2`;
monitoring-logging stays at `.chart-sources/podiumd-5756e23f` (identical at both commits).

- The host had rebooted; `start-cluster` at 10:31 took 4 minutes. Before this deploy podiumd-tests
  scaled 9 Maykin Deployments to 2 replicas by hand for its rolling-restart run (HTTP 502 in 5 of
  30 restarts, `recv() failed (104: Connection reset by peer)` from the stopping pod: no preStop)
  and back to 1.
- `deploy --full` 499 s, podiumd helm upgrade 4.10.2 -> 4.11.0 438 s, monitoring-logging not
  upgraded (render unchanged). openzaak and openzaak-worker run with `CELERY_RESULT_BACKEND=disabled`
  and `UWSGI_HARAKIRI=120`.
- frankgateway-inway-seed failed twice on "has no healthy etcd endpoint available" (APISIX's etcd
  still starting), then completed. Removing the replaced images (open-klant 2.15.0, open-forms
  4.0.9, open-zaak 1.29.3, notifynl-omc 2.3.1) with `crictl rmi` failed with exit 1; the deploy
  only warns.

## helm-charts verify/combined-4.11.0-open-prs on minikube, revision 4 (2026-11-30 15:06-15:17 CET)

Request from podiumd-tests (Kees, via helm-charts): f4f44682, feature/podiumd-4.11.0 plus all open
4.11.0 PRs (#754 Sentinel, #755, #759, #719 ZAC 5.13.0 among them), upgraded from revision 3
(3b03cfa2). Archived podiumd and mi-data as `.chart-sources/podiumd-f4f44682`; monitoring-logging
stays at `.chart-sources/podiumd-5756e23f` (identical chart, not upgraded).

- A1 by hand: the redis-operator 0.27.0 CRDs from the chart's `charts/redis-operator-0.27.0.tgz`
  (`kubectl apply --server-side --force-conflicts`); the packaged `charts/podiumd-4.11.0.tgz` holds
  the subchart unpacked, not as a tgz. The cluster already had the sentinel fields from the
  2026-11-23 #754 round. C6 (image mirror) does not apply. With 1 Redis pod the chart adds no
  sentinels, so redis-ha-0 did not restart.
- #755's CELERY_MAX_AGE render guard passed (a082686).
- zac-42 (#719 guide D1, E5, E6; the combined branch's upgrade guide lacks these sections, reported
  to helm-charts): D1 export and a pg_dump of the zac database before the deploy. Before: 37 zaaktype
  configurations with a niet-ontvankelijk resultaattype (36 podiumd-tests `ptest-*`), 4 zaakbeeindig
  resultaten. After ZAC 5.13.0: 1 of 38 (zaaktype-voor-e2e-testen, set again by our seed Job, which
  waited for 5.13.0) and no zaaktype_completion_parameters. E5 for the `ptest-*` configurations is
  podiumd-tests' (its data). E6: taken reindex, 202, 1 of 1 reindexed.
- `deploy --full` 486 s, podiumd helm upgrade 399 s. Warning: fixed-name Job openbeheer-config is
  not in ExternalsPodiumD's pre-upgrade delete list (reported to helm-charts).

## allowedHosts: `.svc.cluster.local` on the Maykin apps (podiumd-chart-49, 2026-11-30)

Request from podiumd-tests (Kees's decision). Without it an app answers 400 to its Service's
cluster name `<service>.podiumd.svc.cluster.local`, which the hosting standard requires. The
4.11.0 upgrade guide (B1, helm-charts #790) asks every environment with its own `allowedHosts` to
append `.svc.cluster.local`; ExternalsPodiumD's 4.10.x values still list only the nginx Service.
Appended to Open Zaak, Open Klant, Open Inwoner, Objecten, Open Notificaties, Open Archiefbeheer,
Open Formulieren, Referentielijsten and Open Beheer (Open VTB had it); the explicit names stay, as
ExternalsPodiumD lists them. Goes live with the next deploy.
- Revision 5, 19:27-19:35 CET: c541e109 (f4f44682 plus #789 Open Zaak 3 uWSGI processes and 1280Mi,
  #790 allowedHosts warning in NOTES, #791 openbeheer-config-<revision>) with our allowedHosts commit
  1d6aeba. `deploy --full` 444 s, podiumd helm upgrade 389 s; NOTES warn about no app. Each Maykin
  app's Service answers on `<service>.podiumd.svc.cluster.local` (200; Open Formulieren's nginx 403 on
  `/`, not Django's 400). Job `openbeheer-config-5` completed. After a host suspend the laptop's
  resolver (127.0.0.1:53) timed out, so `helm dependency build` failed; the subchart tgzs came from
  `.chart-sources/podiumd-f4f44682` (same Chart.lock). Our `openzaak.settings.uwsgi.processes: 3`
  now equals podiumd's (podiumd<4.11 leftover once 4.11.0 is released).

## ZAC BRP protocollering and Productaanvraag-Dimpact anyOf (2026-12-01)

Two requests from podiumd-tests, approved by Kees.
- ZAC BRP protocollering, for a test of BRP doelbinding per zaaktype (ZAC sends the headers only
  when protocollering is on). Values as ExternalsPodiumD ontw-info (release/podiumd-4.11.x,
  `applications/gemeenten/info/ontw/podiumd.yml`), the only estate with doelbinding per zaaktype;
  podiumd-infra leaves it off (chart default). A test OIN replaces its placeholder "gemeentelijke
  OIN"; url and apiKey unchanged. Neither brp-personen-mock (Serilog: method, path, status,
  duration) nor api-proxy (nginx default access log) logs request headers; Frank!Gateway is not on
  ZAC's BRP path, so the test reads the headers from ZAC's INFO log.
- Revision 6, 10:07-10:14 CET: ZAC's ConfigMap had `BRP_ORIGIN_OIN: "1.23456789e+12"`. PyYAML
  writes `00000001234567890000` plain (no YAML 1.1 number), Helm's Go YAML reads it as a float.
  Fix: `objects.YamlDumper` double-quotes every string Go YAML reads as a number (f27d069); it
  serves all release values and Helm values we write.
- Revision 7, 10:17-10:23 CET: `BRP_ORIGIN_OIN` 00000001234567890000. `deploy --full` 402 s.
- `objecten.create_required_objecttypen_job.updateExistingVersions: [Productaanvraag-Dimpact]`
  (4.10.3-to-4.11.0 upgrade guide C2, opt-in): minikube is an upgraded estate with version 1
  (`oneOf`); this publishes #729's `anyOf` schema (podiumd-chart-42). ExternalsPodiumD's 4.11.x
  branch and podiumd-infra do not set it yet. Our `podiumd.objecttypen.create_required_objecttypen_job`
  is a podiumd<4.11 leftover (4.11 reads it under `objecten`).
- Revision 8, 10:23-10:30 CET: `deploy --full` 406 s. Job create-required-objecttypen-job:
  "published updated version for objecttype Productaanvraag-Dimpact (11a5f7fd-...): schema changed".

## helm-charts verify/combined-4.11.0-open-prs 60ce2520 on minikube, revision 9 (2026-12-01)

60ce2520 = c541e109 + #793: create-required-objecttypen Job logs a WARNING when a published schema
differs from the chart's and the type is not in `updateExistingVersions` (podiumd-chart-42). Same
Chart.lock; subchart tgzs copied from `.chart-sources/podiumd-c541e109`. Our values unchanged.
- Revision 9, 11:50-11:57 CET: `deploy --full` 419 s. The Job logged "schema unchanged ...,
  skipping" for all eight objecttypes, Productaanvraag-Dimpact included (revision 8 published its
  anyOf version), and no WARNING.
- Removed `updateExistingVersions: [Productaanvraag-Dimpact]` again (Kees, via podiumd-tests): no
  ExternalsPodiumD estate sets it (live check 2026-12-01). The published anyOf version stays; the
  setting only matters for future schema changes. Goes live with the next deploy.

## #793's WARNING path on minikube, revision 10 (2026-12-01)

podiumd-tests (approved by Kees) published Productaanvraag-Dimpact version 3 with Dimpact's `oneOf`
schema, to act as an estate that never opted in. Revision 10, 14:13-14:20 CET: c6c66370 (60ce2520 +
upgrade guide only) with values 29646e3 (no `updateExistingVersions`; the Job's
`UPDATE_EXISTING_VERSIONS` is `[]`). `deploy --full` 391 s. The Job logged one "WARNING: objecttype
Productaanvraag-Dimpact (11a5f7fd-...): its latest published schema differs from the chart's; add it
to objecten.create_required_objecttypen_job.updateExistingVersions; upgrade guide C2" and "schema
unchanged" for the other 7. podiumd-tests then publishes version 4 with `anyOf` again.
- podiumd-tests then published version 4 with the chart's `anyOf` schema (versions: 1 oneOf, 2 anyOf,
  3 oneOf, 4 anyOf). A copy of the Job (create-required-objecttypen-rerun, deleted afterwards),
  14:24 CET: "schema unchanged" for all 8, no WARNING.

## BAG mock: pand, openbare ruimte and woonplaats of Dam 1 (2026-12-02)

podiumd-tests' `test_bag_object_is_linked_once_and_unlinked` links the BAG object types the ZAC
manual offers; ZAC (`GET /rest/bag/{PAND|OPENBARE_RUIMTE|WOONPLAATS}/{id}`) and Open Zaak's
zaakobject validation fetch the objects adres 0363200003761447 links to, which the mock answered 404.
- ZAC added these three bodies to its kind seed (`scripts/kind/seed/bag-wiremock/__files/`, #7610);
  vendored verbatim from fea49eba2. Its three earlier bodies there are identical to ours.
- One nginx location serves `/(nummeraanduidingen|panden|openbareruimten|woonplaatsen)/<id>` from
  `bag-<type>-<id>-body.json`.
- Deployed 10:03 CET: podiumd-minikube revision 5 only (podiumd and monitoring-logging renders
  unchanged), `deploy --full` 49 s. `tests/test_bag_mock.py` 6 passed: each linked object answers
  through the api-proxy, its self link the api-proxy's URL.
- Nummeraanduiding 0363200003761447 added at podiumd-tests' request (the ZAC manual lists it too),
  from the same seed. Deployed 10:05 CET after podiumd-tests' run booking ended: podiumd-minikube
  revision 6, 68 s; `tests/test_bag_mock.py` 7 passed.

## helm-charts verify/combined-4.11.0-open-prs 011f7229 on minikube, revisions 11-12 (2026-12-02)

011f7229 = c6c66370 + #792 (Keycloak features impersonation, device-flow, ciba disabled; master
`account`/`account-console` clients off) + #794 (Open Archiefbeheer 2.0.0 -> 2.2.0 without
podiumd's sitecustomize.py patch, ConfigMap `openarchiefbeheer-patches` gone). Same Chart.yaml;
subchart tgzs copied from `.chart-sources/podiumd-c6c66370`. Revision 10 was c6c66370 (rollback
target for podiumd-tests' upgrade guide F test).
- Our `extraEnvVars`/`extraVolumes`/`extraVolumeMounts` repeat podiumd's patch items (Helm
  replaces lists). The volume is now `optional: true`: 2.2.0 starts with an empty mount, an older
  chart still loads the patch.
- Revision 11, 11:41-11:58 CET, FAILED: hook Job `openarchiefbeheer-config` crashlooped,
  "external_registers.openproduct: Input should be a valid dictionary ... input_value=None".
  2.2.0's setup_configuration model has a field per register plugin, default None but not
  Optional, so every plugin must be listed once `external_registers` is set (ExternalsPodiumD and
  podiumd-infra set openklant and objecten). Added `openproduct: {enabled: false,
  services_identifiers: []}`; no estate runs Open Product. Reported to helm-charts for #794.
- Revision 12, 11:59-12:05 CET: `deploy --full` 404 s. Pods on 2.2.0, `/opt/podiumd-patches` empty;
  migrations destruction 0031-0034 and emails 0008-0009 applied; Keycloak CR
  `features.disabled` [impersonation, device-flow, ciba].
- #794's second commit 3ff31053 (render fails without an Open Archiefbeheer mail host): our
  `openarchiefbeheer.settings.email` already sets mailpit:1025, no TLS, defaultFrom.
- Rollback F (upgrade guide 4.10.3-to-4.11.0), for podiumd-tests, 13:17-13:18 CET: in the 2.2.0 pod
  `manage.py migrate destruction 0030` (0034-0031 unapplied) and `migrate emails 0007` (0009-0008),
  then `helm rollback podiumd 10 --wait`: revision 13, Open Archiefbeheer 2.0.0, ConfigMap
  `openarchiefbeheer-patches` back with sitecustomize.py; Keycloak restarted (features.disabled gone).
- Rollback F left Open Archiefbeheer 2.0.0 broken (podiumd-tests): every query failed on
  `column zgw_consumers_service.oas does not exist`; 2.2.0 had also applied zgw_consumers 0023-0029
  (0026 drops `oas`), simple_certmanager 0003-0007, mozilla_django_oidc_db 0009 and timeline_logger
  0007, which guide F does not roll back. podiumd-tests sent helm-charts the guide fix; no hand repair.
- Revision 14, 13:21-13:29 CET: 316574bc (1e9a877c + #795 + #794's 9905bcce: external_registers
  lists every plugin, render check). `deploy --full` 470 s, values unchanged. Open Archiefbeheer
  2.2.0, all migrations applied, the ORM reads zgw_consumers_service again.

## open-archiefbeheer-15: podiumd's settings module, revision 15 (2026-12-02)

07340c93 = 316574bc + #794's 494130e5: Open Archiefbeheer 2.2.0 hard-codes
TIMELINE_HANDLER_USE_QUEUE = True and the queue drops audit-log entries (open-archiefbeheer-15).
podiumd renders ConfigMap `openarchiefbeheer-podiumd-settings` (podiumd.py: imports
`podiumdSettings.baseModule`, sets the flag False), mounted at conf/podiumd.py and selected as
DJANGO_SETTINGS_MODULE; a render check enforces the module and both list items.
- Values: `podiumdSettings.baseModule: openarchiefbeheer.conf.docker_no2fa` (our 2FA-off module),
  own `djangoSettingsModule` dropped, podiumd's podiumd-settings volume and mount repeated, PYTHONPATH
  and the podiumd-patches items removed. These values no longer render with older charts.
- Revision 15, 14:17-14:24 CET: `deploy --full` 437 s. Web and worker: conf.podiumd,
  TIMELINE_HANDLER_USE_QUEUE False, MAYKIN_2FA_ALLOW_MFA_BYPASS_BACKENDS set.
- Open Inwoner --lazy-apps: Kees keeps the 2026-11-11 override (podiumd-tests asked, acceptance
  runs the image's --lazy-apps).
- BRP under --full stays through the Frank!Gateway outway (`manifests.route_outbound`), Kees via
  podiumd-tests: his target path for every environment is WAF -> Frank!Gateway -> NGF -> component,
  so accp-dimp's api-proxy path is not the model here.

## redis-ha: leftover spec.sentinel against the label CronJob (2026-12-02)

podiumd-tests' continuity check (run 2612021417b381) saw redis-ha-s's pods replaced every few
minutes. RedisReplication `redis-ha` still had `spec.sentinel` (size 3), written 2026-11-30 14:50Z
by a `kubectl-patch` field manager during the #754 Sentinel rounds (not podiumd-tests, per its
transcripts). Our 1-pod render has no sentinel and Helm never owned those fields, so no upgrade
removed them. podiumd's CronJob `redis-ha-label-master` ("Sentinel is off") deleted StatefulSet
`redis-ha-s` every 2 minutes and the operator recreated it seconds later.
- 16:05:53 CET, between batch 5 runs: removed `/spec/sentinel` (`kubectl patch --type=json`),
  deleted `redis-ha-s` and `redis-ha-s-hl`; not recreated since. Operator 0.27.0 rolled
  redis-ha-0 on it: about 5 s without Redis, still master, AOF reloaded 33339 keys
  (appendfsync everysec). Sent to helm-charts for #754 (CronJob removes the field, or an upgrade
  check); Kees chooses.
- Source (correction): not a hand patch but our `replicas on`, called by podiumd-tests' chaos run
  (booking 14:50:30Z, kubectl-patch 14:50:42Z); its `replicas off` never patched spec.sentinel back
  to null. Helm deploys do not undo `on`'s merge patches (the module says so). podiumd-infra,
  helm-charts and podiumd-tests' transcripts have no such patch. Open: a deploy that undoes `on`
  (Kees decides).
- Fix (Kees): `replicas on` leaves ConfigMap `podiumd-minikube-replicas-on`, `off` deletes it, and a
  deploy runs `off` after its upgrades while it exists (392d531). The 2026-11-30 leftovers
  (labeller Deployment and RBAC, PDBs redis-ha-labeller and redis-ha-sentinel, NetworkPolicy
  podiumd-redis-ha-sentinel) predate the marker: `replicas off` by hand at podiumd-tests' next pause.

## NGF 2.9.0, HTTP/2 off (2026-12-02)

ExternalsPodiumD PR 1906 (8fb69ad, 2026-11-17) handed NGF to SSC Hosting and removed its ngf.yml;
accp-dimp runs NGF 2.9.0 (podiumd-tests, read live), podiumd-infra's origin/main too (nginx 1.31.9,
CVE-2026-123007/123633). `gateway.NGF_VERSION` 2.9.0; `disableHTTP2: true` as podiumd-infra (the WAF
proxies with HTTP/1.1; both CVEs need HTTP/2; Kees). The chart renders with our values. Goes live
with the next `provision-cluster`. GeoIP2 data-plane image: waiting for podiumd-infra's Dockerfile.
- 17:01 CET, at podiumd-tests' pause: `replicas off` deleted the labeller Deployment (its 2 pods had
  11 restarts each since 2026-11-30), its RBAC, PDBs redis-ha-labeller and redis-ha-sentinel and
  NetworkPolicy podiumd-redis-ha-sentinel; no other pod replaced or restarted, redis-ha-0 master.
  It also re-applied the label CronJob's objects (only in the 1-pod render), which Helm already had:
  kubectl added its last-applied annotation, no change.
- GeoIP allowlist on minikube (Kees): the RFC 1918 ranges 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16.
  The laptop reaches the edge as minikube's Docker network gateway (192.168.49.1 here; minikube picks
  the first free 192.168.x.0/24, colima differs), apps through the pod network 10.244.0.0/16, LAN
  clients behind the laptop's NAT; none is in a GeoIP database.
- Edge access (Kees: geoblock with database, admin allowlist, RFC 1918 allowed): podiumd-infra PR #264
  (df34788) as accp-dimp. `edge_access`: SnippetsPolicies ngf-geoblock-module-loader and
  ngf-geoblock-eer (EER countries; accp's internal ranges, RFC 1918 among them), SnippetsFilter
  keycloak-admin-allowlist (accp's sources, then RFC 1918, then deny all) on /admin of openzaak, omc,
  openarchiefbeheer-ui, openbeheer, keycloak and on all of keycloak-admin and grafana; DB-IP Lite
  Country via Job ngf-geoblock-database onto PVC ngf-geoblock (RWO, standard), mounted read-only in
  the data plane. NGF: snippets on, data plane `nginx-geoip2:2.9.0-geoip2-r1` built on the host from
  vendor/podiumd-infra/ngf-geoip2 (registry private), pullPolicy Never. Deviation: no GitHub runner
  ranges in the geoblock (no runner calls minikube). A deploy skips the rules with a warning until
  provision-cluster has put the geoip2 data plane in. Host build 17:13-17:15: the module loads (`nginx -t`).
  Laptop clients come in as RFC 1918, so nothing from the laptop is blocked; the deny path is
  testable from a pod with a non-EER X-Forwarded-For.
- Live 17:27-17:36 CET. First provision-cluster failed: the download Job stuck in
  CreateContainerConfigError, "container has runAsNonRoot and image has non-numeric user (curl_user)";
  runAsUser 100 / runAsGroup 101 fixed it (podiumd-infra's Job has the same spec: told). NGF 2.9.0,
  data plane nginx-geoip2:2.9.0-geoip2-r1, database "DB-IP Lite Country 2026-12"; `deploy --full`
  33 s (releases unchanged) applied the SnippetsPolicies and SnippetsFilter, all Accepted/Programmed.
  From the laptop every host answers as before (openzaak /admin 302). From a pod straight to
  public-gateway-nginx with X-Forwarded-For: 1.1.1.1 403 everywhere (geoblock), 145.100.0.1 (NL) 200
  on / and 403 on /admin (allowlist), 192.168.49.1 200 and 302. provision warns that the Job's
  digest-pinned image is "not in minikube after loading" (`minikube image ls` lists it by tag); it
  pulls on first use.

## helm-charts 2aa681cf on minikube, revision 16 (2026-12-02)

2aa681cf = 07340c93 + #794's 2b7c58e6 (rollback F restores a database backup, docs) + #796 (ClamAV
exporter `--clamav.retries=1 --clamav.timeout=2s`: a scrape sometimes timed out although clamd
answered). Same Chart.yaml; tgzs from `.chart-sources/podiumd-07340c93`. Our clamav values set only
the exporter's resources, so the chart's extraArgs apply. Revision 16, 19:53-20:00 CET, `deploy
--full` 427 s: clamav-exporter runs with both flags, `clamav_up 1`. podiumd-tests watches clamav_up and
the scrape duration.

## Open Notificaties' autorisaties abonnement, helm-charts #797, revisions 17-19 (2026-12-02/03)

podiumd-tests (Kees): Open Notificaties subscribes to its own kanaal autorisaties (callback
https://<opennotificaties>/api/v1/callbacks) on accp, test and most ontw estates, so its cached
applicaties refresh (podiumd-chart-44); podiumd-infra's jimme00 has it, the chart sets none.
- Revision 17 (2026-12-02 21:32): a fixed Bearer JWT of client notificaties, signed with minikube's
  notificatiesSecret. Every callback 403 jwt-expired: vng-api-common refuses a JWT older than
  JWT_EXPIRY (3600 s), so any fixed token fails after an hour; the estates' 403s too.
- helm-charts #797 (eed41475): auth_type zgw, Open Notificaties signs a new JWT per callback; a render
  check refuses the fixed-token form. Ours: auth_type zgw, auth_client_id notificaties (minikube's
  client; the chart's example says open-notificaties), secret notificatiesSecret, uuid kept.
- 2026-12-03 after a host reboot: revision 18 (eed41475, 09:07) FAILED: NGF's data plane crashlooped,
  `unknown directive "geoip2"` (a container restart in place: NGF's init container rewrote
  main-includes/main.conf without the module loader's include, the http snippet stayed in the
  includes emptyDir), so the config Jobs could not reach Keycloak. Edge restored by deleting the two
  SnippetsPolicies; the minikube tunnel had died too (setup-tunnel).
- Revision 19 (4b52974d = eed41475 + docs/NOTES, `deploy --full --every-release`, 09:30-09:37):
  after an applicatie PATCH in Open Zaak the abonnement's NotificatieResponse is 204.
- Open Notificaties' Subscription (view-config "Listens to AC notifications"): podiumd-tests found its
  notifications_api_common Subscription missing; added `notifications_subscriptions_config` as the
  chart's example (identifier autorisaties, client notificaties, the abonnement's uuid, channel
  autorisaties). Revision 20 (09:44-09:51, 489 s): the row exists with `_subscription` set.
- The geoip2 crash after a restart in place, fixed as podiumd-infra 5e7c59c: the image's own
  nginx.conf loads ngx_http_geoip2_module (as NGF loads njs; NGF never mounts over nginx.conf), tag
  2.9.0-geoip2-r2, and SnippetsPolicy ngf-geoblock-module-loader is gone (a second load_module stops
  nginx); provision-cluster deletes it before upgrading NGF. Live 09:42-09:43. Check: `kill 1` in the
  nginx container: it restarted in place, ready again within 15 s, no "unknown directive"; from a
  pod X-Forwarded-For 1.1.1.1 403, 145.100.0.1 200.

## Rollback F of #794 (database restore), fresh 4.10.3 -> de0ebcf6 -> 4.10.3 -> de0ebcf6 (2026-12-03)

For podiumd-tests and helm-charts (guide 2b7c58e6: C5 pg_dump before D1; F = scale Open
Archiefbeheer to 0, pg_restore --clean --if-exists --no-owner, helm rollback).
- reset-namespace and a fresh podiumd 4.10.3 (published chart) with values.yaml from 29646e3 (the
  last before Open Archiefbeheer 2.2.0's values), revisions 1-2, 11:00-11:25 CET (1531 s; KISS's
  website in a second pass). podiumd-tests bootstrapped and created a destruction list.
- C5 as written (oab-db-backup pod, podiumd's postgres:16.16-alpine pin from docker.io: no mirror;
  minikube's server is 15): 167 KB. D1: de0ebcf6 (= 4b52974d's podiumd templates and values) with
  main's values, revision 3, 582 s. podiumd-tests created a second list on 2.2.0.
- F: scale to 0 fine. pg_restore: exit 1, 12 errors: ownership noise (postgis, spatial_ref_sys, the
  azure_extension_allow_list emulation) and simple_certmanager_certificate not dropped, referenced
  by the 2.2.0-only simple_certmanager_signingrequest. `helm rollback podiumd 2` failed (revision 4):
  fixed-name Jobs openklant-config and openzaak-config, "spec.template: field is immutable"; after
  deleting the 13 one-shot Jobs (upgrade.EXTERNALS_DELETED_JOBS) revision 5 applied (marked failed
  only because --wait, our addition, hit ZAC's progress deadline). podiumd-tests: all green (pre
  list back, post list gone, 25 passed / 5 xfailed).
- Back to de0ebcf6: revision 6 FAILED, Open Archiefbeheer 2.2.0's migration hit `relation
  "simple_certmanager_signingrequest" already exists`, the table F leaves behind. Dropped it (empty),
  migrations ran; revision 7 (12:24-12:30, `--every-release`: the deploy record still held
  revision 3's render). Six findings to helm-charts via podiumd-tests.

## BAG mock answers 412 without Accept-Crs, as the LVBAG (open-zaak-23, 2026-12-03)

podiumd-tests: Open Zaak 1.31.1 validates a zaakobject's pand URL with a plain GET; the LVBAG answers
412 "Gewenste coördinatenstelsel voor geometrie moet worden opgegeven" without Accept-Crs, so ZAC
cannot link a pand on kees00 and the estates, while bag-mock answered 200. bag-mock now answers 412
without Accept-Crs for the answers that carry a geometry (the pand, the expanded adres, the address
search); ZAC sends Accept-Crs itself (its BAG client's @DefaultValue). The outway workaround
(podiumd-infra's serverless-pre-function setting `Accept-Crs: epsg:28992`) was on revision 8 only:
Kees wants a generic chart fix (helm-charts, via podiumd-tests), revision 9 dropped it. Until then
minikube shows the defect as the estates do. tests/test_bag_mock.py: 9 passed.
- Correction (podiumd-tests, read through kees00's outway 13:45 CET): the LVBAG answers adressen with
  or without expand and the address search 200 without Accept-Crs; only a pand (and verblijfsobject,
  standplaats, ligplaats) gets 412. 3f9b26b's rule on the adres and the search made ZAC's GET
  /rest/bag/ADRES fail; the mock now answers 412 for those four object types only (podiumd-minikube
  13:40-13:41).
- helm-charts #800 in 734b25ca (= de0ebcf6 + #800 + #794/#754 docs): podiumd's api-proxy map and a
  Frank!Gateway global rule lvbag-accept-crs (from the seed Jobs) set Accept-Crs epsg:28992 when a
  BAG request has none. Revision 10, 13:49-13:55 CET, main's values: both seed Jobs logged
  `seed: global_rules/lvbag-accept-crs -> 201`; a pand without Accept-Crs answers 200 through the
  api-proxy and the outway, bag-mock itself still 412 (tests/test_bag_mock.py asks bag-mock directly).
- Rerun with the revised guide (734b25ca: eaa88ada drop-then-restore, Job delete, rollback --wait):
  fresh 4.10.3 (revisions 1-2, 1415 s), C5, D1 734b25ca (revision 3, 542 s), F (revision 4), re-upgrade
  (revision 5, 14:56-15:04 CET, `--every-release`). The DO block dropped every table, the 2.2.0-only
  one included; pg_restore -L still printed 3 `error:` lines: our azure_extension_allow_list emulation
  (2) and `permission denied for table spatial_ref_sys` on its COPY, which the estates would hit too
  (the list keeps the TABLE DATA entry). Data right: pre list only, 2.0.0 migrations. The rollback's
  --wait ended "failed" on ZAC: the new 5.9.1 pod booted before its OPA sidecar ran (localhost:8181
  refused, no retry) while the old 5.13 pod kept the Deployment at 1/1; deleting the pod fixed it.
  ZAC 5.9.1 then failed on 5.13's schema (zaaktype_cmmn_configuration), as the guide's new "ZAC only
  with a database restore" says. Re-upgrade: Open Archiefbeheer 2.2.0 migrated with no "already
  exists", no migration left; ZAC 5.13.0 2/2. Findings to helm-charts via podiumd-tests.
- Run 3 with 45762bef's guide (adds ZAC: D1 schema dump and zac-42 CSV exports, F restore): fresh
  4.10.3 (revision 2), C5 + D1 + D2 45762bef (revision 3; 45762bef moves notifynl-omc-nodep to 0.18.2,
  so `helm dependency build` on the archive), F (revision 4), re-upgrade (revision 5, 16:08-16:16 CET).
  ZAC F: `DROP SCHEMA zaakafhandelcomponent CASCADE` as ZAC's user fails ("must be owner of schema"):
  the schema is the admin's (our init SQL, as podiumd-infra's databases.py), ZAC's user owns its 34
  tables. Ran instead: drop the tables, views and sequences current_user owns in the schema, then
  pg_restore -L without the dump's SCHEMA entry (no error). Open Archiefbeheer restore: only our
  azure_extension_allow_list emulation's 2 errors (the spatial_ref_sys filter works). The rollback's
  ZAC pod again booted before OPA; deleting it per the guide fixed it. podiumd-tests: OAB and ZAC
  configuration good after F; Open Zaak 1.29.3 on 1.31's schema breaks documents (tonen_aan_initiator
  NOT NULL, 22x 500), a new finding for helm-charts. Re-upgrade: OAB 2.2.0 no "already exists", Open
  Zaak 1.31.1, ZAC 5.13.0.
- Run 4 with 579abf41's guide (C5 backs up Open Zaak, Open Klant and Open Archiefbeheer in one db_pod
  loop; F restores all three; ZAC drops its own objects instead of the schema; the rollback watches ZAC
  for 5 minutes). Slip of mine: D2 (revision 3) deployed 734b25ca, not 579abf41, because I restored the
  chart selection from a stale saved copy (OMC 2.3.1 on revision 3); the rollback's apps were the same
  versions. Restores: ZAC none; each app the azure_extension_allow_list pair; Open Zaak also
  `function "set_latest_version" already exists` (Open Zaak's trigger function in public survives the
  table drop; its 1.29.3 and 1.31 bodies are identical). `rollback --wait` clean (revision 4), no ZAC
  pod deleted. podiumd-tests: all green (63 passed, 14 xfailed). Re-upgrade to 579abf41, revision 5,
  17:26-17:34 CET, with OMC's `messageBoxLetter.withoutCoverLetter: true` (Kees, as ontw-dimp):
  OMC 2.4.2, BERICHTENBOX_BRIEF_ZONDER_OPLEGBRIEF=true.

## Open Inwoner's abonnement on kanaal zaken (2026-12-03)

podiumd-tests (handoff fa9fb58): Open Notificaties had no abonnement calling Open Inwoner's
`/api/openzaak/notifications/webhook/zaken`, kees00 has one. No chart creates it: podiumd-infra seeds it
after each deploy (`seed.openinwoner_notifications`, infra.yaml seedOpenInwonerNotifications, 198fada).
Open Inwoner had no Subscription at all; earlier ones on minikube came from podiumd-tests' opt-in
bootstrap step and went with rollback F's restore. `openinwoner.subscribe_notifications` runs
podiumd-infra's snippet after the readiness wait when Open Inwoner and Open Notificaties both run:
client id `opennotificaties` as podiumd-infra, a local secret (podiumd-infra: Key Vault), the script
and secret on stdin. Seeded live 21:25 CET (abonnement 1a9a0a41); a second run reports "already
subscribed". About 5 s per deploy (one `kubectl exec`).

## Rollback F run 5 at helm-charts combined 750def6b (2026-12-07)

For podiumd-tests and helm-charts; 750def6b's guide adds the drop of the apps' own functions (#794
dcb22c6c) before pg_restore. Before it: start-cluster after the node exited, and `deploy --full` on
750def6b (12:33 CET): render unchanged against revision 5 (579abf41; only docs and a comment differ).
- reset, fresh published 4.10.3 with values from 29646e3: revisions 1-2, 12:35-12:56 CET (1173 s).
- C5 loop and D1 (CSV export, schema dump) as written, 12:56-12:59. The guide's `\copy ... TO
  'file'` writes in psql's working directory, `/` in the backup pod, which user 70 cannot write:
  ran it from /tmp and copied the files out (1 and 0 rows).
- D2: 750def6b with main's values, revision 3, 13:00-13:07 (482 s).
- F as written, 13:07-13:14: ZAC drop and restore without output; Open Zaak, Open Klant and Open
  Archiefbeheer each only our azure_extension_allow_list pair (the admin owns that function, so the
  function drop leaves it). Open Zaak's `set_latest_version already exists` of run 4 is gone. Job
  deletion, `helm rollback podiumd 2 --wait`: revision 4, 3.5 minutes, ZAC 5.9.1 Ready without a
  pod deletion. No redis-ha-s (minikube runs no sentinels).
- Afterwards, for podiumd-tests' bootstrap and chaos tests: combined dc83bcfd (750def6b + OMC chart
  0.18.3 with OMC 2.4.3, #791 review fixes; `helm dependency build` on the archive for the new OMC
  chart) with main's values, revision 5, 13:59-14:12 CET (helm upgrade 719 s). OMC 2.4.3; Open
  Inwoner's abonnement 70bd77f7 came back with the C5 restore's data, the deploy step found it.

## Open Inwoner configuration as ExternalsPodiumD test-dimp (handoff e2d30cb, 2026-12-07)

Integration team via podiumd-tests: Open Inwoner as test-dimp and ontw-dim2, which an admin sets by hand.
- Admin login group sync: test-dimp's values set `sync_pattern: "*"` and `default_groups: []` in the
  admin-oidc groups_settings; copied (applies at the next deploy's configuration Job).
- NotificationsConfig.notifications_api_service = notificaties-api (test-dimp's admin selects it): no
  setup step, so the deploy's Open Inwoner step (`openinwoner.wire_notifications`) sets it before the
  abonnement. Set live 14:15 CET.
- ZAC BRP protocollering was already as requested (d97a98d), except raadpleegmet: BRPACT-Totaal as
  ExternalsPodiumD info/ontw, not the handoff's BRPACT-ZacPersoonBasis.
- Objects API for Mijn taken: Open Object tokenauth item `openinwoner` without permissions (podiumd-tests
  grants read_only on its own "externe taak" objecttype at test time), Open Inwoner services
  objecten-api and objecttypen-api (api_key with that token), `objects_api_config` on both.
- Open Formulieren link: a non-staff Open Formulieren user `openinwoner` with forms.view_form and a token
  (enough to list forms), set in Open Inwoner's openformsclient Configuration;
  `openinwoner.link_open_formulieren`, a deploy step, as neither setup configuration has a step for it.
- ZAC raadpleegmet: BRPACT-ZacPersoonBasis after all. podiumd-tests: the iConnect estates (asse, gron
  accp/prod, in the SSCHostingSync copy) and the chart default use it; BRPACT-Totaal is only info/ontw,
  whose target is the BRP mock. podiumd-infra switches kees00 too.
- Revision 6, 14:22-14:30 CET (532 s): objects_api_config set, groups sync_pattern "*", ZAC's ConfigMap
  ZacPersoonBasis; the token reads https://objecttypen.local/api/v2/objecttypes (200). Link step run live
  after the deploy; Open Inwoner's token lists https://openformulieren-nginx.local/api/v2/forms (200).
- eIDAS, its loa_settings and the DigiD/eHerkenning loa and acting-subject settings: podiumd-tests'
  bootstrap, which owns those OIDC clients (agreed).

## Rollback F run 6 at helm-charts combined 08658bd4 (2026-12-07)

08658bd4's guide has run 5's points: D1 exports from /tmp with kubectl cp, F waits for the pods to end,
the Azure restore pair noted. Started on Kees's go, 15:24 CET.
- reset, fresh published 4.10.3 with values from 29646e3: revisions 1-2, 15:25-15:47 (1296 s).
  `set-podiumd-version 4.10.3` printed `helm dependency update ... failed (1)`; the deploy's own sync
  then installed 4.10.3 (not looked into).
- C5 and D1 extracted from the guide's text and run unchanged, 15:48-15:50 (CSVs 1 and 0 rows).
- D2 08658bd4 with main's values: revision 3, 15:51-15:59 (559 s).
- F from the guide's text, 15:59-16:07: one gap, F's ZAC step 2 says "start the zac-db-backup pod as
  in D1" only in prose, so D1's two commands were inserted. ZAC restore without output; the apps only
  our azure_extension_allow_list pair. Open Zaak's set_latest_version present with 1 trigger, as in the
  dump. `helm rollback podiumd 2 --wait`: revision 4, no ZAC pod deleted, no redis-ha-s.
- Redeploy 08658bd4 with main's values: at 16:08 the deploy skipped podiumd, "render unchanged": the
  record held revision 3's digest and did not see the helm rollback to revision 2. `--every-release`:
  revision 5, 16:10-16:18. Fix: the deploy record also holds each release's revision, and a release
  whose deployed revision differs from it is upgraded (`deployed.last_revisions`,
  `releases.deployed_revision`, which replaces `is_deployed`).

## KISS BRP protocollering as the iConnect estates (2026-12-07)

Integration team via podiumd-tests: `kiss.settings.haalCentraal.userHeaderName: x-gebruiker` and
customHeaders x-origin-oin (ZAC's dummy OIN), x-verwerking DigitaleDienstverlening, x-doelbinding per
zoektype (BRPACT-Totaal for a BSN, BRPACT-ZoekenAlgemeen for both searches). ExternalsPodiumD icat/ontw
has another variant (x-verwerking KlantContactCentrum, BRPACT-KISS); the iConnect estates' files are
not in a local checkout, so podiumd-tests' reading of them is taken, as for ZAC. Revision 6, 17:28-17:34
CET (450 s): contact-web's ConfigMap carries HAAL_CENTRAAL_USER_HEADER_NAME and the five
HAAL_CENTRAAL_CUSTOM_HEADERS__ keys. The deploy record now holds the releases' revisions (2269859).

## Combined b2e9fecf: BRP mock masks API keys (helm-charts #815, 2026-12-07)

For podiumd-tests: b2e9fecf = 15f4ef23 + #815 (brp-personen-mock 1.2.10 from the chart's own directory,
`maskedHeaders` X-API-KEY and Authorization as SensitiveProperties, a checksum annotation that rolls the
pod). `helm dependency build` on the archive. Revision 7, 18:31-18:38 CET (451 s); the mock's ConfigMap
has SensitiveProperties__0/1 and its pod restarted. Before that, ZAC's liveness probe was patched to
/health/live with failureThreshold 3 for podiumd-tests' #736 experiments (16:44) and restored (17:22).
- Then combined e09c5897 (b2e9fecf + #736: ZAC ZGW read timeout 120 s), for podiumd-tests' ZAC REST
  client timeout check: revision 8, 19:18-19:25 CET (458 s), ZGW_API_CLIENT_MP_REST_READTIMEOUT 120000.
- podiumd-tests' results: #736 read timeout PASS (19:27-19:37 CET): with ZAC's TLS connections to
  openzaak.local hanging 330 s, 18 of 18 Open Zaak calls answered 500 after 120.1-120.25 s (300 s
  before), loggedInUser at most 0.07 s (60.2 s before), at most 5 of 32 HTTP workers busy (30 before),
  pod NotReady 19:31:44-19:34:10 without restarts, normal 41 s after release (3.6 min at 300 s).
  BRP protocollering PASS on revision 7 (3 tests; #815 masks X-API-KEY on 9 of 9 mock requests). No
  change needed here.

## helm dependency update retried on network errors (2026-12-08)

The `set-podiumd-version 4.10.3` failure of 2026-12-03 (`helm dependency update ... failed (1)`) did not
reproduce: the same selection, synced into a copy of the chart directory, fetched podiumd 4.10.3. Its
stderr is lost; the call ran through `process.run(capture=False)`, so the error carried no stderr and
had no network retry. `dependency` now runs `helm dependency build` and both `helm dependency update`
calls through `process.fetch`, as the other helm downloads.

## Open Archiefbeheer 2.2.0 OTEL_SERVICE_NAME: nothing set, as ExternalsPodiumD (2026-12-08)

podiumd-tests' handoff item (2.2.0 warns "No OTEL_SERVICE_NAME environment variable set" in its config
Job and every `manage.py`; no test fails). ExternalsPodiumD sets neither OTEL_SERVICE_NAME nor
OTEL_SDK_DISABLED for Open Archiefbeheer on any branch, and plans no change; its one 2.2.0 branch
(feature/ontw-mayk-podiumd-4.11.0-oab-2.2.0, mayk/ontw) sets only the image and empties extraEnvVars,
extraVolumes and extraVolumeMounts. podiumd-infra sets none either. minikube keeps the warning; the
setting belongs in the chart (helm-charts #794), for podiumd-tests' known-issues write-up.
Registered as podiumd-chart-65 (Low): 13 config and create-superuser Jobs of 9 Maykin apps warn, since
each app's setup_env() warns without OTEL_SERVICE_NAME even when OTEL_SDK_DISABLED is True. podiumd-tests'
BRP protocollering tests (1917650, reading the BRP mock log) passed on revision 8, 3 of 3.

## Combined 4b139c8b on minikube, revision 9 (2026-12-08)

For podiumd-tests' 4.11 round: helm-charts verify/combined-4.11.0-open-prs 4b139c8b (release 8b13e2b2 +
open PRs, with #816's re-published image digests and #788's PDB docs), archived as
`.chart-sources/podiumd-4b139c8b`; Chart.yaml as e09c5897, so the subchart tgzs were copied from it. Our
`openzaak.extraEnvVars` already holds CELERY_MAX_AGE (#757's default). The first attempt stopped at
11:32 before Helm with `context "minikube" does not exist`: podiumd-tests' `az aks get-credentials`
rewrote ~/.kube/config while our deploy read it (it now leaves the file alone during a minikube deploy
booking). Revision 9, 11:33-11:41 CET (539 s, helm upgrade 436 s); the new digests are in the pod
templates of Solr, Keycloak, its operator and the 9 nginx sidecars.
- Upgrade guide step C2 (Productaanvraag-Dimpact `anyOf`, podiumd-chart-42), asked by podiumd-tests after
  test_required_objecttypen_have_the_charts_schema failed: the type's only version (1, 2026-12-07, `oneOf`)
  equalled podiumd-4.10.3's Productaanvraag-Dimpact.json, created by 4.10.3's create-required-objecttypen-job
  at the reset of rollback F run 6; the upgrades since kept it, as designed. Step 2 as a one-time
  `deploy --full --set podiumd.objecten.create_required_objecttypen_job.updateExistingVersions={Productaanvraag-Dimpact}`:
  revision 10, 12:30-12:37 CET (431 s); version 2 equals 4b139c8b's schema. Not in values.yaml, so the
  next deploy drops the entry, as step 2 asks.
  podiumd-tests' rerun (20261208-113811_minikube_full_26120811381838): 23 passed, 2 xfailed
  (podiumd-chart-59, line/polygon geometry); the KvK-vestiging productaanvraag passes without its
  podiumd-chart-42 xfail. E9 not needed: their forms take the newest published version.

## Rollback F rerun at helm-charts combined 4b139c8b (2026-12-08)

For podiumd-tests and helm-charts-bc; every shell block of 4b139c8b's guide extracted and run unchanged
(`<mirror>/` as `docker.io/`, rollback revision 2).
- reset, fresh published 4.10.3 with values from 29646e3: revisions 1-2, 12:45-13:07 CET (1303 s);
  `set-podiumd-version 4.10.3` ran without the 12-03 error. pabc-seed-job's first pod failed, its retry
  completed.
- C5 and D1 13:09-13:12, no errors (dumps 533/212/165/126 KB, CSVs 1 and 0 rows). C6 n/a: no mirror.
- D2 4b139c8b with main's values: revision 3, 13:12-13:22 (636 s). frankgateway-inway-seed's first two
  pods: APISIX "has no healthy etcd endpoint available" while its etcd started; the Job completed.
- F 13:25-13:33: ZAC restore without `error:`; Open Zaak, Open Klant and Open Archiefbeheer only our
  azure_extension_allow_list pair. `helm rollback podiumd 2 --wait`: revision 4, ZAC 5.9.1 Ready without a
  pod deletion; no redis-ha-s (1 Redis replica, no sentinels). podiumd-tests: markers pre only in all
  three databases, OAB 2.0.0 141 migrations and no 2.2.0-only tables, smoke as before the upgrade.
- Guide text, to helm-charts-bc: F's app restore defines IMAGE and db_pod "as in C5" in prose only, so
  its block fails alone; F's apps step 3 ("helm rollback as below") precedes the ZAC bullet, so the
  order (all restores, then Jobs and rollback) is only implied.

## OTEL_SERVICE_NAME on our manage.py Jobs (podiumd-chart-65, 2026-12-08)

podiumd-tests: helm-charts #817 gives podiumd's Maykin Jobs OTEL_SERVICE_NAME (the Job's name), which
our release's Jobs do not get. openarchiefbeheer-, openformulieren- and openklant-create-superuser and
openvtb-create-omc-token now set it to their own name through `podiumd-minikube.otelServiceNameEnv`
(as #817's `podiumd.otelServiceNameEnv`). Live at the next deploy.
- Back to 4b139c8b after the rerun, with main's values (cf252df included) and C2's one-time
  `updateExistingVersions={Productaanvraag-Dimpact}` (the fresh 4.10.3 install had created version 1 with
  `oneOf`; F restores no Objecten database): revision 5, 13:39-13:48 CET (588 s). The Job published the
  updated version; our four Jobs log no OTEL_SERVICE_NAME warning. frankgateway-inway-seed again needed
  retries (3 pods "no healthy etcd endpoint available") before it completed.
- Combined 60526b65 (4b139c8b + #817: podiumd's Maykin Jobs set OTEL_SERVICE_NAME; #818 and #719: rollback
  F's guide text, our two findings) with main's values: revision 6, 14:28-14:34 CET (445 s), all pods
  Ready; 11 Job containers carry OTEL_SERVICE_NAME (ours and the chart's).

## helm-charts #819 (podiumd-chart-66, a fresh install migrates each Maykin app once), 2026-12-08

For podiumd-tests: fresh installs with `--set podiumd.openzaak.replicaCount=2 podiumd.openklant.replicaCount=2`
(the migrate pre-install hook renders only above 1 replica; minikube's own values keep 1).
- 1dd911f2 (on release 8b13e2b2: zac chart 1.0.355, brp-personen-mock 1.2.9; `helm dependency build`
  needs charts/mi-data in the archive), contact-web also 2: FAILED, `failed pre-install:
  Job/podiumd/openzaak-migrate not ready`. The Job copied envFrom (DJANGO_SETTINGS_MODULE
  openzaak.conf.docker_no2fa) but not the web container's env, volumes and mounts, so our settings
  module was missing; manage.py swallows the ModuleNotFoundError and fails on the dummy database
  ("Please supply the ENGINE value"). The estates are not hit (extra* only on openformulieren, objecten,
  opennotificaties); reported, fixed in e77ee7cb.
- e77ee7cb: migrate hooks Complete before the Deployments, Open Zaak and Open Klant web pods 0 restarts,
  contact-web at 2 replicas restarted once (23505 duplicate key on pg_class: KISS's own race).
- Combined d97f457d with main's values: revision 3 (514 s). Then 46c15149 (39d68b63: the hook waits with
  pg_isready, 384Mi/768Mi): fresh install 15:48-16:09 CET (1251 s), both migrate Jobs 0 restarts (Open
  Klant 13 s, Open Zaak 55 s, Deployments after them), peaks 307 and 155 MB, contact-web at 1 replica
  0 restarts. Then 46c15149 with main's values: revision 3, 16:09-16:16 (415 s), replicas 1.
- A deploy stopped by hand leaves `.minikube-lock` held by the dead deploy: `cluster-lock break --yes`.

## OMC: `whitelist.message.allowed` override declined (podiumd-tests, 2026-12-09)

podiumd-tests (handoff b6a8fd2, omc-7) asked to force
`ZGW_WHITELIST_MESSAGE_ALLOWED: "false"` through `omc.extraEnvVars` on 4.11.0
(chart notifynl-omc-nodep 0.18.3). Declined: ExternalsPodiumD (dim1, icat
ontw) writes `allowed: false` without an override, so the chart's
`default "true"` renders "true" there too; podiumd-infra leaves it at the
chart default "true". Not new on 4.11.0: `default` always turned the boolean
false into "true"; only the string "false" reached OMC before 0.18, and
minikube never set the string. minikube stays at "true" until
ExternalsPodiumD sets an override.

## Combined b8ad6b41 on minikube (podiumd-tests, 2026-12-09)

podiumd-tests asked for verify/combined-4.11.0-open-prs at b8ad6b41 (ZAC 5.13 via #719/#736, #819,
#821, #786) to verify zac-7/zac-9 and rerun the full tier. Against 46c15149 only docs and a
values.yaml comment differ (the branch was rebased; Chart.yaml unchanged, so charts/ and Chart.lock
were reused): `deploy --full` 10:59 CET, 48 s, render unchanged for all three releases, podiumd stays
revision 3 with ZAC 5.13.0. `.podiumd-versions.yaml` selects `.chart-sources/podiumd-b8ad6b41`.

## Loki: podiumd-tests' error-line query gets 504 after a full tier (podiumd-tests, 2026-12-09)

podiumd-tests (handoff 485915f) asked for a higher Loki CPU limit or a longer Grafana datasource
timeout: its 15-minute error-line query (one positive `|~` and about 90 `!~` regexes) took 30-60 s
after a full tier on b8ad6b41 and hit the edge's 60 s. Declined, measured directly at Loki over
10:40-10:55 CET on a calm node: the query 13.7 s, its first stage alone 3.2 s, the selector 0.1 s.
loki-0 was throttled in 91 periods in 20 h, so the 1 CPU limit does not bind. The query runs on one
core (splits 0, shards 0, `split_queries_by_interval` 15m); three parallel 5-minute queries took
18.7 s at load 6.9. During a tier the node's 8 CPUs are busy, hence 30-60 s. With a literal
prefilter `|~ "(?i)(err|fatal|crit|alert|emerg|fail|severe)"` (a superset of the positive regex)
right after the selector: 1.3 s with the same result. Sent to podiumd-tests; Loki stays at 1 CPU as
podiumd-infra, the edge at 60 s as the estates. Result: podiumd-tests c0fc8c6 adds the prefilter;
the log check answers in 25 s on minikube after a full tier.

## Combined 3dc200b2 and monitoring-logging 2ad57762 on minikube (podiumd-tests, 2026-12-10)

podiumd-tests asked for verify/combined-4.11.0-open-prs at 3dc200b2 (#823, #824, #825, #827) and
feature/monitoring-logging-1.0.19-grafana-provider at 2ad57762 (#822). Archived as
`.chart-sources/podiumd-3dc200b2` (podiumd's Chart.yaml unchanged: charts/ and Chart.lock reused)
and `.chart-sources/podiumd-2ad57762` (monitoring-logging 1.0.19 bumps alloy 1.6.2 -> 1.12.1 and
kube-prometheus-stack 83 -> 90: `helm dependency build`). `deploy --full` 09:32-09:40 CET, 520 s:
podiumd revision 4 (helm upgrade 387 s), monitoring-logging revision 3 (63 s).

- #823: `objecten.configuration.extraOidcUrls: [https://objecttypen.local]`, since objecttypen.local
  routes to Open Object here as the old objecttypen hostname does on the estates. The Keycloak client
  `objecten` gets its redirect URI and web origin; the host was already in objecten's ALLOWED_HOSTS.
  podiumd-tests' admin login on objecttypen.local XPASSed in smoke (232 passed).
- #827: every podiumd app in values.yaml already lists `.svc.cluster.local`, and the deploy printed
  no cluster-name NOTES warning (#790), so the migration script has nothing to change here. The script
  reads top-level keys; ours sit under `podiumd:`.
- #825: the Elasticsearch digest pin is stripped (`manifests.strip_image_digests`) and kept as
  annotation `podiumd-minikube/image-digests`: openinwoner-elasticsearch carries sha256:5dde04a9.
- #822: ConfigMap `monitoring/frankgateway-dashboard` rendered with an empty `frankgateway.json`, so
  Grafana logged `failed to load dashboard ... error=EOF` every 30 s. The template reads
  `dashboards/metricsfrankgateway.json` (slash missing since helm-charts a2e6e7fe moved the files to
  `dashboards/metrics/`). Not minikube-specific; podiumd-tests sent the fix to helm-charts.
- #824: for podiumd-tests' rolling-restart test, the main Deployments of openzaak,
  opennotificaties, objecten, openklant, openformulieren, openinwoner, openarchiefbeheer,
  referentielijsten, openbeheer and openvtb scaled to 2 replicas by hand (`kubectl scale`, 09:43-09:44),
  back to 1 after the test. Found by podiumd-tests: our own `extraEnvVars` of openzaak,
  openformulieren, openinwoner, openarchiefbeheer and openvtb replace podiumd's list, so they lacked
  `UWSGI_HOOK_MASTER_START: "unix_signal:15 gracefully_kill_them_all"` (5 of 10 rolling restarts gave
  a 502; with it 1 of 12). Added as anchor `uwsgi-graceful-stop`, as the 4.11.0 upgrade guide tells the
  estates. Revision 5 (10:34-10:43, 502 s, `--set podiumd.<app>.replicaCount=2` to keep the test's
  replicas), with monitoring-logging revision 4 from 2ad57762 merged with 33292a87 (#828, `git
  merge-tree`, `.chart-sources/podiumd-2ad57762+33292a87`): the dashboard ConfigMap holds 5087 bytes.
  podiumd-tests' rounds with the hook on all 10 apps: 5 of 33 rolling restarts still gave a 502
  (baseline 5 of 30); the endpoint-removal race (no preStop wait) dominates on minikube. The hook stays
  for parity with the upgrade guide. Back to 1 replica at 11:48.
- Memory, settled 09:41 before the scaling: node 16.9 of the 17.5 GiB `--full` budget. Solr: live heap
  about 50 MiB, committed 83-96 MiB, metaspace 72 MiB, yet about 310 MiB anonymous per node; it runs
  with C2 (`SOLR_ENV` lacks `-XX:TieredStopAtLevel=1`, which ZooKeeper has). cilium-operator 144 MiB
  (+92 over the baseline), no `GOGC=50` unlike the agent. Open Archiefbeheer +125 MiB is two warm
  uWSGI workers (PSS 115-119 MiB each): the baseline is low, not a leak. Grafana 219 MiB, of which
  136 MiB file cache.

## Memory: Solr C1 only, cilium-operator GOGC=50 (2026-12-10)

Found in the settled figures after combined 3dc200b2 (see above): Solr's heap is small (about 50 MiB
live, 83-96 MiB committed, metaspace 72 MiB), yet each node held 320-340 MiB anonymous memory with
87-92 threads; it ran with C2. cilium-operator had grown to 122-144 MiB without the agent's GOGC=50.

- Solr: `-XX:TieredStopAtLevel=1` in `manifests.SOLR_ENV` (`GC_TUNE`), as ZooKeeper, ZAC, Keycloak and
  Elasticsearch. Revision 6 (11:48-11:57 CET, 505 s). After a smoke run and 5 idle minutes: 3 nodes
  928 -> 552 MiB, anon 195-199 MiB and 48-51 threads per node. Part of it is the restart (2 days up
  before); the settled number follows after a full tier.
- cilium-operator: `GOGC=50` in `operator.extraEnv` (`cni.GO_GC`, shared with the agent), applied with
  `cni.write_manifest` and `cni.apply`. 122 -> 50 MiB 5 minutes after the restart; settled number
  pending.
- Node after both: 16.4 GiB against the 17.5 GiB budget (16.8 before).
- Warm-up smoke: 233 passed, 1 failed (log check: openvtb-worker `send_cloudevent` got 400 from Open
  Notificaties' cloudevents endpoint 16 times at 11:15 CET). Known issue open-notificaties-2: a
  cloudevent from 2026-12-09 was stored while Open Notificaties answered 500, so every retry got 400 as
  a duplicate; revision 5 restarted the worker and Celery delivered the final try again. podiumd-tests'
  log check now covers these lines.
- After podiumd-tests' full tier (20261210-113659, 1440 passed, 4 failed; ZAC's reindex errors were
  HTTP 404 and `objectType 'overige' wordt niet ondersteund` from the ZGW APIs, not Solr): Solr 3
  nodes 648 MiB (771 after a full tier before, 928 after 2 days), anon about 230 MiB, 60-66 threads
  and live heap 50-52 MiB per node; cilium-operator 49 MiB. Node 17.6 GiB against the 17.5 GiB budget
  (test_memory fails): Loki 617 MiB (+230; up 2 days, GOGC 50, next GC at 495 MB) and Postgres 562
  MiB (+100) after a day of deploys, rolling restarts and the tier.

## Frank!Gateway chaos tests on minikube (podiumd-tests, 2026-12-10)

podiumd-tests asked for two destructive tests on OpenBao (ours): a throwaway consumer partner-c
registered and removed with `openbao-consumers`, and StatefulSet podiumd-openbao scaled to 0 for at
most 2 minutes. Agreed: the consumer cache is 300 s per APISIX worker (hardcoded in podiumd's
`files/frankgateway/openbao-client.lua`, no setting); the static seal unseals OpenBao on start and its
storage is Postgres, so the data survives scale 0. Run 14:04-14:11 CET: both passed. partner-c was
refused within the cache time; during the outage the inway admitted partner-a (default stale_ttl
3600) and refused the others with 401/403, no 5xx. podiumd-openbao-0 came back unsealed by itself.

## Loki after a full tier: no flush change (2026-12-14)

The 2026-12-10 baseline had Loki at 617 MiB. Sampled each minute (cgroup, Go heap, in-memory chunks)
and heap profiles (`/debug/pprof/heap`) over two of podiumd-tests' full tiers. The chart and both
estates set `chunk_idle_period: 30m`; `max_chunk_age` is Loki's 2h.

- Idle before (6 days up): container 402 MiB = anon 150 + file cache 234; heap 70 MiB, 67 chunks.
- Tier 1 (09:27-10:02 CET, chart settings): container peak 696 MiB, anon 344, file cache up to 347;
  heap 241 MiB while the chunk count stayed at 90-117. Profile at 10:37: 180 MB, of it 61 MB encoded
  chunks (`Ingester.encodeChunk`), 41 MB pattern ingester. The 30m idle flush freed nothing; the heap
  fell to 135 MiB at 11:07 and the encoded chunks to 5.6 MB at 12:15. Container about 445 MiB then.
- Tier 2 (12:20-12:59 CET, monitoring-logging rev 5 with `max_chunk_age: 1h`, Loki restarted 12:19):
  encoded chunks 61 MB at 13:30, 38 at 13:45, 18 at 14:00, 8 at 14:20; heap 104 MiB at 13:55. Freed
  10-20 minutes earlier than tier 1, no lower peak, and the restart confounds the rest (file cache 87
  instead of 196 MiB). Not worth deviating from both estates: reverted, rev 6 at 14:22 CET.
- Conclusion: Loki's growth after a tier is temporary (encoded chunks until their max_age flush, file
  cache). The 617 MiB was read too soon after a tier; refresh the memory baseline at least an hour
  after a full tier. The pattern ingester (27-54 MB) stays, as in the chart and both estates.
- The Loki ring errors at 09:12 CET ("auto-forgetting instance from the ring", "at least 1 healthy
  replica required") came from the laptop resuming from suspend (last heartbeat 2026-12-13 13:03 UTC);
  told podiumd-tests not to allowlist them.

## Memory budget: active page cache counts as reclaimable (2026-12-14)

The user's call (option 1 of three). The budget and the per-container numbers already left out
inactive page cache (docker stats, the kubelet's working set) and `slab_reclaimable`; they now also
leave out `active_file`, which the kernel frees under memory pressure as well (slower). Shared memory
is on the anon LRU, so Postgres' shared_buffers stay counted. Live, about 1.5 h after a full tier: node
against the budget 17.1 -> 15.5 GiB, containers 15.7 -> 14.5 GiB; Alloy 230 -> 60 MiB (its tailed log
files), office-converter 211 -> 96, Prometheus 160 -> 91, otel-collector 109 -> 35 MiB. The 17.5 GiB
budget is unchanged. Rejected alternative: removing unused CRDs (44 with no objects, 3.1 MiB, about
20-45 MiB of kube-apiserver heap that operators tolerate; ECK, Redis, Solr and NGF may refuse to start
without theirs).
- Budget lowered 17.5 -> 16 GiB (the user, same day), so the test stays about as strict as before the
  change. The minimum `--full` node cap stays 17.5 GiB (`memory.FULL_NODE_MB`, split from the budget):
  the node still holds its 1.5-2.5 GiB of caches, and a 16 GiB cap thrashed before.
- Baseline refreshed (cca0da4) at 16:35 CET, an hour after podiumd-tests' 14:57-15:34 tier: node
  15950 MiB against 16 GiB, containers 14901 MiB.

## Restarts after laptop suspend: cert-manager's clock check, no change (2026-12-14)

- cert-manager controller (48 restarts): its `/livez` includes `clockHealth` (v1.19.3), which fails
  when the wall clock and Go's monotonic clock differ by more than 5 minutes. Suspend stops the
  monotonic clock: at the resume of 09:12 CET it read "out of sync ... by 19h7m55s", the liveness probe
  (8 x 10 s) failed and the kubelet restarted it at 09:13 (exit 0, Completed). One restart per resume,
  by design: a fresh process has no skew, and its timers (renewals, backoffs) run on the monotonic
  clock. AKS nodes never suspend; no change.
- cilium-operator: no restarts since its pod of 2026-12-10 (GOGC=50), over four resumes. The earlier
  counts went with that replaced pod.
- The other restart counts (etcd, kube-apiserver, Cilium, cainjector, webhook: exit 255 Unknown at
  2026-12-08 09:02 CET) are the minikube container restarting then, not suspend.
- Follow-up 2026-12-15: the cert-manager webhook's serving certificate (a 7-day leaf from its CA Secret, which
  is valid until 2027-10-28) expired at 09:03 CET. It was issued when the pod started (2026-12-08 09:02 CET) and
  never renewed: the renewal timer runs on the monotonic clock, which a week of nightly suspends held back. Every
  Certificate apply then failed ("x509: certificate has expired"), so `deploy` stopped in gateway.apply.
  `kubectl rollout restart deploy/cert-manager-webhook` issued a new leaf (valid until 2026-12-22). Not fixed yet:
  it recurs about a week after a webhook start on a laptop that suspends.
- Fix (the user chose it over a longer leaf, which only postpones, and a check in `deploy`, which misses the time
  between deploys): CronJob `ingress-basic/cert-manager-webhook-restart` (`pki.webhook_restart_manifests`, applied
  with the issuer by provision-cluster) runs `kubectl rollout restart deployment/cert-manager-webhook` Monday and
  Thursday 08:00, so the leaf is never older than 4 days. A run missed during a suspend runs at the resume. With 1
  replica the rollout surges (25% rounds to maxSurge 1, maxUnavailable 0): no gap; a server dry-run of a
  Certificate right after it passed. A Role limits it to get/patch on that one Deployment. Image
  registry.k8s.io/kubectl (kubectl only), 32Mi/64Mi, a few seconds twice a week. Checked: no other component is
  exposed this way: every stored certificate is valid for months or years and renewed by wall-clock checks, the
  webhook's 7-day leaf is the only in-memory certificate, and in a week of suspends nothing else failed or restarted
  except the cert-manager controller (by design).

## Prototype: security header defaults at the edge, by hand (podiumd-tests, 2026-12-14)

podiumd-tests' request (its `docs/handoff/podiumd-minikube.md`, 556d4cb): a pentest of an estate found `/media/` files
without CSP, X-Frame-Options, Referrer-Policy and Permissions-Policy. helm-charts #618's ResponseHeaderModifier can
only overwrite, which would replace the apps' own policies. Applied by hand at 17:23 CET, not in `gateway.py`:
SnippetsFilter `ingress-basic/security-header-defaults` (maps on `$upstream_http_*` in http, `add_header ... always`
and `proxy_hide_header X-XSS-Protection` in each location), as an ExtensionRef on every HTTPRoute except
hr-office-addin (its task pane must stay frameable).
- Review: the first design added X-Frame-Options SAMEORIGIN to Keycloak's `login-status-iframe.html` and
  `3p-cookies/step1.html`, which keycloak-js frames from other origins (they send a CSP without frame-ancestors and no
  X-Frame-Options). Final rule: frame default only when the app sent neither X-Frame-Options nor any CSP.
- nginx accepts it; the maps are included once; each location keeps its HSTS/nosniff add_header beside the snippet
  (nginx inherits add_header only into a level that defines none).
- podiumd-tests: test_security_headers 15 -> 60 xpassed, 50 -> 5 xfailed (left: PABC's page CSP, the add-in route);
  login/SSO/Open Inwoner policy tests 54 passed.
- Stays on minikube until the user decides on `gateway.py` and the estates. A deploy re-applies the routes and drops
  the ExtensionRefs; the SnippetsFilter stays. Open Zaak sends Referrer-Policy twice from its own nginx (not the edge).
- 2026-12-15: the integration team keeps it (podiumd-tests handoff 1809931c; helm-charts is asked to ship it with
  the chart). Moved into `gateway.py` (`security_headers_manifest`, ExtensionRef on every route except
  `FRAMED_SERVICES`, the Office add-in), so a deploy keeps it, until the podiumd chart renders it. A deviation from
  ExternalsPodiumD and podiumd-infra until then. `edge_access.snippets` and `extension(name)` are now shared by the
  allowlist and the defaults. The filter does not need the geoip2 data plane, unlike the allowlist.
- 2026-12-15: aligned with helm-charts #831 (open), which does not render it from the chart: its
  `migrate-gateway-security-headers.py` writes the same SnippetsFilter into each environment's `ssl-gateway.yml`.
  So minikube keeps its own copy for good, as the estates will. Map variables renamed `$ptest_*` -> `$podiumd_*` and
  the Office add-in matched by the Service name prefix `zgw-office-addin` (`OFFICE_ADDIN_PREFIX`), both as #831.
  Applied on minikube: filter Accepted, the edge's nginx.conf uses `$podiumd_frame_options`, headers unchanged.
- 2026-12-15: the Office add-in's route refers to its own SnippetsFilter `security-header-office-addin`, as helm-charts
  #834 (draft, stacked on #831; zgw-office-addin-7): `Content-Security-Policy` with `frame-ancestors` 'self' and the
  Office on the web hosts, `Referrer-Policy` and a short `Permissions-Policy`, each only where the app sent none, and
  the app's `X-Frame-Options` hidden. Own `$podiumd_addin_*` variables: nginx map variables are global, a second
  definition fails the config. `security_headers_manifests` returns both filters from one table.
- 2026-12-15: every Django app's `/admin` behind the admin allowlist, as helm-charts #836 (podiumd-chart-60,
  `migrate-gateway-admin-allowlist.py` DJANGO_SERVICES): objecten, objecttypen, openformulieren, openinwoner,
  openklant, opennotificaties, openvtb and referentielijsten added to `edge_access.ADMIN_PATH_SERVICES` (which had
  podiumd-infra's openzaak, openarchiefbeheer, openbeheer, omc and keycloak-service). The rule is the same as
  #836's: a PathPrefix /admin copy of the `/` rule with the allowlist's ExtensionRef first.
  Live: objecten, objecttypen, opennotificaties and referentielijsten got no /admin rule, because the chart's
  Ingresses route to the app's own Service (`objecten`), not to an `-nginx` one as the estates' gateway files do.
  `guard` now compares the name without "-nginx".

## WAF: port 80 redirects to https, no nginx version (2026-12-16)

podiumd-tests' smoke tests (`tests/smoke/test_web_security.py`, handoff 8c4a99f6) failed on every public host:
`http://openinwoner.local/` answered 200 with the session cookie, and every response had `Server: nginx/1.30.6`.
ExternalsPodiumD's edge, probed read-only (test-ita, test-contact): the Application Gateway itself answers port 80
with `301` to `https://$host$request_uri` (`Server: Microsoft-Azure-Application-Gateway/v2`, also for a POST),
and its https answers carry `Server: nginx` without a version. The WAF (`waf.py`) now does the same: its port-80
server only redirects (nothing reaches NGF; `_location` lost its http variant), and `server_tokens off`. The
older note "HTTP keeps working, as in ExternalsPodiumD (no redirect)" (Traefik era) was wrong for the estate.
`test_waf_mtls`'s forged-headers-over-http test now expects the redirect.

## Open Archiefbeheer on podiumd<4.11 (4.10.4 fresh install, 2026-12-16)

Scenario 3 of the 4.10.4 test plan (fresh install of combined 4.10.4 15c5f8a0) showed that values.yaml had
become 4.11-only for Open Archiefbeheer since ac0d875/4ed3d53: its pods waited on the missing ConfigMap
`openarchiefbeheer-podiumd-settings`, PYTHONPATH no longer reached the chart's `openarchiefbeheer-patches`
(Open Archiefbeheer 2.0.0's patch), the image default `conf.docker` replaced our no-2FA module, and the config Job
failed on `external_registers.openproduct` ("Extra inputs are not permitted"; 2.2.0 requires it, 2.0.0 rejects
it). `manifests.oab_patches_for_settings` adapts the render when it has `openarchiefbeheer-patches` but not
`openarchiefbeheer-podiumd-settings`: the settings volume points at the patches, mounted at
`/opt/podiumd-patches` on PYTHONPATH, `DJANGO_SETTINGS_MODULE` is `openarchiefbeheer.conf.docker_no2fa`, and
openproduct is dropped. Fixed live first (rev 1 by hand, then rev 2 through the fixup); our
`openarchiefbeheer-create-superuser` Job, timed out meanwhile, was recreated by hand. `ingress_hosts` moved
to `hosts.py` to keep `manifests.py` within 1000 lines. Also seen: on a fresh install `openzaak-config` failed 4
times with "Realm does not exist" until the podiumd realm import completed, then succeeded (Job backoff).
Then scenario 2's fresh 4.9.6 showed the same stall with neither ConfigMap (4.9.6 has no patches): the volume now
points at `openarchiefbeheer-patches` with `optional: true`, an empty directory on PYTHONPATH where the chart has
none. Fixed live first, as before. Also on that fresh 4.9.6: post-install hook `referentielijsten-config` used its
6 retries before Keycloak was ready (rev 1 failed); the rerun (rev 2) passed.

## podiumd's own extraEnvVars first; ZAC seed Job waits out 403 (helm-charts #855, 2026-12-21)

podiumd-tests asked for a fresh 4.10.4 install and an upgrade to combined 4.11 fa0aff59, which has helm-charts
#855 (redis-ha password, IN-3964). #855 gives every Maykin app's `extraEnvVars` `REDIS_PASSWORD` and the Redis
addresses with it, and its validations fail the render when an environment's own list lacks them (Helm replaces
lists). Our `values.yaml` replaced podiumd's list for openzaak, openinwoner, openarchiefbeheer, openformulieren and
openvtb, and repeated podiumd's items by hand (CELERY_MAX_AGE, UWSGI_HOOK_MASTER_START, Open VTB's
NOTIFICATIONS_SOURCE). `chart.with_podiumd_env` now puts the selected release's own entries of each app's list
before ours, ours winning per name; `releases.releases` and the umbrella render (`deploy.Options.render`, used by
`replicas`) both pass that. So the copies are gone and a podiumd change to these lists needs no edit here. On
4.10.4 this adds podiumd's OPENZAAK_PORT, OPENVTB_PORT and Open Archiefbeheer's PYTHONPATH, which our lists had
dropped (the PYTHONPATH value equals what `oab_patches_for_settings` sets). The 4.11 guide's B2 row instead asks
each environment to repeat the chart's entries by hand: reported to podiumd-tests as a finding.

`zac.brpApi.logLevel` INFO -> WARNING: fa0aff59's validations refuse INFO with protocollering on until ZAC 5.14
(guide B2). The render of fa0aff59 with `--full` passes (46 REDIS_PASSWORD entries).

The `zac-productaanvraag-zaakafhandelparameters` Job ran out of its 6 retries on a fresh 4.9.6: ZAC answers 403
until `pabc-keycloak-groups-job` has mapped group beheerders (about 8 minutes). The seed script now logs in again
every 10 s while ZAC answers 403 on its first beheer call, within the Job's 1800 s deadline (as it already waited
for ZAC's version). podiumd-infra's `seed-zac-zaakafhandelparameters.sh` runs by hand and has no retry.

Live (2026-12-21): fresh 4.10.4 (rev 2, 17:08 CET), then combined 4.11 61b551e7 (#855, #854) with guide D1-D3 (rev 3,
17:51 CET). The first D2 run failed before any upgrade: `hosts.chart_hosts` and `provision.chart_images` rendered
the umbrella chart without the merged lists. `releases.umbrella_template` is now the one umbrella render (also
`Options.render`). Dropping Open VTB's NOTIFICATIONS_SOURCE lost it on 4.10.4 (podiumd 4.10.4's list lacks it;
podiumd-tests' test_open_vtb_publishes_to_open_notificaties): kept for podiumd<4.11. Guide D1's Job 01 in
61b551e7 fails with `syntax error at or near "s"`: helm-charts 5552bf31 put `ZAC's` in a single-quoted
RAISE EXCEPTION literal (fix `ZAC''s`; reported via podiumd-tests); rerun with the fix: 1 reference backed up and
restored by Job 02. Redis refuses commands without the password (NOAUTH); minikube runs redis-ha at 1 replica, so
no sentinels. Frank!Gateway at 1 replica: the new inway and outway pods passed wait-for-etcd just before the
etcd-auth Job restarted etcd-0, and each restarted twice (outway: etcd host not resolvable; inway: liveness on
9080) while the old pods served until the new ones were Ready.

## helm-charts combined 4.10.5 on minikube (2026-12-22)

podiumd-tests asked for a 4.10.5 test round: a fresh published 4.10.4 (rev 1, plus the fresh install's
second pass with KISS's website, rev 2; 1277 s), then an upgrade to verify/combined-4.10.5-open-prs
8d15d70b (rev 3, 542 s, podiumd helm upgrade 442 s). The branch moved twice during the round (09080f74,
3729b568, 8d15d70b). 8d15d70b brings redis-operator 0.28.1 (#868), whose CRDs the chart's
`scripts/install-redis-operator-crds.sh --context minikube` applies before the upgrade (dry-run first).

- The operator restarted redis-ha-0 once. openarchiefbeheer-worker, openinwoner-worker,
  openinwoner-celery-monitor and openklant-worker restarted 1-2 times while Redis was down, then ran.
- The realm import Jobs ran keycloak-config-cli 6.6.0-26.8.1 with its new java command
  (`-Dpolyglot.engine.userResourceCache=/tmp/graalvm`) against Keycloak 26.8.3, before the operator
  rolled keycloak-0 to 26.8.4; no AccessDenied or GraalVM errors.
- The KISS sync CronJobs run at :15 from 06 to 14 on weekdays, so a Job created from each checked
  kiss-elastic-sync 3.3.0 (all three indexed).
- frankgateway-inway-seed and -outway-seed each failed once with APISIX's 503 "has no healthy etcd
  endpoint available" while etcd restarted; the retry passed (as on 2026-12-21).
- Later heads, each a plain upgrade on podiumd-tests' request: 5bb4481c (rev 4: Keycloak and operator
  26.8.4 on rebuilt digests, api-proxy `resolver ... ipv6=off` (#869), Open Zaak
  `CELERY_RESULT_BACKEND=disabled` and `UWSGI_HARAKIRI=120` (#870)), d4e1b40d (rev 5: #874 api-proxy
  upstream blocks with `server <host> resolve`, nginx 1.31.11) and a67cf3cf (rev 6: #874 closed, #875
  reverts #869). minikube's api-proxy never logged the IPv6 "Network is unreachable" lines #869 fixes.
- A re-run of the realm imports against Keycloak 26.8.4: the Jobs are gone after their TTL, so copies
  come from `helm get manifest`; keycloak-config-cli skips an unchanged realm by its checksum (1.5 s),
  so a full import needs `IMPORT_CACHE_ENABLED=false` (2.8 and 5.7 s, no errors).

## helm-charts combined 4.11.0 74b76d36 on minikube (2026-12-23)

podiumd-tests' 4.11 round (kees00 out): reset-namespace and a fresh published 4.10.4 with `--full` (revisions 1-2,
1265 s, 10:33-10:56 CET), their baseline, then an upgrade to verify/combined-4.11.0-open-prs 74b76d36 with the
guide's manual steps.

- 74b76d36's podiumd makes each Maykin app's `extraEnvVars` its template `podiumd.appExtraEnv`, which merges
  `podiumdEnvVars` with the environment's `extraEnvVarsAppend`; validations.yaml fails the render on an own list.
  `chart.with_podiumd_env` now moves our list to `extraEnvVarsAppend` and sets `extraEnvVars` to podiumd's
  template: Helm merges our chart's values.yaml under the override, so leaving the key out keeps our list.
  The plain-list merge stays for podiumd<4.11. On the pods: PYTHONPYCACHEPREFIX, REDIS_PASSWORD and
  UWSGI_HOOK_MASTER_START on all five apps.
- A1: nothing to do, the CRDs of redis-operator 0.28.1 (2026-12-22) have the field. C8: skipped, the
  abonnement exists (`openinwoner`). D1: Job 01 backed up 1 NIET_ONTVANKELIJK reference and removed 26 that
  Open Zaak does not know. D3: Job 02 restored 0: configuration 1 already held the backed-up omschrijving.
- Revision 3 failed after 15 minutes: the post-upgrade hook frankgateway-inway-seed got 503 from the old
  inway, and the new gateway pods waited in wait-for-etcd for `/podiumd/etcd-ready`, which etcd did not hold
  although frankgateway-etcd-auth had completed (its log gone after its 600 s TTL). etcd logged one "invalid
  auth token" 13 s after the restart the Job's own StatefulSet patch caused, then nothing. Likely the Job
  reused its root token after that restart; cause unproven, reported via podiumd-tests. A rerun of the Job
  wrote the key; a copy of a Helm Job lacks Helm's ownership annotations, so delete it before the next
  upgrade. Revision 4 (454 s) then passed.

## Retest of #854 and #880: 4.10.5 to combined 4.11.0 c95a4e19 (2026-12-23)

Guide 4.10.5-to-4.11.0. Fresh published 4.10.5 (revisions 1-2, 1523 s), then A1 (nothing: NGF runs with
`--snippets`), C2 (no own changes; `updateExistingVersions` as a one-off `--set` in the D2 deploy: version 2
equals the 4.11 chart's schema), C8 (skipped, the abonnement exists), D1-D3 and E8.

- #854: frankgateway-etcd-auth ran through by itself (turned authentication on, moved the peer URL to TLS,
  restarted etcd-0, 2.5 minutes); no manual rerun.
- #880: the seeds are plain Jobs `frankgateway-<class>-seed-3`, done 4 minutes into `helm upgrade`; the 4.10
  ConfigMaps `frankgateway-<class>-seed` deleted with the guide's command.
- `helm upgrade podiumd` took 648 s, its last 7 minutes the sub-chart `<app>-config` post-upgrade hooks one
  after another: values.yaml sets `<app>.configuration.job.enabled: true` (podiumd-chart-50; podiumd 4.11's
  default is false, ExternalsPodiumD sets none). To remove; the deploy's ZAC hold matches `openzaak-config` by
  its exact name, and the plain Job is `openzaak-config-<revision>`.
- The Keycloak operator's keycloak-update-job pod ran past its deadline: pulling keycloak 26.8.4 waited 3m51s
  on the busy node. The operator rolled keycloak-0 anyway. A minikube timing issue, not one of the estates.
- Retest 2, a fresh install of c95a4e19 (revisions 1-2, 1259 s): etcd-auth found TLS peer URLs from the
  start and turned authentication on without a restart; the seeds completed 2 minutes into `helm install`
  (the outway seed retried twice on 503 while the outway started). The install's last 8 minutes were the
  same sub-chart hooks.

## #884 round: 4.10.5 to combined 4.11.0 3cf6faee (2026-12-23)

Combined 4.11.0 3cf6faee carries #884 (Frank!Gateway without etcd, Admin API, seed Job and dashboard; #854,
#880 and #798 out). Fresh published 4.10.5 (revisions 1-2, 1256 s with the reset), then A1 (nothing), C2 (no
own changes; one-off `updateExistingVersions` in D2: version 2 equals 3cf6faee's schema), C10, D1-D3, E10.

- #884's validation fails while `frankgateway` sets `etcd`, `admin` or `dashboard`; 4.10 needs the admin
  keys. `chart.with_podiumd_frankgateway` nulls the frankgateway keys podiumd's values lack. Null, not left
  out: the umbrella render takes this chart's values.yaml as defaults, so the first D2 failed at render.
- The combined guide's B2 now refuses `zac.brpApi.logLevel` other than "OFF" with protocollering on; ours was
  "WARNING" (as kees00's). Now podiumd's default "OFF", the same in 4.10.5.
- C10: etcd's routes equal the seed ConfigMaps. The guide's snippet always shows a `< ` line (etcdctl lists
  the directory key `/frankgateway-<class>/routes/` too) and fails in jq for a class without a seed
  ConfigMap; reported via podiumd-tests.
- D2 (revision 3): 498 s, `helm upgrade podiumd` 359 s; the c95a4e19 upgrade took 732 s. The difference is
  the plain `<app>-config-<revision>` Jobs (a455559) instead of sequential sub-chart hooks. D1 backed up 1
  reference, D3 restored 0 (configuration 1 kept it).
- E10: both gateway pods Ready, tests/test_frankgateway, test_waf_mtls and test_bag_mock pass; deleted PVC
  `data-frankgateway-etcd-0` and the seed ConfigMaps (no seed Jobs were left).
- Then a fresh install of 3cf6faee (revisions 1-2, 999 s, 1037 s with the reset; c95a4e19's took 1259 s):
  `helm install podiumd` 514 s, the second pass 208 s. No etcd, no seed objects; the gateway tests pass.

## Kibana on again; monitoring-logging 1.0.19 (2026-12-24)

podiumd-tests asked for this on behalf of the integration team: minikube runs every PodiumD component.
b3aaf64 turned Kibana off because no test used it. That reason is gone: podiumd-tests'
`test_kibana_is_available` skips without Service `kiss-kb-http`, and known issue kiss-9 needs a running
Kibana. ExternalsPodiumD and podiumd-infra both run Kibana (chart default `eck-kibana.enabled: true`).
`values.yaml` now leaves it at the chart default, with the chart's 2Gi request and limit.

- Deploy `--full`, podiumd revision 3 (combined 4.11.0 3cf6faee). Kibana `kiss` was green on 8.19.27
  3 minutes after the upgrade started.
- monitoring-logging revision 3 = helm-charts `feature/monitoring-logging-1.0.19` eb77f09b
  (`.chart-sources/monitoring-logging-eb77f09b`; #822 #828 #829 #758 and the NGF dashboard). `helm upgrade`
  68 s. Grafana no longer logs the missing `frankgateway-alerts` file.
- Still to do: Kibana's footprint (idle, after a login and a Discover query, startup time) and capacity
  settings, before and after.

### Kibana footprint trials

Each trial on a fresh pod (the live Kibana resource patched): start, 240 s, then a login, the Discover
page with its 187 bundles (15 MiB), and 5 Discover searches over the logs sample data (500 hits and a
histogram each), then 3 minutes idle. Working set without inactive file cache.

| Trial | Startup | Before load | Peak | Idle after | Idle CPU | Heap used / limit |
|---|---|---|---|---|---|---|
| A chart default (2Gi) | 36 s | 661 MiB | 696 | 716 | 12 ms/s | 420 / 1120 MiB |
| B `--max-old-space-size=768` | 43 s | 631 | 663 | 684 | 11 | 413 / 864 |
| C 640 | 38 s | 629 | 680 | 689 | 13 | 412 / 736 |
| D 640, telemetry and newsfeed off | 49 s | 624 | 668 | 683 | 10 | 433 / 736 |

The live heap is about 420 MiB of plugin state, so a cap cannot go much lower. B saves about 30 MiB;
C and D add nothing beyond the noise. Applied: B, plus a 768Mi request (chart 2Gi; the request
reserves scheduling room on the node, which it does not use). Telemetry and newsfeed stay as the
estates have them. Turning off plugins (Kibana 8.19 has an `enabled` flag on about 70) would drop
functionality, so not done. Startup varies between 36 and 49 s and does not follow the setting.
Proposal for helm-charts (via podiumd-tests): the chart's 2Gi request is about three times what
Kibana uses at idle.

## ZaakBrug on podiumd 4.11 (helm-charts #851, combined 1966c9af)

#851 (fafd2084) makes ZaakBrug's console loginless and unexposed. The render fails on
`zaakbrug.ingress.enabled` and on a Frank!Gateway route to ZaakBrug with `*` in a path. NetworkPolicy
`podiumd-zaakbrug` lets only frankgateway pods reach port 8080. Neither reference has a Frank!Gateway
route to ZaakBrug yet: podiumd-infra main and its 4.11 branches, and ExternalsPodiumD, still use a
console host with OAUTH2. The user chose the inway.

- `templates/zaakbrug/ingress.yaml` is gone, and with it HTTPRoute hr-zaakbrug and zaakbrug.local.
  Our own Ingress template would have passed the chart's check; the NetworkPolicy would have blocked it.
- Console SSO `environmentVariables` removed; Keycloak client zaakbrug `enabled: false`.
- Inway route `zaakbrug-soap`: the 7 translate endpoints (v1 3, v2 4) under `/services/`, where
  Frank serves its WebServiceListeners (`/services/translate/...` answered 405 to a GET,
  `/translate/...` 404). The consumer auth is the same as /echo/* (`partner-a`). The proxy/,
  replicate/ and routing/ endpoints are not routed.

## #886, #890, #896 and #897 on minikube (2026-12-28/29)

For podiumd-tests, combined 4.11.0 (`verify/combined-4.11.0-open-prs`):

- #886 (Kibana requests 1Gi, V8 heap cap 768): upgrade to f4ebbdeb, rev 5. Our `values.yaml` request of
  768Mi would hide the chart's 1Gi, so this deploy passed
  `--set podiumd.kiss-eck.eck-kibana.podTemplate.spec.containers[0].resources.requests.memory=1Gi`.
  Helm applies `--set` to the `--values` base, so a list index keeps the rest of the container entry.
  deploy refuses `--set-json`. podiumd-tests' checks passed, with a peak of 835Mi of the 2Gi limit.
- #890 (PABC waits with `reportportal/k8s-wait-for:2.1.7`): fresh 20bdde8f, which also brings ZAC chart 1.0.427
  (ZAC 5.14.0, pulled into the chart source's `charts/`). On both revisions `pabc-wait-for-migrations` blocked until
  Job `pabc-migrations-<rev>` completed. PABC was Ready about 45 s later, with 0 restarts.
- #896 (Keycloak import Jobs wait for the operator SA): fresh cd8fa9f4. Init container `wait-for-operator-sa` retried
  26 times, 10 s apart, until Keycloak answered, then both realm imports passed on their first run.
- #897 (Job `openinwoner-configure-zaken-webhook-<hash>`, podiumd-chart-69): the chart Job now creates Open Inwoner's
  abonnement on kanaal zaken. Its default `serviceIdentifier` is `notifications-api`. ExternalsPodiumD (dim1 ontw)
  names Open Inwoner's nrc service `notificaties-api`, with client `notificaties`, as our values do. So
  `values.yaml` sets `zakenWebhookJob.serviceIdentifier: notificaties-api`; with the default, ExternalsPodiumD's
  values fail the render (reported to podiumd-tests for helm-charts). `openinwoner.wire_notifications` no longer
  seeds podiumd-infra's abonnement when the render has the chart's Job: two managers of one callback URL undo each
  other, because the Job deletes an abonnement that no Subscription refers to. On a fresh install the Job completed
  on attempt 6. The first attempts found no service yet (`openinwoner-config` was still running), then got 403
  "Client identifier bestaat niet" until `openzaak-config` had created applicatie `notificaties`.

## #903 own keycloak-operator chart on minikube (2026-12-30)

- helm-charts #903 replaces the adfinis keycloak-operator subchart with
  `charts/podiumd-keycloak-operator` (alias keycloak-operator), whose
  values.schema.json rejects adfinis keys. Our only one,
  `enableServiceMonitor: true`, failed the render: "additional properties
  'enableServiceMonitor' not allowed". Removed from values.yaml: podiumd 4.10.0
  and later default it to true themselves (as ExternalsPodiumD), and #903's chart
  has the ServiceMonitor RBAC built in (ClusterRole
  `<release>-keycloak-operator-servicemonitor-view`). Only podiumd 4.9.4
  (default false) loses the Role, so the operator gets a 403 on ServiceMonitors there
  with the metrics profile on.
- `chart.with_podiumd_frankgateway`'s null trick does not work here: Helm 3
  validates a null key against the subchart schema, in the podiumd release and
  in the umbrella render alike.
- Fresh install of combined 8ae55d13: 967 s, rev 2. The operator tuning
  (`manifests.tune_keycloak`) still lands on Deployment keycloak-operator. The master
  import's keycloak-config-cli got one HTTP 401 and retried by itself after 5 s
  (#901 dropped from that combined branch).
- podiumd-tests' smoke on 379b75b7 found no Open Notificaties abonnement with
  send_cloudevents for OMC (`test_omc_receives_the_cloudevents_of_berichten`).
  Neither the chart nor we created it; the 4.11.0 upgrade guide makes it a manual
  step C (ExternalsPodiumD: by hand), and podiumd-infra seeds it
  (`seed.omc_berichten`, 571a106). Ported as `podiumd_minikube.omc`, run after
  the readiness wait when OMC, Open VTB and Open Notificaties run: callback
  `https://omc.local/Events/Listen`, filter `nl.overheid.berichten.`, Bearer HS256
  JWT from OMC's own ConfigMap/Secret `omc`, valid a year, renewed 30 days before
  `exp`. Live: created abonnement 76c849bc, second run left it alone.
  `kube.django_shell` and `kube.secret_data` replace the copies in
  `openinwoner` and `keycloak`.

## #906 PABC seed marker on minikube (2026-12-31)

podiumd-tests' test plan for helm-charts #906 (podiumd-chart-77), run on combined 4.11.0 builds:

- Upgrade 379b75b7 -> 3cd827bc (rev 3) failed outside PABC: d7fe14ae gave the
  keycloak-operator Deployment `strategy: {type: Recreate}`, but the live Deployment
  kept the API server's defaulted `rollingUpdate` (no field manager owns it), so
  server-side apply sent both and was refused ("spec.strategy.rollingUpdate:
  Forbidden: may not be specified when strategy `type` is 'Recreate'"). The one-shot
  Jobs, which we apply before `helm upgrade`, ran anyway: pabc-seed-3 "adopt" kept
  podiumd-tests' PABC UI edit. After `kubectl delete deploy keycloak-operator`,
  rev 4 went through ("seeded already: skip"). helm-charts fixed it in e2f83310
  (RollingUpdate, maxSurge 0, maxUnavailable 1); 09e3502c as rev 5 switched without
  error and re-seeded on a changed marker.
- Reset + fresh install of 09e3502c: one seed (pabc-seed-1 waited 3.5 min for
  pabc-migrations-1, "seeded before: none"), no repeat of the 68e37dfb race.
- Helm deletes the previous revision's pabc-seed-<rev> Job on the next upgrade (the
  name changes per revision), so its `ttlSecondsAfterFinished` never applies; the
  fresh install's second pass removed pabc-seed-1, and its log came from Loki
  (`{namespace="podiumd", pod="pabc-seed-1-..."}` via port-forward to
  `svc/monitoring-logging-loki`).
- A killed deploy leaves `.minikube-lock` behind; `cluster-lock break --yes` after
  checking its PID is gone.

## #904/#906/#907 retests on minikube (2026-12-31 afternoon)

- 00f16bb3 (#907 redis-ha zone spread): both spread items on the RedisReplication and,
  with `replicas on`, on StatefulSet redis-ha-s; all pods Ready without a zone label.
- dddc04d4: PABC seed "adopt" on a dropped marker; the master import Job hung in
  Init:Error (frontendUrl read as ''), so the readiness wait never ended: stopped by
  hand, stale lock broken. ff877587 (eef1c401) fixed it; upgrade, frontendUrl change
  and fresh install all passed.
- `deploy --set` goes to this wrapper chart: a podiumd value needs the `podiumd.`
  prefix (`--set podiumd.keycloak.config.adminFrontendUrl=...`). Without it the
  render is unchanged and the deploy skips the upgrade without an error.
