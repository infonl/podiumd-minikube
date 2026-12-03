# Provenance

Copied from `podiumd-infra` (ICATT-Menselijk-Digitaal/podiumd-infra, PR #264, branch
`feat/ngf-geoblock`, commit `5e7c59c`, 2026-12-03). Nothing here is a live reference.

## Copied verbatim

- `ngf-geoip2/Dockerfile` ← `images/ngf-geoip2/Dockerfile`: NGF's nginx data plane plus
  libmaxminddb and ngx_http_geoip2_module, loaded by its nginx.conf; podiumd-infra's tag `2.9.0-geoip2-r2`.
  podiumd-infra pushes it to its private registry; `podiumd_minikube.gateway.build_geoip2_image`
  builds it on the host under the same name and tag and loads it into minikube.
