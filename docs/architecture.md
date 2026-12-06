# Architecture, stack and deployment

## One site, two inputs

The webcam is attached to the **computer running the capture worker**. A browser on a phone can view that camera after authentication. A video chosen on the phone or laptop is uploaded to the host explicitly. This distinction avoids accidentally opening the server's webcam when someone selects a file. Both paths join at the decoded-frame interface. One model and one policy engine therefore serve the demonstration.

The local laboratory station supports a host webcam index and RTSP sources resolved from host environment variables. One capture-only process owns the device and publishes its latest sampled frame through shared memory. The live worker serializes inference with uploads, keeps each source's ByteTrack state separate, and opens a fresh tracker and voting window after a discontinuity. A failed capture is retried with delays from 1 to 30 seconds. The authenticated console polls an in-memory masked JPEG and records confirmed live observations in the existing SQLite detection and incident tables. Live runs snapshot the model, policy, name, location, zone and masks. This laboratory path does not queue external notifications.

```mermaid
flowchart TB
  subgraph Host[Single site computer]
    Capture[Webcam capture and bounded buffer]
    Upload[Private intake and durable job queue]
    Decoder[Isolated bounded video decoder]
    Infer[Shared inference scheduler]
    Tracks[Per-run ByteTrack state]
    Policy[Policy and encounter confirmation]
    Media[Masked renderer and evidence store]
    DB[(SQLite on local SSD)]
    Web[Flask dashboard and REST]
    Bot[Outbox and command worker]
    Capture --> Infer
    Upload --> Decoder --> Infer
    Infer --> Tracks --> Policy
    Policy --> Media
    Policy --> DB
    Media --> Web
    DB <--> Web
    DB <--> Bot
    Web --> Upload
  end
  Camera[Local USB webcam] --> Capture
  Operator[Authenticated browser] <--> Web
  Bot <--> Telegram[Telegram HTTPS API]
```

### Component interactions and timing

| Boundary | Input → output | Ownership and failure contract |
|---|---|---|
| Capture | Device index → frame, run ID, source offset, UTC and sequence | Single owner per webcam. Keep newest complete frame. Publish heartbeat and dropped-slot counter. Reconnect with 1, 2, 4…30 s backoff. |
| Intake | Multipart bytes → private file, digest, validated metadata, run ID | Stream with byte cap, use generated object name, sniff and decode locally in a low-privilege process with no network. Bound probe time to 15 s. Clean incomplete staging on disconnect. |
| Scheduler | Frame + pinned model → boxes, labels, scores | Shared model instance, independent tracker per source. Serve due live slots first. Pause upload between frames under load. Never drop upload frames selected for evaluation. |
| Tracking | Original-frame boxes → source-scoped tracks | Preserve orientation, undo letterboxing and clip coordinates. Tracker association may use low-score boxes. Only observations above the policy threshold count as votes. |
| Policy | Track observations + zone + versioned rules → decision | Pin on run start. Publish a policy change by ending/restarting a live run at a defined boundary. Upload retains submission snapshot. Emergency disable stops dispatch immediately. |
| Evidence | Confirmation frame → masked private JPEG and SHA-256 | Exclude configured private regions from analysis; mask pixels again before preview/evidence. Box, source, incident ID and score use this frame's data. |
| Transaction | Decision + staged evidence → detection, incident, evidence reference, outbox | Atomic database transaction with stable decision/recipient keys. An orphaned file can be reconciled. A missing file becomes a visible evidence failure. |
| Notification | Leased intent + current entitlement → API result | Check current account, role, subscription, mute and alert age immediately before sending. Use independent worker. |
| Review | Review form + revision → signed disposition | Update incident, review history and audit together. Return a version conflict on stale writes. |

```mermaid
flowchart LR
  Person[Operator] -->|Clip bytes and chosen location| Intake[Validate and assign run]
  Cam[Camera] -->|Pixels and capture time| Frames[Normalize and sample]
  Intake -->|Pixels and clip time| Frames
  Frames -->|Boxes and scores| Join[Track and join site rules]
  Registry[(Model and policy registry)] --> Join
  Join -->|Incident and masked evidence| Local[(Local stores)]
  Local -->|Caption and photo| Send[Bot worker]
  Send -->|Authorized private message| Chat[Recipient]
  Local -->|History and review queue| UI[Dashboard]
  UI -->|Disposition and actor| Local
```

### Threat policy and identity

