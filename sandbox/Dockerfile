FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    DISPLAY=:99

# Das slim-Image schliesst Uebersetzungen aus (/etc/dpkg/dpkg.cfg.d/docker); GnuCash waere englisch.
# "zz" sortiert nach "docker", die Regel wird also spaeter gelesen und gewinnt.
RUN printf 'path-include /usr/share/locale/de/*\n' > /etc/dpkg/dpkg.cfg.d/zz-de-locale

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        xvfb openbox xdotool x11-utils imagemagick ffmpeg \
        chromium libatomic1 galculator xclip fonts-dejavu x11vnc curl ca-certificates \
        gnucash libdbd-sqlite3 python3-gnucash locales libglib2.0-bin python3-xlib \
    && rm -rf /var/lib/apt/lists/*

# GnuCash (SPEC-GNUCASH 5): Locale de_DE, kein "Tipp des Tages", Mandant einmalig erzeugen.
# make_mandant.py laeuft mit dem System-Python (Bindings), nicht mit dem python:3.12 des Images.
COPY sandbox/gnucash/make_mandant.py /tmp/make_mandant.py
COPY sandbox/gnucash/make_gcm.py /opt/gnucash/make_gcm.py
RUN sed -i 's/^# de_DE.UTF-8/de_DE.UTF-8/' /etc/locale.gen \
    && locale-gen \
    && printf '[org.gnucash.GnuCash.dialogs.totd]\nshow-at-startup=false\n[org.gnucash.GnuCash.dialogs.sxs.since-last-run]\nshow-at-file-open=false\nshow-notify-window-at-file-open=false\n' \
        > /usr/share/glib-2.0/schemas/90_click-agent.gschema.override \
    && glib-compile-schemas /usr/share/glib-2.0/schemas \
    && mkdir -p /opt/gnucash \
    && chmod 644 /opt/gnucash/make_gcm.py \
    && /usr/bin/python3 /tmp/make_mandant.py /opt/gnucash/mandant.gnucash \
    && chmod 644 /opt/gnucash/mandant.gnucash \
    && rm /tmp/make_mandant.py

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
    && chmod +x /app/sandbox/entrypoint.sh /app/sandbox/gnucash/start.sh

RUN useradd --create-home --shell /bin/bash agent \
    && mkdir -p /out /tmp/.X11-unix \
    && chown agent:agent /out \
    && chmod 1777 /tmp/.X11-unix
USER agent
ENV PATH="/app/.venv/bin:${PATH}"
ENV GSETTINGS_BACKEND=memory

EXPOSE 8080

ENTRYPOINT ["/app/sandbox/entrypoint.sh"]
