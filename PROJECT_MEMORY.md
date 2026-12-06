# Wildlife Intrusion Detection project memory

## Objectives and scope

SRS.md v1.0 defines a single-site surveillance product. Operators monitor a webcam or upload a recorded video. Both workflows detect and track supported animals, evaluate encounters against a preset or administrator-managed site policy, and preserve evidence for dashboard review and Telegram alerts. Uploaded incidents retain their clip time and source identity. Audio and thermal sensing are future enhancements.

## Current state and design decisions

- The first local upload milestone runs on Windows. The requirements, design documents, schema and academic proposal remain the baseline. The user approved password-free launch for the local simulator. It starts directly on the upload page with an internal operator identity and separate demo-open store. Station and real Telegram profiles retain named accounts.
- The documented baseline uses OpenCV, Ultralytics YOLOv8 with ByteTrack, Flask and SQLite. Compare YOLOv8n, YOLOv8s and YOLOv8m before selecting release weights. The baseline proposes one active webcam and one concurrent upload job, with live processing taking priority.
- `python -m src.backend --demo` starts Flask on loopback, one upload worker and a separate delivery worker. SQLite uses the original schema. The form and upload API share private staging, format/codec/size/duration/decode validation, request deduplication and a pinned run. Named accounts, scrypt, server-side session expiry/revocation, role checks and CSRF protect browser operations.
- Demo mode generates a positive and negative MP4 and binds each digest to scripted detector output. The positive fixture uses a High lab-only rule, six distinct qualifying slots in ten and one track. The browser shows the annotated JPEG, source playback at the clip offset and delivery status for the same incident ID. The same mask protects evidence, playback and outgoing photos. Private media reads and expiry are audited. The simulator and opt-in private Telegram demo have separate profiles.
- On 6 December 2026 the user identified the working prototype at `D:\Projects\College Project`, with a 62-class YOLOv8n ONNX export, ByteTrack uploads, a lab threat policy and dashboard overlays. The user reported 78.44% mAP50, roughly 92% completion of the original prototype scope and an active YOLOv8s training run targeting 95%+ mAP50. Those metrics were supplied by the user.
- The named-account station uses the existing ONNX detector, ByteTrack and laboratory policy for webcam and RTSP monitoring. It supports one active source, role-gated camera controls, last-frame status and reconnects, masked in-memory preview and SQLite history. Reconnection resets the tracker and vote window. Live external delivery stays disabled.
- README.md describes the original academic comparison with a camera-wide cooldown. SRS.md specifies per-encounter product behavior. Preserve the original rule for evaluation replay.
- The offline intake checker runs with `python -m src.training.intake`. It writes per-file evidence and split relationships to the private `outputs/intake/report.json`. Inputs, model files and reports stay out of Git. The checker inspects decoded media, mapped boxes, image-level label evidence, exact duplicates and linked capture groups. Similarity candidates, annotated negatives, rights and species identities need review.
- On 3 December 2026 the checker found only the tracked instructions in `data/raw/`, empty prepared splits, empty `data/videos/` and `evaluation/`, and no `models/` directory. Counts were zero for wildlife media, mapped boxes, class maps, weights and independent test clips. License and provenance are unknown. Field inference stays disabled while the project awaits real inputs.

## Verification and next work

On 6 December 2026, 39 local prototype tests passed. The real 62-class YOLOv8n ONNX detector and ByteTrack processed a blank CPU fixture, and the station loaded the lab rules into a disposable database. A webcam index 0 probe returned no frame. No RTSP camera was available for an end-to-end trial.

For the 3 December 2026 intake milestone, the Windows checker reported `awaiting_inputs`. All 32 Python tests passed together (18 synthetic intake tests and 14 existing upload tests). A synthetic training frame and declared test clip were linked across splits through a COCO sequence and a shared recording ID. An image-level label produced zero usable boxes. Chrome launched the password-free demo with an empty store, confirmed the positive case at 1.400 s, the negative case with zero incidents and invalid-upload feedback. Git ignore checks covered private inputs, weights and the local JSON report.

On 3 December 2026, all 14 Python integration tests passed. The positive fixture generated one incident at 1,400 ms and one intent with the same incident ID. The negative generated neither. Invalid admission, idempotent replay/conflict, roles, CSRF, session expiry, masked playback/evidence, missing evidence, retention, atomic rollback, queue restart, mocked Telegram retry/acceptance, SQLite integrity and foreign keys were checked. The Chrome test drove the actual upload form, verified both fixture outcomes, sought/played the source at the incident time, checked invalid-file feedback and signed out. It caught an HTML form mistakenly targeting the JSON API. The endpoints now have distinct names with regression coverage.

Remaining acceptance work includes a physical camera and RTSP trial, a completed YOLOv8s export and comparison, throughput and latency measurements, and authorized live Telegram delivery. The field release still requires locally approved policy, independent validation and operator review. The upload and live validation records are in docs/validation.md.

## Working preferences

Read this file with AGENTS.md, SRS.md and README.md at task start. Preserve approved requirements, keep implementation and documentation aligned, and record meaningful changes here. GitHub main is the default source of truth. Verify then commit and push completed changes. Keep private data, secrets and temporary build files local. Read-only questions need no commit.
