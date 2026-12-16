"""podiumd_minikube.manifests: the fixups applied to helm template output."""

import json
import subprocess

from pathlib import Path

import pytest
import yaml

from podiumd_minikube import manifests
from podiumd_minikube import process
from podiumd_minikube.objects import Doc
from podiumd_minikube.objects import serialize_yaml_all

DIGEST = "a" * 64


def _docs(text: str) -> list[Doc]:
    return [doc for doc in yaml.safe_load_all(text) if doc]


def _names(docs: list[Doc]) -> list[str]:
    return [manifests.name_of(doc) for doc in docs]


def test_strip_image_digests_keeps_the_tag():
    text = f"image: repo/app:1.2@sha256:{DIGEST}\nimage: other:2\n"
    assert manifests.strip_image_digests(text) == "image: repo/app:1.2\nimage: other:2\n"


def test_images_are_unique_and_sorted():
    text = 'spec:\n  image: "b:1"\n  image: a:2\n  image: b:1\n'
    assert manifests.images(text) == ["a:2", "b:1"]


def test_images_skip_an_image_key_without_a_value():
    text = "properties:\n  image:\n    description: The image to run\n  image: c:3\n"
    assert manifests.images(text) == ["c:3"]


def test_strip_image_digests_from_a_separate_tag_field():
    text = f'repository: library/solr\ntag: "9.11.0-slim@sha256:{DIGEST}"\nimage: untagged@sha256:{DIGEST}\n'
    assert manifests.strip_image_digests(text) == (
        f'repository: library/solr\ntag: "9.11.0-slim"\nimage: untagged@sha256:{DIGEST}\n'
    )


def test_documents_record_stripped_digests_on_the_pod_templates():
    text = (
        f"kind: Deployment\nspec:\n  template:\n    spec:\n      containers:\n      - image: a/app:1@sha256:{DIGEST}\n"
        f"---\nkind: Elasticsearch\nspec:\n  image: es:8@sha256:{DIGEST}\n  nodeSets:\n  - name: default\n"
        f"---\nkind: SolrCloud\nspec:\n  solrImage:\n    repository: solr\n    tag: 9@sha256:{DIGEST}\n"
        f"---\nkind: RedisReplication\nspec:\n  kubernetesConfig:\n    image: redis:8@sha256:{DIGEST}\n"
        "---\nkind: Deployment\nspec:\n  template:\n    spec:\n      containers:\n      - image: b/app:2\n"
        f"---\nkind: Job\nspec:\n  template:\n    spec:\n      containers:\n      - image: a/app:1@sha256:{DIGEST}\n"
    )
    deployment, elasticsearch, solr, redis, unpinned, job = manifests.documents(text)
    expected = {manifests.IMAGE_DIGESTS_ANNOTATION: f"sha256:{DIGEST}"}
    assert deployment["spec"]["template"]["metadata"]["annotations"] == expected
    assert deployment["spec"]["template"]["spec"]["containers"][0]["image"] == "a/app:1"
    assert elasticsearch["spec"]["nodeSets"][0]["podTemplate"]["metadata"]["annotations"] == expected
    assert solr["spec"]["customSolrKubeOptions"]["podOptions"]["annotations"] == expected
    assert redis["metadata"]["annotations"] == expected
    assert "metadata" not in unpinned["spec"]["template"]
    assert "metadata" not in job["spec"]["template"]


def test_pinned_images_are_the_tagged_images_with_a_digest():
    text = f"image: a/app:1@sha256:{DIGEST}\nimage: b/app:2\nimage: untagged@sha256:{DIGEST}\n"
    assert manifests.pinned_images(text) == [f"a/app:1@sha256:{DIGEST}"]


def test_images_include_those_operators_start():
    text = """\
kind: StatefulSet
spec:
  containers:
    - image: "eck/operator:3"
      args:
        - --prometheus-config-reloader=reloader:v1
---
kind: SolrCloud
spec:
  solrImage:
    repository: library/solr
    tag: 9-slim
---
kind: Elasticsearch
spec:
  version: 9.2.0
---
kind: Elasticsearch
spec:
  version: 8.19.0
  image: es:8
"""
    assert manifests.images(text) == [
        "docker.elastic.co/elasticsearch/elasticsearch:9.2.0",
        "eck/operator:3",
        "es:8",
        "library/solr:9-slim",
        "reloader:v1",
    ]


