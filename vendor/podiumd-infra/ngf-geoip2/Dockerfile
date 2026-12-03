# NGF's nginx data plane plus ngx_http_geoip2_module, for the geoblock (SnippetsPolicy ngf-geoblock-eer), as
# ExternalsPodiumD's nginx-geoip2 image: the stock image, libmaxminddb and the module, nothing else.
# Built by .github/workflows/build-ngf-geoip2.yml; NGF_VERSION and NGINX_VERSION follow NGF_VERSION in
# src/podiumd_infra/edge.py (`nginx -V` of the stock image), as a dynamic module loads only into that exact nginx.
ARG NGF_VERSION=2.9.0

FROM ghcr.io/nginx/nginx-gateway-fabric/nginx:${NGF_VERSION} AS build
ARG NGINX_VERSION=1.31.9
ARG GEOIP2_VERSION=3.4
USER root
RUN apk add --no-cache build-base curl libmaxminddb-dev linux-headers openssl-dev pcre2-dev zlib-dev
WORKDIR /src
# A dynamic module loads only into the nginx it was built against.
RUN test "$(nginx -v 2>&1)" = "nginx version: nginx/${NGINX_VERSION}"
RUN curl -fsSL "https://nginx.org/download/nginx-${NGINX_VERSION}.tar.gz" | tar xz \
    && curl -fsSL "https://github.com/leev/ngx_http_geoip2_module/archive/refs/tags/${GEOIP2_VERSION}.tar.gz" | tar xz \
    && cd "nginx-${NGINX_VERSION}" \
    && ./configure --with-compat --add-dynamic-module="../ngx_http_geoip2_module-${GEOIP2_VERSION}" \
    && make modules \
    && cp objs/ngx_http_geoip2_module.so /src/

FROM ghcr.io/nginx/nginx-gateway-fabric/nginx:${NGF_VERSION}
USER root
RUN apk add --no-cache libmaxminddb-libs
COPY --from=build /src/ngx_http_geoip2_module.so /usr/lib/nginx/modules/ngx_http_geoip2_module.so
# Loaded by the image's own nginx.conf, as NGF loads njs: NGF's init container rewrites main-includes/main.conf on
# a container restart in place, without the SnippetsPolicy includes, and nginx then exits on the geoip2 directive.
RUN sed -i '/^load_module modules\/ngx_http_js_module.so;$/a load_module modules/ngx_http_geoip2_module.so;' \
        /etc/nginx/nginx.conf \
    && grep -qx 'load_module modules/ngx_http_geoip2_module.so;' /etc/nginx/nginx.conf
USER 101:1001
