# Memory tuning: what is set, where, and how to check it

The capacity settings that keep `--full` small (see [[laptop-resources]]).
Each one changes capacity only, never behaviour. Before changing one of these
places, or adding a component, go through the checks below; a setting that
silently drops out (a chart upgrade, a refactor) is a regression.

**Why:** the user asked (2026-10-08) for one place to repeat these checks and
prevent regressions; each setting was found and measured separately.

## Guard

`tests/test_memory.py` (part of the live suite): node within the budget
(without its reclaimable caches, `status.RECLAIMABLE_FIELDS`: dentries and
inodes, and active page cache, both freed under memory pressure; 2.5 GiB after
a full tier, 1.5 of it page cache: Alloy's tailed log files, Loki's chunks), no
container more than 20% + 64 MiB above `tests/memory-baseline.json` (each also
without its own reclaimable caches). Refresh the baseline only after an
intended change, on a settled cluster (it refuses while a container is younger
than 5 minutes), and at least an hour after podiumd-tests' full tier: warm
worker memory counts, so a baseline taken after our suite alone is too low,
and Loki holds a tier's chunks until its 2h `max_chunk_age` flush:
`pytest tests/test_memory.py --update-memory-baseline`.

## Settings

| Runtime / app | Setting | Where | Measured effect |
|---|---|---|---|
| Python bytecode (Open Zaak, Open Formulieren, Open Archiefbeheer, Open Inwoner) | `PYTHONPYCACHEPREFIX=/tmp/pycache`: their images ship no bytecode for site-packages in directories their user cannot write, so every new Python process compiled the libraries again (each Celery liveness probe) | `values.yaml` `extraEnvVars` (anchor `python-bytecode-cache`; the charts pass it to web, worker and beat) | worker probes in CPU seconds: Open Formulieren 6.3 -> 1.5 every 50 s, Open Archiefbeheer 3.5 -> 1.3 every 30 s, Open Zaak 4.1 -> 1.4, Open Inwoner 1.2 -> 0.4 every 50 s: about 0.24 of a core |
| Celery workers (Open Zaak, Open Formulieren, Open Klant, Open Inwoner incl. low-latency) | concurrency 1 | `values.yaml` `worker.concurrency`; Open Inwoner: `extraEnvVars` `CELERY_WORKER_CONCURRENCY` (its chart ignores `worker.concurrency`) | -2.3 GiB; Open Klant worker 379 -> 150 MiB |
| uWSGI (all Maykin apps) | 1 process with the image's or podiumd's threads (Objecten, Open Notificaties 4; Open Klant 4); Open Formulieren and Open Archiefbeheer (image 1 thread) 2 processes. Open Zaak: 3 processes x podiumd's 4 threads, a deviation for test speed (podiumd 2; with 1, ZAC's notification handling queued its requests: ZAC calls 8-15 s; with 2 it was the saturated component of a full tier, 3 made the tier 11% shorter for +168 MiB). Open Inwoner: 2 processes, started without its /start.sh's --lazy-apps (`manifests.fork_open_inwoner_workers`: with it each recycled worker loads the app for 11-20 s); 2 because a recycling worker first finishes its running requests, so with 1 a slow request left nothing serving; its image's 8 threads and recycle every 100 requests stay, as ExternalsPodiumD (2 threads and 1000 requests hid a hang seen on kees00) | `settings.uwsgi.processes`/`threads`; Open Archiefbeheer: `extraEnvVars` `UWSGI_PROCESSES` (its chart ignores the keys). Open VTB: also 1 replica (chart 2). Never 1 x 1: an app that calls itself would block | -1.3 GiB (4 -> 2), then web pods 3243 -> 2225 MiB (2 -> 1) |
| Elasticsearch (KISS, Open Inwoner) | heap 192m, `node.processors: 1`, `xpack.ml.enabled: false`, C1 only (`-XX:TieredStopAtLevel=1`), limit 1536Mi; the capacity variables reach ECK pod templates through `limit_runtimes` | `values.yaml` nodeSets `podTemplate` `ES_JAVA_OPTS` (one anchor); old gen peaks at 100 MiB after a full tier. KISS keeps about 600 MiB outside the heap, so 1Gi leaves too little room (it OOMKilled at 512m) | -1.2 GiB (heap 512m), then 1143 -> 862 and 955 -> 669 MiB (256m), then KISS 994 -> 697 MiB, 186 -> 60 threads (processors 1 and MALLOC_ARENA_MAX), then ML off: KISS 704 -> 669, Open Inwoner 681 -> 647 MiB (no ML native controller); launcher JVM (stays resident beside the server) `CLI_JAVA_OPTS=-Xmx32m -XX:TieredStopAtLevel=1` in `CAPACITY_ENV`: PSS 98/97 -> 76/81 MiB; heap 192m: after a full tier 581 and 570 MiB, no breaker trips; C1 only: after a full tier 607 -> 508 and 588 -> 512 MiB |
| .NET (brp-personen-mock, contact-web, ita-web, pabc, adapter) | workstation GC, no background GC, `GCConserveMemory` 7 | `manifests.CAPACITY_ENV`, added to every container by `manifests.limit_runtimes` | -0.9 GiB (workstation GC), then -0.11 GiB |
| Go runtimes with a memory limit (Grafana, Prometheus, OpenBao, etcd, Mailpit, ECK operator) | `GOMEMLIMIT` = the container's memory limit (downward API `resourceFieldRef: limits.memory`) | `manifests.limit_runtimes`, for every container with a memory limit (other runtimes ignore it) | Tempo (since removed) under a full tier: OOMKilled twice at 256Mi without it, peak 156 MiB and no restarts with it |
| glibc malloc (Python, JVM, .NET; musl images ignore it) | `MALLOC_ARENA_MAX=2` | `manifests.CAPACITY_ENV` | after a full tier: containers 12884 -> 12466 MiB; Open Formulieren worker -98, Open Zaak worker -83, the 23 Maykin containers -294 MiB |
| Go: transparent huge pages (host THP `always`) | `GODEBUG=disablethp=1` | `memory.GO_NO_HUGE_PAGES`, in `CAPACITY_ENV` and `provision.CONTROL_PLANE_ENV` (kube-apiserver, etcd, kube-controller-manager, kube-scheduler); containerd and the kubelet through a systemd drop-in (`provision.tune_node_services`) | released heap stayed charged in partly freed 2 MiB pages: 514 MiB over all containers plus 230 on kube-apiserver; 82 MiB after. kubelet, containerd, kube-scheduler: anonymous 156/154/39 -> 142/135/32 MiB |
| Control plane (kube-apiserver, etcd, kube-controller-manager; static pods, no memory limit) and the node's kubelet and containerd | `GOGC=50`; kube-apiserver `GOGC=25` and `GOMEMLIMIT=1200MiB` | `provision.CONTROL_PLANE_ENV` per pod, applied by `provision.tune_control_plane`, run by `start_node` (provision-cluster and start-cluster): minikube start rewrites `/etc/kubernetes/manifests`; kubelet and containerd: `provision.NODE_SERVICE_ENV` in the systemd drop-in of `tune_node_services` | after a full tier: kube-apiserver 913 -> 400 MiB, etcd 159 -> 90 MiB (GOGC); kube-apiserver after deploys 1097-1554 -> at most 757 MiB RSS (GOMEMLIMIT; live heap 450-540 MiB). 700MiB was too low: at a 500 MiB live heap the GC ran 6 times a second, about 3 cores all day; the limit must exceed 1.5x the live heap. kubelet 160 -> 110, containerd 147 -> 89 MiB anonymous (GOGC, 30 minutes after restart). kube-apiserver GOGC 25: after a full tier 1047 -> 526 MiB working set, RSS 1163 -> 606 (part of it the restart: live heap 572 -> 325 MiB), heap goal 1.26x live, 3 GC cycles a minute idle, tier 10m36s -> 10m43s |
| APISIX (Frank!Gateway outway) | 2 nginx workers | `CAPACITY_ENV` `APISIX_WORKER_PROCESSES` (`auto` started 25) | -0.45 GiB |
| nginx sidecars (Maykin apps, ZAC, Open Beheer; nginx-unprivileged images) | `NGINX_ENTRYPOINT_WORKER_PROCESSES_AUTOTUNE=1`: workers from the CPU limit, else the cpuset (`worker_processes auto` counts the host's 24 CPUs) | `manifests.CAPACITY_ENV`; the entrypoint needs a writable `nginx.conf`: podiumd's api-proxy (read-only ConfigMap) gets `worker_processes 1` from `manifests.limit_nginx_workers` | 7 sidecars 24 -> 8 workers, api-proxy 24 -> 1; all nginx workers 212 -> 79, PSS 264 -> 148 MiB at 102 workers (right after the restart) |
| ZAC (WildFly bootable jar) | `-Xms64m -Xmx768m`, G1 with `-XX:G1PeriodicGCInterval=60000 -XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30`, `-XX:TieredStopAtLevel=1` | `values.yaml` `zac.javaOptions` (`_JAVA_OPTIONS`) | 1056 -> 882 MiB (heap 555 -> 390 committed). Not the serial GC: it kept the heap near -Xmx (+133 MiB). C1 only: 821 -> 737 MiB (code cache 31 -> 11), ZAC tests a few hundred ms slower per tier |
| ZaakBrug (Frank!Framework, Tomcat) | `frank.memory` 128M-640M, G1 with `-XX:G1PeriodicGCInterval=60000 -XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30`, `-XX:TieredStopAtLevel=1`, 768Mi/1536Mi; G1 must be set: JVM ergonomics picks the serial GC below a 1792 MiB limit | `values.yaml` `podiumd.zaakbrug.frank` (`javaOpts`) and `resources` | chart Xms=Xmx=4G (ontw idles at 3388 MiB) -> 676 MiB; at 640M (user's call) with the serial GC: it keeps its peak heap committed (free ratios do nothing without a full GC; 909-953 MiB after a full tier); G1 with periodic GC: 953 -> 659 MiB after a full tier |
| Keycloak (Quarkus) | `-Xms64m -Xmx512m -XX:-UseG1GC -XX:+UseSerialGC -XX:TieredStopAtLevel=1 -XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30`, on its builder init container too; 512Mi/768Mi (chart 1700Mi/2Gi), `instances: 1` | `manifests.KEYCLOAK_JAVA_OPTS` (`tune_keycloak`, `JAVA_OPTS_APPEND` in the Keycloak resource's podTemplate); kc.sh sets `-XX:+UseG1GC`, so `-XX:-UseG1GC` is required | 592 -> 416 MiB; C1 only: 551 -> 409 MiB, discovery p95 4-5 -> 7 ms; heap free ratios (the serial GC shrinks the old gen at a full GC): after a full tier 467 -> 427 MiB, old gen committed 147 -> 99 MiB |
| Keycloak operator (Quarkus, `java -jar`) | `JDK_JAVA_OPTIONS` `-Xms32m -Xmx128m`, serial GC, C1 only, 1 CPU; operator SDK reconciliation and workflow threads 2 each (default 50 each); limit 384Mi (chart 768Mi) | `manifests.KEYCLOAK_OPERATOR_ENV` (`tune_keycloak`), `values.yaml` `keycloak-operator.operator.resources` | 127 -> 54 threads, PSS 207 -> 173 MiB (heap in use about 55 MiB, metaspace 54 MiB) |
| Solr (ZAC's SolrCloud) and its ZooKeeper | Solr `-Xms64m -Xmx512m`, `GC_TUNE=-XX:+UseSerialGC -XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30 -XX:TieredStopAtLevel=1` (C1 only), 3 nodes as the chart and ExternalsPodiumD (1 node broke ZAC's indexing); ZooKeeper `ZK_SERVER_HEAP=128`, serial GC, C1 only | `values.yaml` `podiumd.zac.solr-operator`; the env through `manifests.tune_solr` into the SolrCloud's podOptions and zookeeperPodPolicy | plain Solr: 425 -> 214 MiB; heap free ratios: 3 nodes after a full tier 1006 -> 771 MiB; C1 only: after a full tier 3 nodes 771 -> 648 MiB, anon about 230 MiB and 60-66 threads per node (87-92 with C2); live heap 50-52 MiB |
| monitoring-logging: components | kube-state-metrics, node-exporter, pushgateway, default rules off, as ExternalsPodiumD | `values.yaml` `monitoring-logging.kube-prometheus-stack`, `prometheus-pushgateway` | containers 1598 -> 1343 MiB; kube-apiserver unchanged (its +460 MiB comes with the CRDs) |
| monitoring-logging: Prometheus | 384Mi/768Mi, `retentionSize` 1GB, `GOMEMLIMIT` | `prometheusSpec.resources`; the operator builds its pod, so `limit_runtimes` patches the `Prometheus` resource's `containers` | 345 -> 204 MiB |
| monitoring-logging: otel-collector | limit 256Mi (chart 512Mi); `memory_limiter` is 80% of it | `opentelemetry-collector.resources` | 173 -> 43 MiB |
| monitoring-logging: Loki GC | `GOGC=50` (default 100) | `loki.singleBinary.extraEnv` | grew 202 -> 328 MiB over a day of tiers at GOGC 100; at GOGC 50, 2.3 h and a full tier after start: 260 MiB, heap in use 152 MiB, next GC at 160 MiB (the rest of the heap is in-memory chunks, not GC slack); after a full tier 362 MiB, live heap 210 -> 125 MB 85 minutes later: 42% of it is the pattern ingester (on in the chart and both estates) |
| monitoring-logging: Alloy GC | `GOGC=50`; its `extraEnv` must keep the chart's `NODE_NAME` (Helm replaces lists) | `monitoring-logging.alloy.alloy.extraEnv` | 247 MiB = 74 anon + 160 active log-file cache; GOGC trims only the anon part (settled number pending) |
| cert-manager (controller, webhook, cainjector) | `GOGC=50`, `GODEBUG=disablethp=1` | `pki.cert_manager_values` (`extraEnv`); `install_cert_manager` reinstalls when the release's values differ | after a full tier: cainjector 98 -> 44, controller 33 -> 22, webhook 38 -> 12 MiB (partly the restart) |
| Node journal (journald keeps it in `/run`, a tmpfs counted as node memory) | `RuntimeMaxUse=16M` | `provision.JOURNALD_CONFIG`, written by `tune_node_services` | 98 -> 16 MiB |
| monitoring-logging: Grafana GC | `GOGC=50` | `monitoring-logging.grafana.env` | after a full tier 239 -> 116 MiB (not scraped by Prometheus, so measured as the working set) |
| Postgres | `shared_buffers=64MB` (default 128MB): it is shmem, counted fully in the working set | `templates/postgres/deployment.yaml` args | 407 -> 367 and 387 MiB after full tiers (shmem 154 -> 88); full tier 1.015 -> 1.019 s per test, unchanged |
| monitoring-logging: Loki, sidecars | Loki 512Mi/1Gi as podiumd-infra; Grafana's and Loki's sidecars 80-96Mi/128-160Mi | `loki.singleBinary.resources`, `grafana.sidecar`, `loki.sidecar` | Loki 310 -> 210 MiB |
| kube-apiserver: CRDs | 12 monitoring-logging CRDs of kinds nothing uses are not applied; the Prometheus operator logs `not installed in the cluster` and skips their controllers | `crds.UNUSED_MONITORING_LOGGING_CRDS` | live heap 435-466 -> 401-406 MiB (the five monitoring.coreos.com ones); about 24 MiB of live heap per MiB of CRD JSON |
| Kibana (KISS, Node.js) | `NODE_OPTIONS=--max-old-space-size=768` (V8 picks 1120 MiB from the 2Gi limit); request 768Mi (chart 2Gi) | `values.yaml` `podiumd.kiss-eck.eck-kibana.podTemplate` | fresh pod, after a login, the Discover page and 5 searches, 3 min idle: 716 -> 684 MiB; 640 MiB and telemetry/newsfeed off: no further gain (live heap about 420 MiB) |
| ClamAV | EICAR-only signature database | `podiumd.clamav` + `templates/clamav` | 19 MiB instead of 973 |
| KISS contact-web | 1 replica | `podiumd.kiss.replicaCount` (chart default 2) | -0.12 GiB |
| Cilium (agent, operator) | agent and operator `GOGC=50` (`cni.GO_GC`); fixed BPF map sizes (CT TCP 65536, CT any 32768, NAT and neigh 65536, policy, LB, auth and policy stats 16384; `extraConfig` `bpf-sock-rev-map-max` 16384, not in the chart); `rollOutCiliumPods` so a config change restarts the agent; limits 512Mi/192Mi for GOMEMLIMIT; 1 operator replica (AKS 2) | `cni.values()`, the render through `manifests.limit_runtimes` (`cni.render`) | the agent's cgroup 556 -> 162 MiB (BPF maps sized from the host's 93 GiB: 420 MiB kernel memory); with CAPACITY_ENV and GOMEMLIMIT agent 126, operator 47 MiB on the spike; on the full cluster the maps (bpftool memlock) 101.7 -> 42.7 MiB, agent 465 -> 157 MiB (policy stats and sock rev maps); GOGC=50: Go heap held 163 -> 117 MiB (live 127 -> 47 at the samples), working set 241 -> 129 MiB 25 minutes after the restart (part of that is the restart itself); operator GOGC=50: 122 (2 days up) -> 49 MiB after a full tier |
| minikube node | CPUs: at most 8, a quarter of the host's (at least 2) left free (8 on a 24-CPU laptop); quota and cpuset 0-7 | `provision.default_cpus`, applied by `provision.start_node` (`MINIKUBE_CPUS` overrides): `docker update --cpus=8 --cpuset-cpus=0-7 minikube`; the quota alone still showed 24 CPUs to `nproc` (24 nginx workers) | caps CPU-scaled defaults: edge nginx 24 -> 6 workers (96 -> 54 MiB) at 6 CPUs; full tier 7:31 -> 6:36; 6 -> 8 CPUs: Kees, for podiumd-tests' parallel workers (6 workers ran the node at 434% of 600%) |

## Checks

- First `podiumd-minikube show-cluster-status`: node and containers against the
  budget and the baseline (`!` above the tolerance), and whether the cluster
  has settled.
- A GC change is measured per app after a warm-up (the suite) and 5 idle
  minutes: the serial GC suits small, low-allocation heaps (Keycloak, Solr);
  for ZAC it grew the heap.
- Every JVM: `kubectl exec <pod> -- sh -c 'tr "\0" " " < /proc/1/cmdline'` and
  its env; exactly one `-XX:+Use*GC` may be on, else the JVM does not start.
  `java -Xlog:os+container=debug -version` in the container must not say
  "disabled at kernel level": JDK 17.0.19 misses its limit on kernel 7.x.
  ZAC's heap and non-heap: WildFly management `http://<zac pod IP>:9990/metrics`
  (`base_memory_*`), e.g. from the openzaak pod with python's urllib.
- Celery: `ps`/`/proc/*/cmdline` in the worker shows `-c 1`; uWSGI: count the
  `uwsgi` processes in the web pod (master + http + 1 worker = 3; Open
  Formulieren 4; Open Archiefbeheer has no http router: 3).
- Control plane: `kubectl -n kube-system get pod kube-apiserver-minikube etcd-minikube -o jsonpath='{..env}'` shows `GOGC=50` (25 on kube-apiserver), `GODEBUG=disablethp=1` (and `GOMEMLIMIT=1200MiB` on kube-apiserver); kube-apiserver's `/metrics` `go_gc_gogc_percent` is 50, and `go_gc_cycles_total_gc_cycles_total` rises by a few per minute, not per second. kubelet and containerd: `minikube ssh -- 'sudo systemctl show -p Environment kubelet containerd'` shows `GOGC=50 GODEBUG=disablethp=1`.
- Cilium: `kubectl -n kube-system get cm cilium-config` shows `bpf-ct-global-tcp-max` 65536 and `bpf-sock-rev-map-max` 16384; `kubectl -n kube-system exec ds/cilium -c cilium-agent -- bpftool map show`: memlock summed over all maps about 43 MiB, not 100+.
- Elasticsearch: `_nodes/os` shows `allocated_processors` 1; the java process' environ has `MALLOC_ARENA_MAX=2` (ECK builds the pods, so a fixup that misses its pod templates misses them).
- .NET: the env of the five apps has `DOTNET_gcServer=0`,
  `DOTNET_gcConcurrent=0`, `DOTNET_GCConserveMemory=7`.
- Go huge pages: `AnonHugePages` in `/proc/<pid>/smaps_rollup` of a Go process is a few MiB at most; a container's `memory.current` minus `anon`+`file`+`kernel` of its `memory.stat` is the charge nothing maps.
- Per-process cost: PSS from `/proc/<pid>/smaps_rollup` (a Celery child
  100-195 MiB, a uWSGI process 160-240 MiB); per container: the working set
  from `crictl stats` (what `test_memory.py` records).
- New component: state its request/limit and settled usage in plan.md, set
  an explicit heap for a JVM, and check what it sizes from the CPU count.

Related: [[laptop-resources]], [[reference-environments]].