def test_allow_rolling_updates_drops_required_anti_affinity_from_deployments_only():
    affinity = """
      affinity:
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution: [{topologyKey: kubernetes.io/hostname}]
          preferredDuringSchedulingIgnoredDuringExecution: []"""
    docs = _docs(f"""
kind: Deployment
spec:
  template:
    spec:{affinity}
---
kind: StatefulSet
spec:
  template:
    spec:{affinity}
""")
    manifests.allow_rolling_updates(docs)
    assert docs[0]["spec"]["template"]["spec"]["affinity"] == {
        "podAntiAffinity": {"preferredDuringSchedulingIgnoredDuringExecution": []}
    }
    assert (
        "requiredDuringSchedulingIgnoredDuringExecution"
        in docs[1]["spec"]["template"]["spec"]["affinity"]["podAntiAffinity"]
    )


def test_disable_service_links_skips_bare_jobs():
    text = """
kind: Deployment
spec: {template: {spec: {containers: []}}}
---
kind: CronJob
spec: {jobTemplate: {spec: {template: {spec: {}}}}}
---
kind: Job
spec: {template: {spec: {}}}
"""
    docs = _docs(text)
    manifests.disable_service_links(docs)
    assert docs[0]["spec"]["template"]["spec"]["enableServiceLinks"] is False
    assert docs[1]["spec"]["jobTemplate"]["spec"]["template"]["spec"]["enableServiceLinks"] is False
    assert "enableServiceLinks" not in docs[2]["spec"]["template"]["spec"]


def test_fix_up_drops_test_and_delete_hooks():
    text = """
kind: Pod
metadata: {name: grafana-test, annotations: {helm.sh/hook: test}}
---
kind: Job
metadata: {name: redis-ha-pre-delete, annotations: {helm.sh/hook: pre-delete}}
---
kind: Job
metadata: {name: migrate, annotations: {helm.sh/hook: "pre-install,pre-upgrade"}}
---
kind: Service
metadata: {name: zac}
"""
    render = manifests.fix_up(text, objecten_merged=False)
    assert [manifests.name_of(doc) for doc in render.docs] == ["migrate", "zac"]


def test_fix_up_maps_each_object_to_the_chart_that_renders_it():
    text = """---
# Source: podiumd-minikube/charts/podiumd/charts/openzaak/templates/deployment.yaml
kind: Deployment
metadata: {name: openzaak}
---
# Source: podiumd-minikube/charts/monitoring-logging/charts/loki/templates/statefulset.yaml
kind: StatefulSet
metadata: {name: loki}
---
# Source: podiumd-minikube/templates/postgres/deployment.yaml
kind: Deployment
metadata: {name: postgres}
"""
    assert manifests.fix_up(text, objecten_merged=False).charts == {
        "Deployment/openzaak": "podiumd",
        "StatefulSet/loki": "monitoring-logging",
        "Deployment/postgres": "podiumd-minikube",
    }


def _configmap(name: str, configuration: object) -> Doc:
    return {
        "kind": "ConfigMap",
        "metadata": {"name": name},
        "data": {"configuration.yaml": yaml.safe_dump(configuration)},
    }


def test_fixup_merged_objecten_removes_classic_only_settings():
    docs = [
        _configmap(
            "objecten-configuration",
            {
                "objecttypes": {"items": [{"identifier": "x", "service_identifier": "y"}]},
                "tokenauth": {"items": [{"identifier": "zac"}]},
                "zgw_consumers": {"services": [{"identifier": "objecttypen-api", "header_value": "Token self"}]},
            },
        ),
    ]
    manifests.fixup_merged_objecten(docs)
    objecten = yaml.safe_load(docs[0]["data"]["configuration.yaml"])
    assert objecten["objecttypes"]["items"] == [{"identifier": "x"}]
    tokens = objecten["tokenauth"]["items"]
    assert tokens[:2] == [{"identifier": "zac"}, manifests.REQUIRED_OBJECTTYPEN_TOKEN]
    assert tokens[2]["token"] == "self"


def test_fix_up_leaves_objecten_alone_on_the_classic_shape():
    doc = _configmap("objecten-configuration", {"objecttypes": {"items": [{"service_identifier": "y"}]}})
    render = manifests.fix_up(yaml.safe_dump(doc), objecten_merged=False)
    assert render.docs[0]["data"] == doc["data"]


def test_fix_up_splits_off_large_configmaps():
    large = {
        "kind": "ConfigMap",
        "metadata": {"name": "dashboards"},
        "data": {"x": "y" * manifests.LARGE_CONFIGMAP_BYTES},
    }
    small = {"kind": "ConfigMap", "metadata": {"name": "small"}, "data": {"x": "y"}}
    render = manifests.fix_up(yaml.safe_dump_all([large, small]), objecten_merged=False)
    assert _names(render.docs) == _names(_docs(render.manifest)) == ["small"]
    assert _names(render.large_configmaps) == ["dashboards"]


