# syntax=docker/dockerfile:1

# Build stage: produce wheels for edgecheck and all of its runtime dependencies.
# Supply chain: tags are used for readability; for reproducible builds pin both base images
# by digest (python:3.13-slim@sha256:<digest>) and bump them deliberately.
FROM python:3.13-slim AS build

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip wheel --wheel-dir /wheels .

# Runtime stage: install from the local wheels only, run as a non-root user.
FROM python:3.13-slim AS runtime

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY --from=build /wheels /tmp/wheels
RUN pip install --no-index --find-links=/tmp/wheels edgecheck \
    && rm -rf /tmp/wheels \
    && groupadd --system --gid 10001 edgecheck \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin edgecheck \
    && mkdir /work \
    && chown 10001:10001 /work

# Reports and the config are read from / written to the mounted /work directory.
# No credentials are baked into the image; pass CLOUDFLARE_API_TOKEN at run time.
WORKDIR /work
USER 10001:10001

ENTRYPOINT ["edgecheck"]
CMD ["scan"]
