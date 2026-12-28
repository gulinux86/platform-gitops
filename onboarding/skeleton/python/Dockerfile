# Build: install the pinned dependencies into /deps, then run the tests against them.
# Same Python minor as the runtime image (3.13, Debian 13): pydantic-core is a compiled
# wheel built for one interpreter version.
FROM python:3.13-slim-trixie@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
COPY requirements.txt requirements-dev.txt ./
RUN pip install --target /deps -r requirements.txt \
 && pip install -r requirements-dev.txt
COPY app ./app
COPY tests ./tests
COPY openapi.json ./
RUN python -m pytest -q -p no:cacheprovider

# Runtime: distroless Python, numeric non-root user (65532) — the platform's
# runAsNonRoot cannot verify a user given by name. No shell, no pip.
# PYTHONDONTWRITEBYTECODE: the root filesystem is read-only.
FROM gcr.io/distroless/python3-debian13:nonroot@sha256:ea9e345788506e3b546f48ac256f461ab4c98bd08360878ae27fb1ec500304f0
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/deps:/srv
COPY --from=build /deps /deps
COPY --from=build /src/app /srv/app
WORKDIR /srv
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python3", "-m", "app.main"]
