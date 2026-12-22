#!/usr/bin/env bash
# Vollautomatischer Demo-Ablauf Barbuchung: Aufgabe erzeugen, in der Sandbox ausführen, Ergebnis ablegen.
# Aufruf (im Repo-Wurzelverzeichnis): scripts/barbuchung_demo.sh [--modell owl-ft|sonnet] [--seed N]
#   [--out DIR] [--image NAME]    (Voraussetzungen und Image-Bau: docs/SETUP.md)
# Ergebnis: <out>/run/ (Video <id>.mp4, stdout.txt, exit.txt, Ereignisdatei); Exit-Code = Container.
set -euo pipefail

modell="owl-ft"
seed="1"
out="out/demo"
image="click-agent-sandbox"

usage() {
    cat <<'USAGE'
Aufruf: scripts/barbuchung_demo.sh [--modell owl-ft|sonnet] [--seed N] [--out DIR] [--image NAME]

  --modell   owl-ft (lokales GUI-Owl, Standard) oder sonnet (Claude Sonnet 5.5)
  --seed     nichtnegative Ganzzahl fuer die Aufgabe (Standard: 1)
  --out      Ausgabeverzeichnis, muss leer sein oder fehlen (Standard: out/demo)
  --image    Docker-Image der Sandbox (Standard: click-agent-sandbox)
  --help     diese Hilfe

Ergebnis unter <out>/run: Video, stdout.txt, exit.txt, Ereignisdatei.
USAGE
}

fail() {
    echo "barbuchung_demo: $1" >&2
    exit 2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --help)
            usage
            exit 0
            ;;
        --modell | --seed | --out | --image)
            [ $# -ge 2 ] || fail "Wert fehlt fuer $1"
            case "$1" in
                --modell) modell="$2" ;;
                --seed) seed="$2" ;;
                --out) out="$2" ;;
                --image) image="$2" ;;
            esac
            shift 2
            ;;
        *) fail "Unbekanntes Argument: $1 (siehe --help)" ;;
    esac
done

case "$modell" in
    owl-ft | sonnet) ;;
    *) fail "Unbekanntes Modell: $modell (erlaubt: owl-ft, sonnet)" ;;
esac
printf '%s' "$seed" | grep -Eq '^[0-9]+$' || fail "Seed muss eine nichtnegative Ganzzahl sein"
[ -n "$out" ] || fail "Out darf nicht leer sein"
[ -n "$image" ] || fail "Image darf nicht leer sein"
if [ -e "$out" ]; then
    [ -d "$out" ] || fail "Out ist kein Verzeichnis: $out"
    [ -z "$(ls -A "$out")" ] || fail "Out ist nicht leer: $out"
fi

id="bb-messung-a-0001"

echo "== 1/3 Aufgabe erzeugen ($id, Seed $seed)"
uv run python -m click_agent trainingsdaten erzeugen \
    --aufgabe sandbox/tasks/gnucash-porto-nutzer.json \
    --auftraege sandbox/plans/vorlagen/barbuchung-auftraege.yaml \
    --konten sandbox/plans/vorlagen/barbuchung-konten.csv \
    --split messung-a --anzahl 1 --seed "$seed" --out "$out"

mkdir -p "$out/run"
# Host-Pfad fuer Docker: unter Windows (Git Bash) Laufwerkspfad, sonst absolut.
host="$(cd "$out" && { pwd -W 2>/dev/null || pwd; })"

env_args=()
[ -f .env ] && env_args+=(--env-file "$(pwd -W 2>/dev/null || pwd)/.env")
env_args+=(-e CLICK_AGENT_OHNE_PLAN=1 -e CLICK_AGENT_TRACE=1)
if [ "$modell" = "owl-ft" ]; then
    env_args+=(-e CLICK_AGENT_MODEL=gui-owl -e GUI_OWL_MODEL=owl-ft)
else
    env_args+=(-e CLICK_AGENT_MODEL=claude-sonnet-5-5)
fi

echo "== 2/3 In der Sandbox ausfuehren (Modell $modell, Image $image)"
code=0
MSYS_NO_PATHCONV=1 docker run --rm -i "${env_args[@]}" \
    -v "$host/run:/out" \
    -v "$host/tasks:/app/sandbox/tasks:ro" \
    -v "$host/plans:/app/sandbox/plans:ro" \
    "$image" "$id" >"$out/run/stdout.txt" 2>&1 || code=$?
printf '%s\n' "$code" >"$out/run/exit.txt"

echo "== 3/3 Zusammenfassung"
echo "Aufgabe:    $id"
echo "Modell:     $modell"
echo "Exit-Code:  $code"
echo "Video:      $out/run/$id.mp4"
echo "Ereignisse: $out/run/ (Ereignisdatei), Ausgabe: $out/run/stdout.txt"
exit "$code"
