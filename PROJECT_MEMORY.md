# Wildlife Intrusion Detection project memory

## Objectives and scope

SRS.md v1.0 defines a single-site surveillance product. Operators monitor a webcam or upload a recorded video. Both workflows detect and track supported animals, evaluate encounters against a preset or administrator-managed site policy, and preserve evidence for dashboard review and Telegram alerts. Uploaded incidents retain their clip time and source identity. Audio and thermal sensing are future enhancements.

## Current state and design decisions

- The first local upload milestone runs on Windows. The requirements, design documents, schema and academic proposal remain the baseline. The user approved password-free launch for the local simulator. It starts directly on the upload page with an internal operator identity and separate demo-open store. Station and real Telegram profiles retain named accounts.
- The documented baseline uses OpenCV, Ultralytics YOLOv8 with ByteTrack, Flask and SQLite. Compare YOLOv8n, YOLOv8s and YOLOv8m before selecting release weights. The baseline proposes one active webcam and one concurrent upload job, with live processing taking priority.
- `python -m src.backend --demo` starts Flask on loopback, one upload worker and a separate delivery worker. SQLite uses the original schema. The form and upload API share private staging, format/codec/size/duration/decode validation, request deduplication and a pinned run. Named accounts, scrypt, server-side session expiry/revocation, role checks and CSRF protect browser operations.
- Demo mode generates a positive and negative MP4 and binds each digest to scripted detector output. The positive fixture uses a High lab-only rule, six distinct qualifying slots in ten and one track. The browser shows the annotated JPEG, source playback at the clip offset and delivery status for the same incident ID. The same mask protects evidence, playback and outgoing photos. Private media reads and expiry are audited. The simulator and opt-in private Telegram demo have separate profiles. Ordinary station mode blocks inference.
- README.md describes the original academic comparison with a camera-wide cooldown. SRS.md specifies per-encounter product behavior. Preserve the original rule for evaluation replay.
- Inventory on 3 December 2026 found only the intake README in `data/`, empty image/label split directories, and no files in `evaluation/` or `outputs/`. No wildlife test clips, model artifacts or dataset manifests were found. Proposal visuals are illustrative. Operational inference and field alerts remain disabled.

## Verification and next work

After the password-free change, all 14 Python tests passed again. Chrome launched the real demo with an empty store and closed stdin, opened the upload page directly and completed the positive, negative and invalid upload checks.

On 3 December 2026, all 14 Python integration tests passed. The positive fixture generated one incident at 1,400 ms and one intent with the same incident ID. The negative generated neither. Invalid admission, idempotent replay/conflict, roles, CSRF, session expiry, masked playback/evidence, missing evidence, retention, atomic rollback, queue restart, mocked Telegram retry/acceptance, SQLite integrity and foreign keys were checked. The Chrome test drove the actual upload form, verified both fixture outcomes, sought/played the source at the incident time, checked invalid-file feedback and signed out. It caught an HTML form mistakenly targeting the JSON API. The endpoints now have distinct names with regression coverage.

Next, obtain licensed labeled data, independent positive/negative recordings and capture-group provenance. Audit the inputs, compare YOLOv8n/s/m on common splits, integrate a validated model with ByteTrack and pin its hash/class map and a locally approved policy. Repeat the trial with real footage and an authorized private Telegram chat. No real chat message, species performance, webcam or hardware throughput was verified. Full bot commands and enrollment UI, track-fragment reconciliation, interrupted-run replay, metadata retention, backup/restore, review and the remaining dashboard pages are pending. The executed subset of the acceptance register is in docs/validation.md.

## Working preferences

Read this file with AGENTS.md, SRS.md and README.md at task start. Preserve approved requirements, keep implementation and documentation aligned, and record meaningful changes here. GitHub main is the default source of truth. Verify then commit and push completed changes. Keep private data, secrets and temporary build files local. Read-only questions need no commit.
