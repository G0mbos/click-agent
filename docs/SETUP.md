# Setup: Umgebung, GPU-Server und Demo-Ablauf

Stand: 2026-12-21. Ein Befehl je Schritt. Ergebnisse der Messungen: [BERICHT.md](BERICHT.md).

## 1. Voraussetzungen
- Python 3.12, [uv](https://docs.astral.sh/uv/), Docker.
- Unter Windows: Git Bash für die Skripte unter `scripts/`.

## 2. Umgebung und Sandbox-Image
```
uv sync
docker build -f sandbox/Dockerfile -t click-agent-sandbox .
```

## 3. `.env`
`.env.example` nach `.env` kopieren (`.env` steht in `.gitignore`, nie committen). Variablen:
- `ANTHROPIC_API_KEY`: für Claude (Sonnet, Haiku).
- `GUI_OWL_API_KEY`: Key des vLLM-Endpoints (entspricht `--api-key` auf dem Server).
- `GUI_OWL_BASE_URL`: Standard `http://host.docker.internal:8000/v1` (Endpoint, vom Container aus gesehen).

Optionale Laufvariablen (pro Lauf, meist per `docker run -e`):
- `CLICK_AGENT_MODEL`: Modellwahl, `gui-owl` oder `claude-sonnet-5-5` usw.
- `GUI_OWL_MODEL`: Name des Modells bzw. Adapters beim Endpoint, z. B. `owl-ft` (Standard `gui-owl-1.5-8b`).
- `CLICK_AGENT_OHNE_PLAN=1`: Plan der Aufgabe ignorieren, nur der Executor läuft.
- `CLICK_AGENT_TRACE=1`: pro Schritt Bild und Entscheidung nach `<out>/trace/` schreiben.

## 4. GPU-Server (vLLM)
Getestet: NVIDIA RTX 4000 SFF Ada (20 GB VRAM), Debian, Docker, NVIDIA Container Toolkit. `<KEY>` ist der Wert von `GUI_OWL_API_KEY`, `<ADAPTER-ORDNER>` der Ordner mit dem Adapter (Checkpoint aus dem Nachtraining, siehe Schritt 8).
```
docker run -d --name gui-owl --gpus all --ipc=host --restart unless-stopped \
  -p 127.0.0.1:8000:8000 \
  -v /srv/hf-cache:/root/.cache/huggingface \
  -v <ADAPTER-ORDNER>:/adapters:ro \
  vllm/vllm-openai:v0.34.0 \
  --model mPLUG/GUI-Owl-1.5-8B-Instruct --served-model-name gui-owl-1.5-8b \
  --quantization fp8 --max-model-len 16384 --gpu-memory-utilization 0.90 \
  --limit-mm-per-prompt '{"image":5,"video":0}' \
  --mm-processor-kwargs '{"size":{"longest_edge":1310720,"shortest_edge":65536}}' \
  --mm-processor-cache-gb 0 \
  --enable-lora --max-lora-rank 16 --max-loras 1 \
  --lora-modules owl-ft=/adapters/checkpoint-110 \
  --api-key <KEY>
```
- Der Port ist nur an `127.0.0.1` des Servers gebunden. Zugriff vom Entwicklungsrechner per SSH-Tunnel:
```
ssh -N -L 8000:localhost:8000 <server>
```
- Erreichbarkeit: HTTP 401 ohne Key bedeutet, der Endpoint läuft.
- Das Basismodell bleibt unter `gui-owl-1.5-8b` erreichbar, der Adapter unter `owl-ft` (Spezifikation: [SPEC-GUI-OWL-ADAPTER.md](SPEC-GUI-OWL-ADAPTER.md), Abschnitt 12).

## 5. Ein Ablauf vollautomatisch
Aus dem Repo-Wurzelverzeichnis (Git Bash):
```
scripts/barbuchung_demo.sh [--modell owl-ft|sonnet] [--seed N] [--out DIR] [--image NAME]
```
Standardwerte: `owl-ft`, Seed 1, `out/demo`, Image `click-agent-sandbox`.
- Das Skript erzeugt eine Barbuchungs-Aufgabe mit Zufallswerten (Generator, Split `messung-a`), führt sie in der Sandbox ohne Plan mit Trace aus und legt unter `<out>/run` ab: Video (`<id>.mp4`), Ereignisdatei (`events-*.jsonl`), Endbild, `stdout.txt` und `exit.txt`.
- Der Exit-Code des Skripts ist das Ergebnis des Laufs: 0 = Ziel erreicht und geprüft.
- Das Skript arbeitet relativ zum aktuellen Verzeichnis. Der Out-Ordner darf noch keine Dateien enthalten.

## 6. Demo-Oberfläche mit Live-Bildschirm
```
docker run --rm -it --env-file .env -p 127.0.0.1:8080:8080 -v "${PWD}/out:/out" click-agent-sandbox ui
```
Danach <http://127.0.0.1:8080> öffnen (Spezifikation: [SPEC-DEMO-UI.md](SPEC-DEMO-UI.md)).

## 7. Mehrere Aufgaben und Messreihe
Aufgaben erzeugen (Generator, Aufruf aus [SPEC-TRAININGSDATEN.md](SPEC-TRAININGSDATEN.md), Abschnitt 6):
```
uv run python -m click_agent trainingsdaten erzeugen --aufgabe sandbox/tasks/gnucash-porto-nutzer.json --auftraege sandbox/plans/vorlagen/barbuchung-auftraege.yaml --konten sandbox/plans/vorlagen/barbuchung-konten.csv --split <split> --anzahl N --seed N --out <ordner>
```
Splits: `training`, `messung-a`, `messung-b`, `messung-c`, `messung-d`. Mess-Skript, Metriken und Bericht: [SPEC-MESSREIHE.md](SPEC-MESSREIHE.md).

## 8. Nachtraining
Rezept (ms-swift, QLoRA) und Datenmenge: [SPEC-TRAININGSDATEN.md](SPEC-TRAININGSDATEN.md), Abschnitt 7. Für das Training muss vLLM gestoppt werden (20 GB VRAM). Danach den Adapter-Ordner wie in Schritt 4 einhängen und per `--lora-modules <name>=<pfad>` registrieren.
