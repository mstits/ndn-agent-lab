# Build with setup-container.sh using its explicit staging directory.
FROM python:3.12-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS base
ENV PYTHONDONTWRITEBYTECODE=1 NDN_CONTAINER=1
WORKDIR /opt/ndn/ndn-agent-lab

FROM base AS models
RUN apt-get update && apt-get install -y --no-install-recommends curl libgomp1 && rm -rf /var/lib/apt/lists/*
COPY install-model.sh ./
COPY linux-choice .build/bin/local-choice
RUN sh install-model.sh && rm .build/llama.tar.gz && .build/bin/local-choice analyst 37,58,132

FROM base AS runtime
WORKDIR /opt/ndn/ndn-agent-lab
COPY --chown=0:0 potion/ .build/potion/
COPY --chown=0:0 bin/ .build/bin/
COPY --chown=0:0 bindings/ /opt/ndn/ndn-svs-rs/bindings/node/
COPY --chown=0:0 node_modules/ node_modules/
COPY --chown=0:0 *.py *.mjs package.json ./
USER 65532:65532
RUN openssl version && .build/bin/node -e 'require("../ndn-svs-rs/bindings/node")'

FROM runtime AS inference
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY --from=models /opt/ndn/ndn-agent-lab/.build/ .build/
USER 65532:65532
RUN .build/bin/local-choice analyst 37,58,132
