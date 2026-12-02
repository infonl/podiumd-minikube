# Provenance

Copied from `podiumd-infra` (ICATT-Menselijk-Digitaal/podiumd-infra, PR #264, branch
`feat/ngf-geoblock`, commit `df34788`, 2026-12-02). Nothing here is a live reference.

## Copied verbatim

- `ngf-geoip2/Dockerfile` ← `images/ngf-geoip2/Dockerfile`: NGF's nginx data plane plus
  libmaxminddb and ngx_http_geoip2_module, as accp-dimp's `nginx-geoip2:2.9.0-geoip2-r1`.
  podiumd-infra pushes it to its private registry; `podiumd_minikube.edge_access.build_image`
  builds it on the host under the same name and tag and loads it into minikube.