1. At commissioning, import an existing local preset if available. Otherwise an admin builds one from validated model labels and locally reviewed guidance. Capture site, effective version, author, approver, reason and per-species thresholds. Recipients and threshold defaults must be visible before activation. An unconfigured site can preview, upload and log observations.
2. Store category separately from threat level. The four levels describe a policy for an encounter at this site. A species can be High here and unlisted elsewhere. Domestic, human, vehicle, other and unknown categories cannot become wildlife rules. A model lacking a species-specific output cannot authorize a species-specific alert.
3. Sample at a proposed 5 Hz. For each active track and candidate species maintain ten consecutive source-time slots (new tracks begin with zeros). A distinct slot contributes at most one vote. Require at least six votes, including a qualifying current box, before confirmation. Use current frame score in the caption. Clear votes on source discontinuity, class ambiguity or identity reassignment. At 5 Hz, six straight hits span about one second from first to sixth sample, before compute/network delays.
4. Set one frozen decision taxon per confirmed episode. Keep Low and uncertain encounters in history; create a review incident for Medium; generate outbox intents for High and Critical. Apply lab rules only to clearly identified demonstration messages. In field mode also require a field-enabled rule. A label change after confirmation is recorded for review, never upgraded solely by repeating inference on that frame.
5. One continuous track produces one event even past the cooldown. For disconnected track fragments, use the prior same-run/same-species confirmed endpoint for up to 120 s of **source** time. Proposed merge requires IoU ≥0.5 with exactly one lost track, no overlapping visibility in time and no competing track match. Reuse its durable encounter key. Separate simultaneous animals retain separate keys. Ambiguous re-entry creates a fresh event flagged for review. Measure both erroneous merges and repeated alerts. A new upload starts a new namespace, including when a user deliberately submits the same bytes again.
6. For the academic comparison, run a separate replay profile that counts each sampled camera frame once when any target appears and applies the existing two-minute camera-wide cooldown. Compare one-frame and six-of-ten voting on identical stored detector outputs. Route this evaluation to a test sink. A normal user upload uses the product workflow with Telegram enabled.

### Durable processing and privacy

Serialize claims with short SQL transactions and lease tokens. Complete writes only while owning the current lease. Uploaded video processing reads presentation timestamps through a local media decoder/probe, with rotation applied. Reject files whose timestamps cannot be reconstructed reliably. Store progress after committed decisions. On interrupted upload processing replay from the beginning with pinned software, sampling, tracker settings and tie-breaking order. Before a resumed worker dispatches anything, reconcile decisions up to the committed offset with persisted keys; on divergence stop for operator review. Duplicate web requests share a per-user idempotency key. An identical key with a different file or analysis configuration returns 409.

Webcam restart creates a new run. Reconcile an outstanding incident near the boundary for operator review; identity across reboots is inherently uncertain. Tag the gap and any suspected repeat. Keep the freshest authorized preview in memory. Store expiry on each evidence object. Proposed defaults are 7 days for evidence, 24 h after terminal processing for uploads and 90 days for event metadata and audits, subject to administrator approval. Protect active jobs from expiry. On expiry remove bytes, mark evidence expired, then purge dependent metadata in foreign-key order at its own deadline. Schedule the sweep hourly. Retire source, user, taxonomy, model and policy records referenced by retained events. A daily encrypted backup rotation must also expire by the approved backup retention period (proposed 7 days).

## Technology decisions