def test_trust_ca_mounts_the_ca_in_workloads_and_jobs():
    docs: list[Doc] = [
        {"kind": "Deployment", "spec": {"template": {"spec": {"containers": [{"name": "app", "env": [{"name": "SSL_CERT_FILE", "value": "/own"}]}]}}}},
        {"kind": "Job", "metadata": {"name": "openzaak-config"}, "spec": {"template": {"spec": {"containers": [{"name": "job"}]}}}},
        {"kind": "Job", "metadata": {"name": "storage-permissions-fix"}, "spec": {"template": {"spec": {"containers": [{"name": "job"}]}}}},
        {"kind": "StatefulSet", "spec": {"template": {"spec": {"volumes": None, "containers": [{"name": "db", "env": None, "volumeMounts": None}]}}}},
    ]  # fmt: skip
    manifests.trust_ca(docs)
    app = docs[0]["spec"]["template"]["spec"]
    assert app["volumes"] == [{"name": "podiumd-ca", "configMap": {"name": "podiumd-ca"}}]
    env = {item["name"]: item["value"] for item in app["containers"][0]["env"]}
    assert env["SSL_CERT_FILE"] == "/own"
    assert env["REQUESTS_CA_BUNDLE"] == "/etc/podiumd-ca/ca-bundle.pem"
    assert "truststore.p12" in env["JAVA_TOOL_OPTIONS"]
    assert docs[1]["spec"]["template"]["spec"]["volumes"]
    assert docs[2]["spec"]["template"]["spec"]["volumes"]
    assert docs[3]["spec"]["template"]["spec"]["containers"][0]["env"]


def test_serve_postgres_tls_adds_the_certificate_and_turns_on_ssl():
    postgres: Doc = {
        "kind": "Deployment",
        "metadata": {"name": "postgres"},
        "spec": {"template": {"spec": {"containers": [{"name": "postgres", "args": ["postgres"]}]}}},
    }
    other: Doc = {
        "kind": "Deployment",
        "metadata": {"name": "zac"},
        "spec": {"template": {"spec": {"containers": []}}},
    }
    docs = manifests.serve_postgres_tls([other, postgres])
    certificate = docs[-1]
    assert certificate["kind"] == "Certificate"
    assert certificate["spec"]["secretName"] == manifests.POSTGRES_TLS
    assert "postgres" in certificate["spec"]["dnsNames"]
    container = postgres["spec"]["template"]["spec"]["containers"][0]
    assert container["args"][:3] == ["postgres", "-c", "ssl=on"]
    assert container["command"][-1] == "--"
    assert "install -o postgres -m 600 /etc/postgres-tls/tls.key" in container["command"][2]
    assert postgres["spec"]["template"]["spec"]["volumes"] == [
        {"name": manifests.POSTGRES_TLS, "secret": {"secretName": manifests.POSTGRES_TLS}}
    ]
    assert manifests.serve_postgres_tls([other]) == [other]


