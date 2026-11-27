# Evaluation protocol

The **Model evaluation** page (and `lpr/evaluate.py`) reproduce report Chapter 7 on any labelled set.

## Configurations (report Table 7.3)
| ID | What runs |
|----|-----------|
| A1 | detected crop → primary OCR, no enhancement, no grammar |
| A2 | A1 + four-point rectification and CLAHE / unsharp / bilateral enhancement |
| A3 | A2 + Indian grammar validation and position-aware correction |
| A4 | **release**: A3 + router (grammar · low_conf · corrected · dual-read disagree) + fallback reader |
| A5 | fallback reader on every crop |

Every configuration reads the **same detected crop**. The fallback runs once per crop and A4 applies the routing
policy, which is why the τ sweep is free and matches the live router for single images.

Metrics: exact match (EM), character accuracy (1 − normalised edit distance), fallback rate, review rate,
**silent-error rate** (wrong and not flagged for review), mean and p95 latency, EM by condition, escalation reasons
with the share the fallback resolved, and the list of A4 errors.

## Using your real data
1. Freeze the held-out split before tuning (report REQ-A-02) and record its SHA-256.
2. Put the plate images (crops or full frames) in a folder with `labels.csv`:
   ```
   filename,plate,condition
   img_0001.jpg,KL07AB1234,day
   img_0002.jpg,TN10CD4567,night
   ```
   `condition` is optional (day, night, blur, oblique, two_row, dirty or your own tags).
3. Zip it and upload on **Model evaluation → Upload ZIP**. Choose τ on the *validation* split, then confirm once on test.
4. Use **Copy as Markdown** to paste the ablation table into the report.

## Synthetic D3 data
`lpr/synth.py` renders HSRP-style plates on simple vehicle scenes with controlled degradations. It is useful for
smoke tests, demos and CI, and for generating OCR fine-tuning data. **It is not evidence for the report**: the fonts,
backgrounds and degradations are far cleaner and more uniform than a real gate camera, and five of its six
conditions are deliberately hard, so fallback rates on it are much higher than on real traffic.

Example smoke run on this build (CPU only, RapidOCR PP-OCRv3 under Python 3.13, local re-reader as fallback,
48 synthetic images, seed 42): A1 77.1 % EM → A4 89.6 % EM, 45.8 % fallback rate, 4.2 % silent errors. On Python 3.11
the RapidOCR wheel bundles PP-OCRv4; a plate-fine-tuned recogniser and a real VLM on the GPU node are expected to
change these numbers substantially — measure them.

## Latency
Fast-path latency shown in the dashboard is measured on whatever machine runs the server. The report's 150 ms p95
target assumes the reference edge node with a GPU; the classical + DB-text detector used without YOLO weights is
the slowest stage on CPU.