| Layer | Primary choice | Selection reasoning and alternative trigger |
|---|---|---|
| Detection / training | Python, PyTorch, Ultralytics YOLOv8n as the first candidate; compare v8s and v8m | Matches the approved experiment and trains boxes and species labels jointly. Select on event recall, false alerts and target hardware latency. RT-DETR is a valid transformer detector for a later controlled comparison if a GPU and training budget are available. No accuracy ranking is assumed. [YOLOv8](https://docs.ultralytics.com/models/yolov8/) · [RT-DETR](https://docs.ultralytics.com/models/rtdetr/) |
| Species verification | Detector class head | If look-alike confusion dominates on validation, compare a crop classifier using EfficientNet-B0 and MobileNetV3. First requires representative labeled crops, second is a compact mobile candidate. Neither produces full-frame localization by itself. A second stage can discard true positives, so evaluate the full cascade. Keep one learning framework; consider TensorFlow only for an established deployment requirement. [Torchvision models](https://docs.pytorch.org/vision/stable/models.html) |
| Video / tracking | OpenCV, NumPy, local FFmpeg probe/decoder for uploaded media, ByteTrack | OpenCV captures webcam frames; NumPy represents pixels; timestamp-aware file decoding supports VFR and orientation. ByteTrack associates detections across frames. DeepSORT adds appearance features, extra compute and an animal-domain validation burden. Consider it if field clips show costly ID switches. [OpenCV](https://docs.opencv.org/4.x/d8/dfe/classcv_1_1VideoCapture.html) · [ByteTrack](https://arxiv.org/abs/2110.06864) · [DeepSORT](https://arxiv.org/abs/1703.07402) |
| Web / API | Flask, Jinja, same-origin JavaScript and CSS, Chart.js with table equivalents | Reuses the planned Flask dashboard, shares authentication and deployment across seven pages. FastAPI offers typed request validation/OpenAPI when an external API becomes a product. React is justified for a more complex client; Next.js adds a second server, and Tailwind a styling toolchain. Server templates and reusable CSS tokens suffice for the pilot. [Flask deployment](https://flask.palletsprojects.com/en/stable/deploying/) · [FastAPI features](https://fastapi.tiangolo.com/features/) · [accessible charts](https://www.chartjs.org/docs/latest/general/accessibility.html) |
| Persistence | SQLite, Python sqlite3, versioned SQL, private filesystem | Single host and short transactions suit the pilot. Configure busy timeout and serialize competing writes. Evaluate WAL on a supported patched SQLite build on local storage. Adopt PostgreSQL when measured writer contention or multiple hosts require it. SQLAlchemy becomes useful for a second database. Redis is optional when a measured queue bottleneck warrants another service. [SQLite concurrency and WAL](https://www.sqlite.org/wal.html) · [PostgreSQL MVCC](https://www.postgresql.org/docs/current/mvcc-intro.html) |
| Bot / deployment | Telegram Bot API over HTTPS via requests; native host services and production WSGI | Local services simplify USB access and offline persistence. Docker is an optional packaging target after USB, GPU, volumes and restart behavior are tested. Cloud training can use licensed, approved data. Cloud-only inference adds bandwidth and outage dependence. [Bot API](https://core.telegram.org/bots/api) · [WSGI options](https://flask.palletsprojects.com/en/stable/deploying/) |

### Physical deployment

```mermaid
flowchart LR
  subgraph Site[Site LAN]
    USB[USB webcam] --> Host[Inference host]
    Browser[Operator browser] -->|HTTPS| Proxy[Local TLS reverse proxy]
    Proxy --> WSGI[Production WSGI service]
    Host <--> Disk[(Private SSD)]
    WSGI <--> Disk
    Host --> Bot[Local bot service]
    Disk <--> Bot
    Disk --> Backup[(Encrypted backup volume)]
  end
  Bot -->|Outbound HTTPS| TG[Telegram]
  GPU[Optional training GPU] -->|Versioned reviewed weights| Host
```

Keep the database on the host. Use OS access controls and encrypted volume/backups. Bind the server to loopback for a one-laptop demo. Use TLS and named accounts for LAN access. Keep RTSP credentials in a secret store and allow only admin-selected camera hosts/interfaces. Keep the FFmpeg process isolated from remote URL protocols and apply CPU, resolution, wall-time and memory limits. Use opaque media IDs and validated private paths. Include disk headroom, queue age, oldest unsent alert, last frame age, FPS and last successful backup in diagnostics. Structured logs contain correlation IDs, error classes and timings. Scrub tokens, private chat IDs, source URLs and filenames from ordinary diagnostics.

### Hardware and capacity planning

| Workload | Initial engineering estimate | How to size or advance |
|---|---|---|
| CPU demo | 4 CPU cores, 8 GB system RAM, SSD, one USB webcam; prefer 6–8 cores and 16 GB | Try 720p, 5 sampled FPS, 640 inference input, batch 1. Measure decoder, model and renderer separately. Postpone upload frames under live load. |
| Training | CPU for data inspection and a small smoke run. An NVIDIA GPU with roughly 8 GB VRAM is a starting estimate for a small model; 12–16 GB gives more batch-size flexibility. | Start with a small batch, record peak VRAM, reduce batch on OOM. Compare n/s/m only at declared budgets. Verify driver/framework pairing. [PyTorch installation selector](https://pytorch.org/get-started/locally/) |
| GPU inference | Desktop NVIDIA GPU with 6–8 GB VRAM as a pilot candidate; model, backend and image size dominate | Use batch 1 for live latency. Record warm and cold p50/p95 plus peak memory. Benchmark the actual artifact. |
| Edge | Consider Jetson Orin Nano-class 8 GB hardware with local SSD, appropriate power and cooling | Shared memory limits concurrent workloads. Measure sustained performance and thermal throttling with the target JetPack/export combination. [NVIDIA Jetson Orin](https://www.nvidia.com/en-us/autonomous-machines/embedded-systems/jetson-orin/) |
| Camera and network | Ordinary USB webcam for MVP, 720p or 1080p capture. Later RTSP camera on restricted LAN. | Inspect low-light detail at actual animal distance. USB capture needs no internet. A 2 Mbit/s IP stream consumes about 0.9 GB/hour on the LAN. Telegram egress depends on accepted images and recipients. |

Budget storage from measured input sizes. At an **assumed** 250 KiB per JPEG, 100 incidents/day × 7 days consumes about 171 MiB. Ten maximum-size uploads occupy 2.44 GiB before cleanup. A decoded 1280×720 BGR frame occupies about 2.64 MiB before copies, tensors, tracker state or model weights. A hypothetical 3 million FP32 parameters occupy about 12 MB for the parameters alone. Measure the exported file, peak process RSS and accelerator memory separately. Reserve space for staged uploads, SQLite journal, backups and OS operations. Monitor free space before admission. Use a UPS if field continuity matters and test restart after power loss.

## REST interface contract

For release review, record the license of the dataset, pretrained weights, training code and exported runtime separately. Verify the distribution arrangement before sharing weights or packaging the application. [Ultralytics licensing](https://www.ultralytics.com/license)

All routes below are under `/api/v1`. Methods returning collections accept `limit` (default 25, maximum 100) and an opaque cursor ordered by UTC time and ID. Filters use stable IDs, ISO-8601 UTC intervals with inclusive start/exclusive end, and enumerated values. The pilot grants site-wide reads to named members. Actor and ownership come from the authenticated session. Role changes take effect at the next protected request.

| Route | Access | Request and result |
|---|---|---|
| POST /session, DELETE /session | Public login / signed-in logout | Credentials → secure HttpOnly SameSite cookie and CSRF bootstrap; invalid credentials return generic 401. Logout revokes the session. |
| GET /health | Viewer | Capture, inference, storage, bot and backup states with timestamps. Public health probe returns only availability. |
| GET, POST /cameras; PATCH, DELETE /cameras/{id} | Viewer reads, admin writes | Name, location, device reference, ROI and masks. Validate polygon bounds and revision. Delete disables and ends capture. |
| POST /cameras/{id}/test | Admin | Probe device and return masked short-lived preview or device-busy/permission reason. |
| POST /cameras/{id}/runs; POST /runs/{id}/stop | Operator | Validate ready dependencies, start live run with 201; stop releases device or ends own upload job at a frame boundary. |
| POST /uploads | Operator | Multipart file, location, ROI/mask or selected profile and mode; Idempotency-Key required. 202 returns upload_id, run_id, state and status URL. Repeated identical request returns original resource. |
| GET /runs/{id}, /runs/{id}/preview | Viewer | Source, progress, offsets and counts; authorized masked JPEG or 503 with last-seen time. Poll preview with cache disabled. |
| GET /detections, /alerts, /alerts/{id}, /evidence/{id} | Viewer | Filtered summaries, incident detail and protected JPEG. Expired evidence returns 410 and reason. |
| POST /alerts/{id}/reviews | Operator | Outcome, note and expected revision → 201 review or 409 conflict. |
| GET /analytics, /summary | Viewer | Source-selectable buckets, filters, denominators, freshness and health. |
| GET /settings; POST /policies; POST /policies/{id}/activate | Viewer sanitized reads, admin writes | Validate draft, available classes and documented local basis, then atomically retire previous and activate. |
| GET, POST /users, /recipients; PATCH /users/{id}, /recipients/{id}, /settings | Admin | Manage enabled state, role, channel preferences, retention and timezone. Reject disabling the last enabled admin. Return redacted configuration. |
| GET /audit; POST /deliveries/{id}/retry | Admin | Paginate audit or requeue eligible failed/uncertain delivery after an explicit reason and duplicate warning for uncertain sends. |

Success returns resource IDs and UTC fields. Errors use `{"error":{"code":"VIDEO_CODEC","message":"Choose an H.264 MP4.","request_id":"…"}}`. Use 400 for malformed data, 401 for missing/expired identity, 403 for forbidden operations or CSRF failure, 404 for unavailable resources, 409 for concurrency, 413 for size, 415 for format, 422 for invalid content, 429 for throttling and 503 for dependency exhaustion. Normalize output encoding, bind SQL parameters and validate remote source references against admin configuration. Proposed session inactivity limit is 30 min and absolute lifetime 8 h. Throttle failed logins per account and source (initially five per five minutes), rate-limit uploads to available disk and per-user jobs, use salted Argon2id or scrypt and rotate secrets through host configuration.
