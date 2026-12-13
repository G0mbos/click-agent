#!/usr/bin/env bash
# Startet GnuCash mit frischem Mandanten für eine Aufgabe (docs/SPEC-GNUCASH.md, Abschnitt 4).
# Aufruf: start.sh <aufgaben-id>   (launch-Befehl der Aufgaben gnucash-*.json)
set -eu

id="${1:?Aufgaben-ID fehlt}"
if ! printf '%s' "$id" | grep -Eq '^[a-z0-9-]+$'; then
    echo "Ungueltige Aufgaben-ID: $id" >&2
    exit 2
fi

mkdir -p /out/gnucash
file="/out/gnucash/$id.gnucash"
rm -f "$file" "$file.LCK" "$file.LNK"
cp /opt/gnucash/mandant.gnucash "$file"

# Nur fuer GnuCash deutsch; galculator und Chromium bleiben unveraendert.
export LANG=de_DE.UTF-8 LC_ALL=de_DE.UTF-8

# GnuCash oeffnet mit 800x600 (erst Startfenster "GnuCash", dann "<Datei> - Konten - GnuCash"): Fenster auf 1280x800 an 0,0 bringen (bis ca. 30 s warten).
(
    for _ in $(seq 1 60); do
        w="$(xdotool search --onlyvisible --name " - GnuCash$" 2>/dev/null | head -n 1 || true)"
        if [ -n "$w" ]; then
            sleep 1
            xdotool windowmove "$w" 0 0 windowsize "$w" 1280 800 || true
            break
        fi
        sleep 0.5
    done
) >/dev/null 2>&1 &

exec gnucash "$file"
