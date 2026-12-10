# MinIO for local development, built from source.
#
# MinIO no longer publishes free images, and its repository was archived (read-only)
# in 2026, so this builds the final community release unchanged. It gets no security
# fixes, which is acceptable for a laptop but not for the VPS: choose a maintained
# S3-compatible store before production. The API only uses the S3 API, so swapping
# the server is a configuration change.
#
# Built unchanged on purpose. MinIO is AGPL-3.0: phones reach it directly through
# presigned URLs, so a modified build would oblige us to publish our changes.

ARG MINIO_RELEASE=RELEASE.2025-10-15T17-29-55Z

FROM docker.io/library/golang:1.24-trixie AS build
ARG MINIO_RELEASE
RUN git clone --depth 1 --branch "${MINIO_RELEASE}" https://github.com/minio/minio.git /src
WORKDIR /src
# Static binary; -trimpath and -s -w keep it small and free of local paths.
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w" -o /out/minio .

FROM docker.io/library/debian:trixie-slim
COPY --from=build /out/minio /usr/local/bin/minio
RUN useradd --system --uid 10002 minio && mkdir /data && chown minio /data
USER minio
VOLUME /data
EXPOSE 9000 9001
ENTRYPOINT ["minio"]
