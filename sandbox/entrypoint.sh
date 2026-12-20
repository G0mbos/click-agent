#!/usr/bin/env bash
# Startet Xvfb, openbox, Demo-Server und Aufnahme, dann den Lauf (oder den Smoke-Test).
# Aufruf: entrypoint.sh <aufgabe>   (web | rechner | smoke | ui)
#         entrypoint.sh record <aufgaben-id> [<startzustand>]   (Vorfuehrung aufzeichnen, Baustein 20)
set -euo pipefail

TASK="${1:?Aufgabe fehlt (web, rechner, smoke oder ui)}"
OUT=/out
export DISPLAY=:99

pids=()
cleanup() {
    for pid in "${pids[@]:-}"; do
        [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
    done
}
trap cleanup EXIT

Xvfb :99 -screen 0 1280x800x24 -nolisten tcp &
pids+=("$!")
for _ in $(seq 1 50); do
    xdpyinfo >/dev/null 2>&1 && break
    sleep 0.2
done
xdpyinfo >/dev/null 2>&1 || { echo "Xvfb startet nicht" >&2; exit 1; }

openbox >/dev/null 2>&1 &
pids+=("$!")

python /app/sandbox/demo_server.py >"$OUT/demo_server.log" 2>&1 &
pids+=("$!")
for _ in $(seq 1 50); do
    python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/')" >/dev/null 2>&1 && break
    sleep 0.2
done

# Aufnahme (stdin nicht belegt; Beenden per SIGINT).
ffmpeg -loglevel error -y -f x11grab -framerate 10 -video_size 1280x800 -i :99 \
    -c:v libx264 -preset ultrafast -pix_fmt yuv420p "$OUT/$TASK.mp4" \
    </dev/null >"$OUT/ffmpeg.log" 2>&1 &
FFMPEG_PID=$!

stop_ffmpeg() {
    # SIGINT: ffmpeg schliesst die Datei sauber (moov-Atom) und endet.
    kill -INT "$FFMPEG_PID" 2>/dev/null || true
    wait "$FFMPEG_PID" 2>/dev/null || true
}

smoke() {
    chromium --kiosk --no-sandbox --no-first-run --no-default-browser-check --disable-features=Translate --user-data-dir=/tmp/chromium-profile         http://127.0.0.1:8000/ >/dev/null 2>&1 &
    pids+=("$!")
    sleep 8
    import -window root "png:$OUT/smoke-web.png"
    xdotool mousemove 100 100 click 1
    galculator >/dev/null 2>&1 &
    galculator_pid=$!
    pids+=("$galculator_pid")
    sleep 4
    import -window root "png:$OUT/smoke-galculator.png"
    kill "$galculator_pid" 2>/dev/null || true
    /app/sandbox/gnucash/start.sh smoke >/dev/null 2>&1 &
    gnucash_pid=$!
    pids+=("$gnucash_pid")
    sleep 20
    import -window root "png:$OUT/smoke-gnucash.png"
    kill "$gnucash_pid" 2>/dev/null || true
    sleep 1
}

# Nur Ansicht: x11vnc reicht den Bildschirm an die Demo-Oberflaeche (Watchdog startet neu).
vnc_watchdog() {
    while true; do
        x11vnc -display :99 -rfbport 5900 -localhost -viewonly -shared -forever -nopw -quiet             -nocursorshape -nocursorpos -cursor most >/dev/null 2>&1 || true
        sleep 1
    done
}

# Aufnahmemodus (Baustein 20): ein Mensch bedient die Aufgabe ueber noVNC im Browser, der
# Recorder schreibt seine Eingaben nach /out/record. Kein Agent, keine Keys. Nur dieser Modus
# laesst Eingaben ueber x11vnc zu.
record_mode() {
    local id="${1:?Aufgaben-ID fehlt}"
    printf '%s' "$id" | grep -Eq '^[a-z0-9-]+$' || { echo "Ungueltige Aufgaben-ID" >&2; return 2; }
    local zustand="${2:-}"
    case "$zustand" in
        ""|aufgeklappt|kasse-offen|fremdes-konto) ;;
        *) echo "Ungueltiger Startzustand" >&2; return 2 ;;
    esac
    local taskfile="/app/sandbox/tasks/$id.json"
    [ -f "$taskfile" ] || { echo "Aufgabe unbekannt: $id" >&2; return 2; }
    mkdir -p "$OUT/record"
    (
        while true; do
            x11vnc -display :99 -rfbport 5900 -localhost -shared -forever -nopw -quiet \
                -nocursorshape -nocursorpos -cursor most >/dev/null 2>&1 || true
            sleep 1
        done
    ) &
    pids+=("$!")
    python /app/sandbox/tools/record_server.py --port 6080 >"$OUT/record_server.log" 2>&1 &
    local server_pid=$!
    pids+=("$server_pid")
    /usr/bin/python3 /app/sandbox/tools/record_input.py --out "$OUT/record" --display :99 \
        >"$OUT/record_input.log" 2>&1 &
    pids+=("$!")
    # Startzustand wie bei normalen Laeufen: launch-Befehl der Aufgabe (z. B. GnuCash mit Mandant).
    mapfile -t launch < <(python -c "import json,sys; print(*json.load(open(sys.argv[1]))['launch'], sep=chr(10))" "$taskfile")
    if [ -n "$zustand" ]; then
        launch+=("$zustand")
    fi
    "${launch[@]}" >"$OUT/record_app.log" 2>&1 &
    pids+=("$!")
    # Der Container lebt, bis der Host ihn entfernt (docker rm -f); der Recorder darf vorher enden.
    wait "$server_pid"
}

rc=0
if [ "$TASK" = "record" ]; then
    record_mode "${2:-}" "${3:-}" || rc=$?
elif [ "$TASK" = "smoke" ]; then
    smoke || rc=$?
elif [ "$TASK" = "ui" ]; then
    vnc_watchdog &
    pids+=("$!")
    python -m click_agent ui --out "$OUT" || rc=$?
else
    model_args=()
    if [ -n "${CLICK_AGENT_MODEL:-}" ]; then
        model_args=(--model "$CLICK_AGENT_MODEL")
    fi
    trace_args=()
    if [ "${CLICK_AGENT_TRACE:-}" = "1" ]; then
        trace_args=(--trace "$OUT/trace")
    fi
    waechter_args=()
    if [ "${CLICK_AGENT_WAECHTER:-}" = "1" ]; then
        waechter_args=(--waechter)
    fi
    ohne_plan_args=()
    if [ "${CLICK_AGENT_OHNE_PLAN:-}" = "1" ]; then
        ohne_plan_args=(--ohne-plan)
    fi
    python -m click_agent run "/app/sandbox/tasks/$TASK.json" --out "$OUT" \
        ${model_args[@]+"${model_args[@]}"} ${trace_args[@]+"${trace_args[@]}"} \
        ${waechter_args[@]+"${waechter_args[@]}"} \
        ${ohne_plan_args[@]+"${ohne_plan_args[@]}"} || rc=$?
fi

stop_ffmpeg
exit "$rc"
