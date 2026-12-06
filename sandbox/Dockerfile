FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    DISPLAY=:99

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        xvfb openbox xdotool x11-utils imagemagick ffmpeg \
        firefox-esr mousepad fonts-dejavu \
    && rm -rf /var/lib/apt/lists/*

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

ENTRYPOINT ["/app/sandbox/entrypoint.sh"]
