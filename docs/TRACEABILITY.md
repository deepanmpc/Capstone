# Requirement → implementation → test

| REQ | Requirement (short) | Implementation | Test / evidence |
|-----|--------------------|----------------|-----------------|
| F-01 | RTSP / file ingest, timestamps | `api/routes/ingest.py` `_capture_frames`, `lpr/pipeline.iter_video` | video job in `tests/test_pipeline_api.py` |
| F-02 | Track vehicles, persistent IDs | `lpr/tracker.py` | `test_tracker_follows_fast_moving_plate_and_direction` |
| F-03 | Plate detection | `lpr/detect.py` (YOLOv8 or classical+DB) | `test_nms_merges_text_line_inside_plate_but_not_plate_inside_car` |
| F-04 | Crop, 4-point warp, CLAHE, unsharp, denoise | `lpr/prep.py` | Recognition lab trace |
| F-05 | OCR string + per-char confidence | `lpr/ocr.py` | `test_day_sample_end_to_end` |
| F-06 | Indian grammar (standard, Delhi, BH) | `lpr/grammar.py` | `tests/test_grammar.py` (23 cases) |
| F-07 | Position-aware correction, logged | `lpr/grammar.correct`, `Event.corrections` | `test_patent_example_3_*`, `_2_*` |
| F-08 | Escalate on conf < τ / invalid / disagreement | `lpr/router.py` | `tests/test_router_fusion.py` |
| F-09 | Fallback reading + confidence, re-validated | `lpr/fallback.py` | `test_vlm_confidence_from_logprobs` |
| F-10 | Degrade to review when fallback down | `Pipeline.read_detection`, circuit breaker | `test_circuit_breaker_opens_and_degrades` |
| F-11 | Weighted per-character fusion | `lpr/fusion.py` | `test_patent_example_4_majority_fusion` |
| F-12 | One event per pass + direction | `Pipeline.process_video`, `tracker.direction` | `test_video_pass_produces_exactly_one_event` |
| F-13/14 | Persist event, statuses, crop SHA-256, versions | `api/state.persist_event`, `store/models.py` | `test_recognize_review_rbac_audit` |
| F-15 | Search by plate (partial), time, camera, status | `GET /events` | Search page |
| F-16 | Review queue with audit of old/new/user/reason | `POST /events/{id}/review`, `Review` table | 409 test |
| F-17 | Watch / deny alert ≤ 5 s | `persist_event` → WebSocket `alert` | `test_watchlist_alert` |
| F-18 | Repeated-visit report | `GET /reports/repeat-visits` | Reports page |
| F-19 | Versioned REST API, OpenAPI | `/api/v1`, `/api/docs` | |
| F-20 | CSV export, admin-only, audited | `GET /export.csv` | RBAC test |
| Q-07 | Restart / reconnect | Docker `restart`, back-off reconnect | |
| S-01 | argon2id, 15-min JWT + refresh | `api/security.py` | |
| S-02 | RBAC admin/operator/viewer | `require()` dependency on every route | `test_recognize_review_rbac_audit` |
| S-03 | Secrets from env, RTSP creds masked | `LPR_*` env, `_cam()` masking | |
| S-05 | Hash-chained audit log | `api/audit.py` | `GET /audit/verify` in tests |
| S-06 | Login lockout, input validation, export cap | `auth.login`, Pydantic, 50 000-row cap | `test_wrong_password_and_lockout` |
| S-07 | Model output untrusted | `fallback.sanitize`, grammar re-check | `test_sanitize_untrusted_model_output` |
| D-05 | Retention (30 d crops / 180 d events) | `admin.run_retention`, 6-hourly loop | Settings → Run retention |
| D-06 | Store crops only, never full frames | video deleted after processing; crops only | |
| D-08 | Erasure without retaining plate in audit | `DELETE /events/{id}` | Event drawer |
| A-01..03 | Baselines, held-out set, slices | `lpr/evaluate.py`, Evaluation page | `docs/EVALUATION.md` |
| A-05 | Explainability (crop, source, reason, corrections) | Event evidence drawer | |
| A-07 | Versions + thresholds in every event | `Event.model_versions`, `Event.thresholds` | |
| O-02 | Metrics | `/metrics` (Prometheus text) | |
