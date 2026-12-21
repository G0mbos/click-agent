#!/usr/bin/env bash
# Startet GnuCash mit frischem Mandanten für eine Aufgabe (docs/SPEC-GNUCASH.md, Abschnitt 4).
# Aufruf: start.sh <aufgaben-id> [startzustand]   (launch-Befehl der Aufgaben gnucash-*.json;
# Startzustand: aufgeklappt | kasse-offen | fremdes-konto | bank-offen | zwei-register |
# kasse-journal | teilweise-aufgeklappt, siehe SPEC-GNUCASH 13)
set -eu

id="${1:?Aufgaben-ID fehlt}"
if ! printf '%s' "$id" | grep -Eq '^[a-z0-9-]+$'; then
    echo "Ungueltige Aufgaben-ID: $id" >&2
    exit 2
fi

zustand="${2:-}"
case "$zustand" in
    "" | aufgeklappt | kasse-offen | fremdes-konto | bank-offen | zwei-register | kasse-journal | teilweise-aufgeklappt) ;;
    *)
        echo "Ungueltiger Startzustand: $zustand" >&2
        exit 2
        ;;
esac

mkdir -p /out/gnucash
file="/out/gnucash/$id.gnucash"
rm -f "$file" "$file.LCK" "$file.LNK"
cp /opt/gnucash/mandant.gnucash "$file"

# GnuCash liest den UI-Zustand aus $GNC_DATA_HOME/books/<datei>.gcm (SPEC-GNUCASH 13).
GNC_DATA_HOME=/tmp/gnc-data
export GNC_DATA_HOME
mkdir -p "$GNC_DATA_HOME/books"
rm -f "$GNC_DATA_HOME/books/$id.gnucash"*.gcm
if [ -n "$zustand" ]; then
    /usr/bin/python3 /opt/gnucash/make_gcm.py "$file" "$zustand" "$GNC_DATA_HOME/books/$id.gnucash.gcm"
fi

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
