# Recherche: Modelle für Computer Use (GUI-Owl FP8/BF16, Prompt, Markt)
Stand 2026-12-10 · Grundlage: Kalibriermessung GUI-Owl an galculator (`docs/PROTOKOLL.md`, Eintrag 2026-12-10 „GUI-Owl-Kalibrierung bestanden“) · Zweck: Einordnung der Verwechslungen und der Modellwahl

## a) FP8 vs. BF16 für GUI-Owl-1.5-8B auf 20 GB
- **Gewichte:** BF16 17,54 GB (≈ 16,3 GiB, inkl. Vision-Encoder).
- **Architektur:** Qwen3VL, 36 Layer, 8 KV-Heads, head_dim 128. KV-Cache BF16: 144 KiB pro Token (16k ≈ 2,25 GiB, 8k ≈ 1,1 GiB). Screenshot 1280×800 ≈ 1.000 Bildtokens.
- **BF16:** vermutlich machbar mit `--dtype bfloat16 --max-model-len 8192 --gpu-memory-utilization 0.95 --enforce-eager --limit-mm-per-prompt '{"image":2,"video":0}' --mm-processor-cache-gb 0` (ungetestet).
- **Online-FP8 in vLLM:** Skala pro Tensor, `lm_head` ausgenommen (für v0.34 nicht geprüft).
- **Besser als Online-FP8:** eigener FP8-Checkpoint mit llm-compressor (FP8_DYNAMIC pro Kanal oder FP8_BLOCK 128), Vision-Tower und `lm_head` in BF16.
- **Fertige Checkpoints:** offizielle FP8-, AWQ- oder GPTQ-Checkpoints für 8B gibt es nicht.
- **4-Bit meiden:** UI-TARS-1.5-7B, ScreenSpot-Pro 43,0 (BF16) → 22,8 (AWQ) / 19,0 (GPTQ) (arXiv 2611.30170).
- **FP8 vs. BF16 bei Holo3.1:** ca. 2 Punkte OSWorld (huggingface.co/blog/hcompany/holo31).

## b) Prompt-Einfluss
- GUI-Owl-1.5-8B, ScreenSpot-Pro: 48,6 % mit Agent-Prompt, 67,2 % mit „Please click on: {instruction}“, 0 % ohne System-Prompt (github.com/X-PLUG/MobileAgent/issues/254).
- Offizieller Grounding-Prompt: `Mobile-Agent-v3.5/grounding_and_kb/eval_grounding_benchmarks.py` (`only_two_action_system_prompt`): nur left_click/mouse_move, „resolution 1000x1000“, temperature 0.01, top_k 1.

## c) GUI-Owl-1.5-8B-Instruct, Herstellerangaben (arXiv 2602.16855, HF-Card)
- ScreenSpot-v2 93,7; ScreenSpot-Pro 71,1 (77,8 mit Zoom); OSWorld-Verified 52,3; AndroidWorld 69,0; Lizenz MIT.
- Unabhängig gemessen: ScreenSpot-Pro 67,2 (Issue #254) bzw. 68,88 (arXiv 2605.19260).
- Ein Nachfolger (GUI-Owl 2) ist nicht veröffentlicht.

## d) Marktvergleich
Herstellerangaben; OSW-V = OSWorld-Verified (OSWorld 2.x ist nicht vergleichbar).

| Modell | Lizenz | auf 20 GB | OSW-V | Quelle |
|---|---|---|---|---|
| GUI-Owl-1.5-8B | MIT | FP8, BF16 knapp | 52,3 | huggingface.co/mPLUG/GUI-Owl-1.5-8B-Instruct |
| UI-Venus-2-9B | unklar (Card „pending“, README „research and educational purposes only“) | nur FP8 | 70,8 | huggingface.co/inclusionAI/UI-Venus-2-9B |
| UI-Mate-9B (Tencent) | Apache-2.0 | nur FP8 | 66,2 | huggingface.co/tencent/UI-Mate-9B |
| Holo-3.1-9B (H Company) | Apache-2.0 | nur FP8 | nur als Grafik | huggingface.co/Hcompany/Holo-3.1-9B |
| MAI-UI-8B (Alibaba Tongyi) | Apache-2.0 | wie GUI-Owl | – (ScreenSpot-Pro 73,5) | huggingface.co/Tongyi-MAI/MAI-UI-8B |
| EvoCUA-8B (Meituan) | Apache-2.0 (laut Dritten) | wie GUI-Owl | 46,1 | github.com/meituan/EvoCUA |
| UI-TARS-1.5-7B | Apache-2.0 | ja | 27,5 | – |

- **Größere offene Modelle** passen nur mit 4-Bit: Holo4-27B (CC BY-NC 4.0), UI-Venus-2-27B (OSW-V 80,5), Holo3-35B-A3B (Apache-2.0, OSW-V 77,8).
- **Geschlossen:** Claude Sonnet 5.5 (2 $/10 $ pro Mio. Tokens; OSWorld-Zahlen nur aus Sekundärquellen), Gemini 3.5 Flash mit Computer Use (OSW-V 78,4, blog.google), OpenAI GPT-5.6.

## e) Folgerungen
- Die Ursache der Sonderzeichen-Verwechslungen liegt eher im Prompt als in der Präzision.
- GUI-Owl-1.5-8B ist nicht mehr klar die beste lokale Wahl.
- Kandidaten für einen späteren A/B-Vergleich auf dem Zielprogramm: UI-Mate-9B, Holo-3.1-9B (Apache-2.0), MAI-UI-8B. Vorher die vLLM-0.34-Unterstützung für die Qwen3.5-Basis prüfen.
- Offen: Reddit ist nicht automatisch lesbar; Zahlen zu Sonnet 5.5 liegen nur sekundär vor.

## f) Nachtraining GUI-Owl (Stand 2026-12-15)
- Werkzeug: ms-swift 4.6.x im offiziellen Image (CUDA 13).
- QLoRA nf4, r 8, alpha 32, all-linear; Vision-Teil und Aligner eingefroren; `loss_scale last_round`; `max_length` 8192.
- Start mit 50 Läufen (etwa 950 Beispiele), Lernkurve 25/50/100, 10–20 % Rauschen (DART), Mischdaten.
- Bereitstellung zuerst als LoRA-Adapter auf FP8-Basis in vLLM (`--enable-lora`), sonst Merge gegen BF16 und erneut FP8.
- vLLM muss für das Training gestoppt werden (20 GB VRAM).
- Trainingstexte dürfen nicht von Claude stammen (Herkunftsregel). Einzelheiten und Messung A–E: `docs/SPEC-TRAININGSDATEN.md`.
