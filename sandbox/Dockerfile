FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    DISPLAY=:99

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        xvfb openbox xdotool x11-utils imagemagick ffmpeg \
        chromium libatomic1 galculator xclip fonts-dejavu x11vnc curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# noVNC 1.7.0 (Browser-Client fuer die Demo-Oberflaeche); nur core/ und vendor/ werden gebraucht.
ARG NOVNC_VERSION=1.7.0
ARG NOVNC_SHA256=b1003a11b6e6e8d8f7f5e5586daae7f8ca651d8aee0aa155ff9ac841c48f52c6
RUN curl -fsSL -o /tmp/novnc.tgz         "https://github.com/novnc/noVNC/archive/refs/tags/v${NOVNC_VERSION}.tar.gz"     && echo "${NOVNC_SHA256}  /tmp/novnc.tgz" | sha256sum -c -     && mkdir -p /opt/novnc /tmp/novnc-src     && tar -xzf /tmp/novnc.tgz -C /tmp/novnc-src --strip-components=1     && cp -r /tmp/novnc-src/core /tmp/novnc-src/vendor /opt/novnc/     && rm -rf /tmp/novnc.tgz /tmp/novnc-src

COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY sandbox ./sandbox
RUN uv sync --frozen --no-dev \
    && chmod +x /app/sandbox/entrypoint.sh

RUN useradd --create-home --shell /bin/bash agent \
    && mkdir -p /out /tmp/.X11-unix \
    && chown agent:agent /out \
    && chmod 1777 /tmp/.X11-unix
USER agent
ENV PATH="/app/.venv/bin:${PATH}"
ENV GSETTINGS_BACKEND=memory

EXPOSE 8080

ENTRYPOINT ["/app/sandbox/entrypoint.sh"]