def test_limit_runtimes_adds_capacity_env_unless_the_container_sets_it():
    docs: list[Doc] = [
        {"kind": "Deployment", "spec": {"template": {"spec": {"containers": [{"name": "app", "env": [{"name": "DOTNET_gcServer", "value": "1"}]}]}}}},
        {"kind": "CronJob", "spec": {"jobTemplate": {"spec": {"template": {"spec": {"containers": [{"name": "sync"}]}}}}}},
        {"kind": "Service", "spec": {}},
    ]  # fmt: skip
    manifests.limit_runtimes(docs)
    app = {item["name"]: item["value"] for item in docs[0]["spec"]["template"]["spec"]["containers"][0]["env"]}
    assert app == {**manifests.CAPACITY_ENV, "DOTNET_gcServer": "1"}
    sync = docs[1]["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["env"]
    assert {"name": "DOTNET_gcServer", "value": "0"} in sync
    assert docs[2] == {"kind": "Service", "spec": {}}


def test_limit_runtimes_reaches_the_containers_of_eck_pod_templates():
    docs: list[Doc] = [
        {"kind": "Elasticsearch", "spec": {"nodeSets": [{"name": "default", "podTemplate": {"spec": {"containers": [{"name": "elasticsearch"}]}}}]}},
        {"kind": "Kibana", "spec": {"podTemplate": {"spec": {"containers": [{"name": "kibana"}]}}}},
    ]  # fmt: skip
    manifests.limit_runtimes(docs)
    elasticsearch = docs[0]["spec"]["nodeSets"][0]["podTemplate"]["spec"]["containers"][0]["env"]
    kibana = docs[1]["spec"]["podTemplate"]["spec"]["containers"][0]["env"]
    assert {"name": "MALLOC_ARENA_MAX", "value": "2"} in elasticsearch
    assert {"name": "MALLOC_ARENA_MAX", "value": "2"} in kibana


def test_limit_runtimes_reaches_the_prometheus_container_the_operator_builds():
    docs: list[Doc] = [{"kind": "Prometheus", "spec": {"resources": {"limits": {"memory": "512Mi"}}}}]
    manifests.limit_runtimes(docs)
    (prometheus,) = docs[0]["spec"]["containers"]
    assert prometheus["name"] == "prometheus"
    assert prometheus["resources"] == {"limits": {"memory": "512Mi"}}
    assert {item["name"] for item in prometheus["env"]} >= {"GOMEMLIMIT", "MALLOC_ARENA_MAX"}


def test_limit_runtimes_gives_containers_with_a_memory_limit_gomemlimit():
    docs: list[Doc] = [
        {"kind": "Deployment", "spec": {"template": {"spec": {"containers": [
            {"name": "tempo", "resources": {"limits": {"memory": "256Mi"}}},
            {"name": "zac", "resources": {"requests": {"memory": "1Gi"}}},
            {"name": "own", "resources": {"limits": {"memory": "1Gi"}}, "env": [{"name": "GOMEMLIMIT", "value": "900MiB"}]},
        ]}}}},
    ]  # fmt: skip
    manifests.limit_runtimes(docs)
    tempo, zac, own = docs[0]["spec"]["template"]["spec"]["containers"]
    go = {
        "name": "GOMEMLIMIT",
        "valueFrom": {"resourceFieldRef": {"resource": "limits.memory"}},
    }
    assert go in tempo["env"]
    assert not any(item["name"] == "GOMEMLIMIT" for item in zac["env"])
    assert [item for item in own["env"] if item["name"] == "GOMEMLIMIT"] == [{"name": "GOMEMLIMIT", "value": "900MiB"}]


def test_tune_solr_sets_the_solr_and_zookeeper_jvm_env():
    provided: Doc = {"replicas": 1}
    spec: Doc = {"zookeeperRef": {"provided": provided}}
    manifests.tune_solr([{"kind": "SolrCloud", "spec": spec}])
    pod_options = manifests.section(manifests.section(spec, "customSolrKubeOptions"), "podOptions")
    assert {"name": "GC_TUNE", "value": manifests.SOLR_ENV["GC_TUNE"]} in pod_options["envVars"]
    zookeeper_env = manifests.section(provided, "zookeeperPodPolicy")["env"]
    assert {"name": "ZK_SERVER_HEAP", "value": "128"} in zookeeper_env
    assert {"name": "MALLOC_ARENA_MAX", "value": "2"} in zookeeper_env


def test_mount_zaakbrug_role_mapping_mounts_both_files_only_with_the_configmap():
    def deployment() -> Doc:
        return {
            "kind": "Deployment",
            "metadata": {"name": "zaakbrug"},
            "spec": {"template": {"spec": {"containers": [{"name": "zaakbrug"}]}}},
        }

    configmap: Doc = {"kind": "ConfigMap", "metadata": {"name": manifests.ZAAKBRUG_ROLE_MAPPING}}
    mounted = deployment()
    manifests.mount_zaakbrug_role_mapping([configmap, mounted])
    spec = mounted["spec"]["template"]["spec"]
    assert spec["volumes"] == [
        {"name": manifests.ZAAKBRUG_ROLE_MAPPING, "configMap": {"name": manifests.ZAAKBRUG_ROLE_MAPPING}}
    ]
    paths = [mount["mountPath"] for mount in spec["containers"][0]["volumeMounts"]]
    assert paths == ["/opt/frank/resources/oauth-role-mapping.properties", "/opt/frank/resources/RoutingProfiles.json"]
    untouched = deployment()
    manifests.mount_zaakbrug_role_mapping([untouched])
    assert "volumes" not in untouched["spec"]["template"]["spec"]


def test_oab_patches_for_settings_mounts_the_patches_only_before_podiumd_4_11():
    def render(*configmaps: str) -> list[Doc]:
        mount = {
            "name": "podiumd-settings",
            "mountPath": "/app/src/openarchiefbeheer/conf/podiumd.py",
            "subPath": "podiumd.py",
        }
        volumes = [
            {"name": "no2fa", "configMap": {"name": "openarchiefbeheer-no2fa-settings"}},
            {"name": "podiumd-settings", "configMap": {"name": manifests.OAB_SETTINGS}},
        ]
        containers = [{"name": "openarchiefbeheer", "volumeMounts": [mount]}, {"name": "sidecar"}]
        deployment: Doc = {
            "kind": "Deployment",
            "metadata": {"name": "openarchiefbeheer"},
            "spec": {"template": {"spec": {"volumes": volumes, "containers": containers}}},
        }
        settings: Doc = {"kind": "ConfigMap", "metadata": {"name": "openarchiefbeheer"}, "data": {}}
        registers = "external_registers:\n  objecten: {enabled: true}\n  openproduct: {enabled: false}\n"
        configuration: Doc = {
            "kind": "ConfigMap",
            "metadata": {"name": "openarchiefbeheer-configuration"},
            "data": {"configuration.yaml": registers},
        }
        return [
            deployment,
            settings,
            configuration,
            *({"kind": "ConfigMap", "metadata": {"name": name}} for name in configmaps),
        ]

    old = render(manifests.OAB_PATCHES)
    manifests.oab_patches_for_settings(old)
    spec = old[0]["spec"]["template"]["spec"]
    patches = {"name": manifests.OAB_PATCHES, "optional": True}
    assert spec["volumes"][1] == {"name": "podiumd-settings", "configMap": patches}
    web, sidecar = spec["containers"]
    assert web["volumeMounts"] == [{"name": "podiumd-settings", "mountPath": "/opt/podiumd-patches", "subPath": ""}]
    assert web["env"] == [{"name": "PYTHONPATH", "value": "/opt/podiumd-patches"}]
    assert "env" not in sidecar
    assert old[1]["data"] == {"DJANGO_SETTINGS_MODULE": "openarchiefbeheer.conf.docker_no2fa"}
    assert old[2]["data"]["configuration.yaml"] == "external_registers:\n  objecten:\n    enabled: true\n"
    oldest = render()
    manifests.oab_patches_for_settings(oldest)
    assert oldest[0]["spec"]["template"]["spec"]["volumes"][1]["configMap"] == patches
    current = render(manifests.OAB_SETTINGS, manifests.OAB_PATCHES)
    manifests.oab_patches_for_settings(current)
    assert current == render(manifests.OAB_SETTINGS, manifests.OAB_PATCHES)


def test_fork_open_inwoner_workers_starts_only_the_web_container_without_lazy_apps():
    containers: list[Doc] = [{"name": "openinwoner"}, {"name": "sidecar"}]
    web: Doc = {
        "kind": "Deployment",
        "metadata": {"name": "openinwoner"},
        "spec": {"template": {"spec": {"containers": containers}}},
    }
    manifests.fork_open_inwoner_workers([web])
    assert containers[0]["command"] == manifests.START_WITHOUT_LAZY_APPS
    assert "command" not in containers[1]
    manifests.fork_open_inwoner_workers([])


def test_start_without_lazy_apps_drops_only_that_line(tmp_path: Path):
    script = tmp_path / "start.sh"
    script.write_text(
        r"""echo "$0"
exec echo \
    --strict \
    --lazy-apps \
    --static-map /static
"""
    )
    shell, flag, command, _ = manifests.START_WITHOUT_LAZY_APPS
    ran = subprocess.run([shell, flag, command, str(script)], capture_output=True, text=True, check=True)
    assert ran.stdout == f"{script}\n--strict --static-map /static\n"


KISS_HOOK_SCRIPT = """set -e
curl -sS -k -f -X PUT \\
  "${ELASTIC_BASE_URL}/_index_template/kiss-crawler-website" \\
  -d '{
    "index_patterns": ["search-*"],
    "template": {
      "mappings": {}
    }
  }'
"""


def _kiss_hook(script: str) -> Doc:
    container: Doc = {"name": "hook", "command": ["/bin/sh", "-c", script]}
    return {
        "kind": "Job",
        "metadata": {"name": "contact-crawler-index-template"},
        "spec": {"template": {"spec": {"containers": [container]}}},
    }


def test_no_replicas_kiss_gives_new_and_existing_indexes_no_replica():
    hook = _kiss_hook(KISS_HOOK_SCRIPT)
    manifests.no_replicas_kiss([hook])
    script = hook["spec"]["template"]["spec"]["containers"][0]["command"][-1]
    assert f'"settings": {json.dumps(manifests.NO_REPLICAS)},' in script
    assert '"${ELASTIC_BASE_URL}/search-*/_settings?allow_no_indices=true"' in script
    assert script.count("curl -sS -k -f -X PUT") == 2
    assert subprocess.run(["sh", "-n", "-c", script], check=False).returncode == 0


def test_no_replicas_kiss_refuses_a_changed_template():
    with pytest.raises(process.UserError, match="index template changed"):
        manifests.no_replicas_kiss([_kiss_hook("set -e\ncurl -X PUT")])


def test_no_replicas_open_inwoner_puts_a_template_before_the_rebuild():
    rebuild = "/wait_for_db.sh\n/app/src/manage.py search_index --rebuild -f\n"
    init: Doc = {"name": "openinwoner-search-index", "command": ["sh", "-c", "retry", "/bin/bash", "-c", rebuild]}
    web: Doc = {
        "kind": "Deployment",
        "metadata": {"name": "openinwoner"},
        "spec": {"template": {"spec": {"initContainers": [init], "containers": []}}},
    }
    manifests.no_replicas_open_inwoner([web])
    script = init["command"][-1]
    put, rebuilt = script.split("\n")[1:3]
    assert put.startswith('curl -sS -f -X PUT "$ES_HOST/_index_template/')
    assert '"index_patterns": ["products", "cms_pages"]' in put
    assert rebuilt.startswith("/app/src/manage.py search_index --rebuild")
    assert subprocess.run(["bash", "-n", "-c", script], check=False).returncode == 0


def test_tune_keycloak_sets_jvm_flags_and_the_container_resources():
    resources: Doc = {"limits": {"memory": "768Mi"}}
    builder: Doc = {"name": "keycloak-builder"}
    server: Doc = {"name": "keycloak"}
    container: Doc = {"name": "operator"}
    template: Doc = {"spec": {"initContainers": [builder], "containers": [server]}}
    keycloak: Doc = {
        "kind": "Keycloak",
        "spec": {"resources": resources, "unsupported": {"podTemplate": template}},
    }
    operator: Doc = {
        "kind": "Deployment",
        "metadata": {"name": manifests.KEYCLOAK_OPERATOR},
        "spec": {"template": {"spec": {"containers": [container]}}},
    }
    manifests.tune_keycloak([keycloak, operator])
    assert {"name": "JAVA_OPTS_APPEND", "value": manifests.KEYCLOAK_JAVA_OPTS} in builder["env"]
    assert {"name": "JAVA_OPTS_APPEND", "value": manifests.KEYCLOAK_JAVA_OPTS} in server["env"]
    assert server["resources"] == resources
    assert "resources" not in builder
    assert container["env"] == [
        {"name": name, "value": value} for name, value in manifests.KEYCLOAK_OPERATOR_ENV.items()
    ]


def test_tune_kcadm_sets_kc_opts_only_in_jobs_on_the_keycloak_image():
    kcadm: Doc = {"name": "repair", "image": "quay.io/keycloak/keycloak:26.8.1"}
    config_cli: Doc = {"name": "kc-config-cli", "image": "adorsys/keycloak-config-cli:6.5.1-26.5.5"}
    job: Doc = {"kind": "Job", "spec": {"template": {"spec": {"containers": [kcadm, config_cli]}}}}
    manifests.tune_kcadm([job])
    assert kcadm["env"] == [{"name": "KC_OPTS", "value": manifests.KCADM_ENV["KC_OPTS"]}]
    assert "env" not in config_cli


def test_speed_up_keycloak_start_sets_probes_and_the_builder_cpu():
    builder: Doc = {"name": "keycloak-builder", "resources": {"limits": {"cpu": "1000m", "memory": "1Gi"}}}
    server: Doc = {
        "name": "keycloak",
        "readinessProbe": {"initialDelaySeconds": 60, "periodSeconds": 10},
        "startupProbe": {"initialDelaySeconds": 30, "periodSeconds": 10, "failureThreshold": 30},
        "livenessProbe": {"initialDelaySeconds": 120},
    }
    template: Doc = {"spec": {"initContainers": [builder], "containers": [server]}}
    manifests.speed_up_keycloak_start([{"kind": "Keycloak", "spec": {"unsupported": {"podTemplate": template}}}])
    assert builder["resources"]["limits"] == {"cpu": "2", "memory": "1Gi"}
    assert server["readinessProbe"] == {"initialDelaySeconds": 0, "periodSeconds": 10}
    assert server["startupProbe"] == {"initialDelaySeconds": 0, "periodSeconds": 5, "failureThreshold": 60}
    assert server["livenessProbe"] == {"initialDelaySeconds": 120}


@pytest.mark.parametrize(
    ("kind", "name", "container", "command", "args"),
    [
        ("Deployment", "zac", manifests.ZAC_SOLR_INIT, ["sh", "-c", "curl a || curl b"], None),
        # Open Inwoner's chart passes the script as args.
        ("Deployment", "openinwoner", manifests.OPEN_INWONER_SEARCH_INDEX, ["/bin/bash", "-c"], ["curl a"]),
        ("Job", "create-required-catalogi-job", "create-required-catalogi", ["/jobs/create.py"], None),
        # A hash-suffixed name; podiumd's realm import sets no command: the image's entrypoint.
        ("Job", "import-podiumd-realm-job-9bf0aa63b8", manifests.KC_CONFIG_CLI, [], None),
    ],
)
def test_retry_in_container_reruns_the_command_in_a_bounded_retry(
    kind: str, name: str, container: str, command: list[str], args: list[str] | None
):
    retried: Doc = {"name": container, "command": command, **({"args": args} if args else {})}
    other: Doc = {"name": "other", "command": ["sh", "-c", "curl c"]}
    doc: Doc = {
        "kind": kind,
        "metadata": {"name": name},
        "spec": {"template": {"spec": {"initContainers": [retried], "containers": [other]}}},
    }
    manifests.retry_in_container([doc])
    assert retried == {
        "name": container,
        "command": [
            "sh",
            "-c",
            f'i=0; until "$@"; do i=$((i + 1)); [ "$i" -ge {manifests.RETRY_ATTEMPTS} ] && exit 1; sleep 2; done',
            "retry",
            *(command or manifests.IMAGE_ENTRYPOINTS[container]),
            *(args or []),
        ],
    }
    assert other["command"] == ["sh", "-c", "curl c"]


def test_retry_in_container_leaves_a_command_that_retries_itself():
    retry = 'end=$(($(date +%s) + 600)); until "$@"; do sleep 5; done'
    command = ["/bin/sh", "-c", retry, "retry", "/bin/sh", "-c", "exec java -jar x.jar"]
    container: Doc = {"name": manifests.KC_CONFIG_CLI, "command": list(command)}
    doc: Doc = {
        "kind": "Job",
        "metadata": {"name": "import-master-realm-job"},
        "spec": {"template": {"spec": {"containers": [container]}}},
    }
    manifests.retry_in_container([doc])
    assert container["command"] == command


def test_retry_in_container_leaves_a_name_that_only_starts_alike():
    container: Doc = {"name": manifests.KC_CONFIG_CLI}
    doc: Doc = {
        "kind": "Job",
        "metadata": {"name": "import-podiumd-realm-jobs"},
        "spec": {"template": {"spec": {"containers": [container]}}},
    }
    manifests.retry_in_container([doc])
    assert container == {"name": manifests.KC_CONFIG_CLI}


def test_retry_in_container_keeps_set_e_of_the_script(tmp_path: Path):
    marker = tmp_path / "attempts"
    script = f"set -e; echo x >> {marker}; [ $(wc -l < {marker}) -ge 2 ]; echo done"
    container: Doc = {"name": manifests.ZAC_SOLR_INIT, "command": ["sh", "-c", script]}
    doc: Doc = {
        "kind": "Deployment",
        "metadata": {"name": "zac"},
        "spec": {"template": {"spec": {"initContainers": [container]}}},
    }
    manifests.retry_in_container([doc])
    result = subprocess.run(container["command"], capture_output=True, text=True, check=False)
    assert (result.returncode, result.stdout, marker.read_text().count("x")) == (0, "done\n", 2)


def test_ease_solr_start_sets_zookeeper_probes_and_the_solr_startup_probe():
    solr: Doc = {
        "kind": "SolrCloud",
        "metadata": {"name": "zac-solr"},
        "spec": {"zookeeperRef": {"provided": {"replicas": 1}}},
    }
    manifests.ease_solr_start([solr])
    assert solr["spec"]["zookeeperRef"]["provided"]["probes"]["livenessProbe"]["initialDelaySeconds"] == 120
    assert solr["spec"]["zookeeperRef"]["provided"]["replicas"] == 1
    assert solr["spec"]["customSolrKubeOptions"]["podOptions"]["startupProbe"] == manifests.SOLR_STARTUP_PROBE


def test_ease_solr_start_adds_the_live_node_wait_with_solrs_image():
    solr: Doc = {
        "kind": "SolrCloud",
        "metadata": {"name": "zac-solr"},
        "spec": {"solrImage": {"repository": "library/solr", "tag": "9.11.0-slim"}},
    }
    manifests.ease_solr_start([solr])
    (wait,) = solr["spec"]["customSolrKubeOptions"]["podOptions"]["initContainers"]
    assert wait["image"] == "library/solr:9.11.0-slim"
    assert 'node="$POD_NAME.zac-solr-solrcloud-headless.podiumd:8983_solr"' in wait["command"][2]
    assert {"name": "ZK_HOST", "value": "zac-solr-solrcloud-zookeeper-client:2181"} in wait["env"]


def test_fix_up_separates_crds_for_server_side_apply():
    crd = {"kind": "CustomResourceDefinition", "metadata": {"name": "elasticsearches.elasticsearch.k8s.elastic.co"}}
    other = {"kind": "Service", "metadata": {"name": "zac"}}
    render = manifests.fix_up(yaml.safe_dump_all([crd, other]), objecten_merged=False)
    assert (_names(render.crds), _names(render.docs)) == (["elasticsearches.elasticsearch.k8s.elastic.co"], ["zac"])


def test_fix_up_names_the_crds_from_templates():
    text = """# Source: podiumd/charts/redis-operator/crds/crds.yaml
kind: CustomResourceDefinition
metadata: {name: a}
---
# Source: podiumd/charts/eck-operator/charts/eck-operator-crds/templates/all-crds.yaml
kind: CustomResourceDefinition
metadata: {name: b}
"""
    render = manifests.fix_up(text, objecten_merged=False)
    assert (_names(render.crds), render.templated_crds) == (["a", "b"], ["b"])


def test_route_outbound_only_with_the_outway():
    config: Doc = {"kind": "ConfigMap", "metadata": {"name": "zac"}, "data": {"BRP": "http://api-proxy/x"}}
    manifests.route_outbound([config])
    assert config["data"]["BRP"] == "http://api-proxy/x"
    outway: Doc = {"kind": "Service", "metadata": {"name": manifests.OUTWAY_SERVICE}}
    manifests.route_outbound([config, outway])
    assert config["data"]["BRP"] == "http://frankgateway-outway:9080/x"


def test_route_outbound_rolls_the_pods_that_read_a_routed_configmap():
    def deployment(configmap: str) -> Doc:
        container = {"name": "app", "envFrom": [{"configMapRef": {"name": configmap}}]}
        return {"kind": "Deployment", "spec": {"template": {"spec": {"containers": [container]}}}}

    config: Doc = {"kind": "ConfigMap", "metadata": {"name": "zac"}, "data": {"BRP": "http://api-proxy/x"}}
    reader, other = deployment("zac"), deployment("pabc")
    manifests.route_outbound([config, reader, other])
    annotations = reader["spec"]["template"]["metadata"]["annotations"]
    assert annotations[manifests.OUTBOUND_ANNOTATION] == manifests.API_PROXY_URL
    assert "metadata" not in other["spec"]["template"]


def test_limit_nginx_workers_rewrites_auto_and_rolls_its_readers():
    conf = "worker_processes auto;\nevents {}\n"
    config: Doc = {"kind": "ConfigMap", "metadata": {"name": "proxy"}, "data": {"nginx.conf": conf}}
    volume = {"name": "c", "configMap": {"name": "proxy"}}
    reader: Doc = {
        "kind": "Deployment",
        "spec": {"template": {"spec": {"volumes": [volume], "containers": [{"name": "nginx"}]}}},
    }
    manifests.limit_nginx_workers([config, reader])
    assert config["data"]["nginx.conf"] == "worker_processes 1;\nevents {}\n"
    annotations = reader["spec"]["template"]["metadata"]["annotations"]
    assert annotations[manifests.NGINX_WORKERS_ANNOTATION] == manifests.NGINX_WORKERS


def _ingress(service: str) -> Doc:
    backend = {"service": {"name": service, "port": {"number": 80}}}
    return {
        "kind": "Ingress",
        "spec": {"rules": [{"host": "zac.local", "http": {"paths": [{"path": "/", "backend": backend}]}}]},
    }


def test_route_through_nginx_only_when_the_nginx_service_is_rendered():
    with_nginx: list[Doc] = [_ingress("zac"), {"kind": "Service", "metadata": {"name": "zac-nginx"}}]
    without: list[Doc] = [_ingress("zac")]
    manifests.route_through_nginx(with_nginx)
    manifests.route_through_nginx(without)
    assert with_nginx[0]["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]["name"] == "zac-nginx"
    assert without[0]["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]["name"] == "zac"


def test_drop_duplicate_env_keeps_the_last_entry_per_name():
    env = [{"name": "A", "value": "chart"}, {"name": "B", "value": "1"}, {"name": "A", "value": "ours"}]
    doc: Doc = {"kind": "Deployment", "spec": {"template": {"spec": {"containers": [{"env": env}]}}}}
    manifests.drop_duplicate_env([doc])
    assert doc["spec"]["template"]["spec"]["containers"][0]["env"] == [
        {"name": "B", "value": "1"},
        {"name": "A", "value": "ours"},
    ]


def test_fix_up_drops_only_zacs_own_collector_deployment():
    collector = {"kind": "Deployment", "metadata": {"name": manifests.ZAC_COLLECTOR}}
    service = {"kind": "Service", "metadata": {"name": manifests.ZAC_COLLECTOR}}
    render = manifests.fix_up(serialize_yaml_all([collector, service]), objecten_merged=False)
    assert [doc["kind"] for doc in render.docs] == ["Service"]
