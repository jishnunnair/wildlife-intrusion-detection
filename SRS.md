# Multi-Model Smart Animal Detection System for Surveillance

**Software Requirements Specification · v1.0 · 2 December 2026 · Academic design baseline**

| Document control | Record |
|---|---|
| Owner / audience | Project team, academic supervisor, site administrator, wildlife reviewer and acceptance testers |
| Version history | 1.0 establishes the webcam and uploaded-video workflows, local threat policy, system boundaries and acceptance tests. |
| Evidence at issue | Existing academic proposal, workspace README and dependency list, user brief and clarification. The dataset intake directory was empty. |
| Approval state | User confirmed webcam, video uploads with Telegram notifications, and preset or administrator-managed policy. Species, weights, field thresholds and hardware capacity await evidence. |
| Reference framework | Requirements are organized around interfaces, verifiable behavior, constraints and traceability. [ISO/IEC/IEEE 29148:2018](https://www.iso.org/standard/72089.html) |

## 1. Abstract and project overview

An operator monitors a webcam or uploads an animal video. The system locates visible animals, follows them across frames and checks each supported species against the monitored site's rules. When a track meets an approved rule, the system records the evidence and alerts authorized Telegram recipients. An operator can open the same incident on the dashboard, inspect its image and document what actually appeared. Each incident retains its source, model and policy version so that a reviewer can reconstruct the decision.

The project compares three object detection models (YOLOv8n, YOLOv8s and YOLOv8m) and selects one for the first release based on measured detection performance and processing speed. The MVP supports an ordinary webcam and uploaded video. Synchronized audio or thermal sensing remains a future enhancement.

## 2. Purpose, scope and objectives

**Problem.** Continuous human observation is impractical. A generic wildlife label alone gives operators too little information to decide whether a local encounter deserves attention. Repeated warnings and silent capture failures both reduce trust.

**Objectives.** Identify and localize supported species, minimize missed qualifying encounters, suppress routine sightings, distinguish recorded incidents from current ones, and give a human enough context to verify a warning. Measure success on independently annotated recordings and the intended hardware.

| Scope | Contents |
|---|---|
| Confirmed product scope | Webcam monitoring, operator video upload and Telegram notification, boxes and confidence, preset or admin-editable local threat rules, evidence, history, alert logs, review, analytics and seven dashboard pages |
| Proposed implementation baseline | One site on one computer, one active webcam, one concurrent video job, JPEG evidence, private Telegram chats, SQL-backed queue, role-controlled access and versioned rules. Numerical settings in this document are candidate release targets. |
| Optional after initial acceptance | IP/CCTV over RTSP, additional webcams, short clips, region-specific policies, low-light enhancement, crop classifier, GPU export |
| Future investigation | Synchronized audio or thermal fusion, separate-site tenancy, central fleet monitoring and edge packaging. Each requires its own data, permissions and validation. |

**Safety boundary.** A notification requests human attention. The application offers no actuator, pursuit, deterrence or automatic emergency dispatch. A site administrator owns the response procedure.

## 3. Product perspective, users and environment

The application runs locally even when Telegram is unreachable. A webcam is a continuously sampled source. An upload is a finite background job with a progress indicator, media time and explicit completion. A third, evaluation-only replay mode reproduces the proposal's recorded experiment using a test sink. Live and uploaded inputs share model and policy logic, but have independent track and notification identities.

| Actor | Functions and access |
|---|---|
| Viewer | Authenticated, read-only dashboard, evidence and scoped bot queries at the single site. No push subscription by default. |
| Operator | Viewer access plus start/stop an assigned session, upload a clip, review and acknowledge alerts, receive authorized notifications and mute own subscription. |
| Administrator | Operator access plus camera and zone configuration, policy activation, accounts, recipients, retention, health and audit inspection. Can import a preset and record its local basis. |
| Wildlife reviewer / evaluator | Provides local species guidance and ground truth. Access through an appropriate named account if using the dashboard. |
| Telegram / camera / host | External notification service, capture device and local compute/storage dependencies. |

**Constraints and dependencies.** Camera permission, sufficient free disk, a decodable clip, a trained model with an explicit class map, accessible bot credentials, authorized chat enrollment and site policy determine which functions are available. Proposed minimum demo workstation is a four-core CPU, 8 GB RAM and SSD. Start with 720p capture and benchmark a 640-pixel detector input. Training may use a separate GPU. Dataset rights, retention and privacy decisions belong to the site. See [deployment and sizing](docs/architecture.md).

## 4. Terms and decision semantics

| Term | Operational definition |
|---|---|
| Detection | One retained encounter summary for a track in a source run, including its representative bounded observation. Per-frame boxes are transient. |
| Supported species | A stable taxon mapped from a model output and represented in validation. A class name alone does not establish field support. |
| Qualifying observation | A current box whose mapped taxon is wildlife, has an active rule, exceeds or equals its score threshold, and has its bottom-center inside or on the configured zone. |
| Incident / alert | One persisted decision for a qualifying encounter. Delivery attempts and human review are separate records. |
| Confidence | Detector score in [0,1]. Calibration and field performance require measurement. |
| Critical / High / Medium / Low | Critical requires prompt human verification. High requests operator attention. Medium enters the review queue. Low is retained for history. Only Critical and High create danger notifications in v1. |
| Unknown / excluded | Unmapped or ambiguous predictions are review-only when an animal candidate exists. Domestic animal, person, vehicle, other and unlisted wildlife never qualify by policy. A detector may miss an animal entirely. |
| Media time / UTC | Upload timestamps are offsets from video start. UTC records processing, live observation and dispatch. Local time is displayed with offset. Capture date of an uploaded clip may be unknown. |
| ROI / IoU / AP / FPS | Region of interest, intersection over union, average precision, and frames per second. An encounter is a ground-truth animal entering a zone. |

## 5. Requirements register

Each row defines a release obligation or a proposed quantitative gate. Test IDs reference the [validation matrix](docs/validation.md). The numerical gates apply to the declared pilot workload and require site acceptance before field use.

| ID | The system shall… | Verification |
|---|---|---|
| CAM-01 | Open the selected webcam on the capture host, timestamp each sampled frame, and release the device on stop. | T01 |
| CAM-02 | Mark a live source stale after 5 s without a fresh frame, show its last-seen time, reset temporal votes across discontinuities and retry at bounded intervals up to 30 s. | T02 |
| CAM-03 | Let an administrator add, test, disable and rename a camera, assign its location and set a normalized polygon or explicitly select full frame. Preserve historical source names. | T01, T17 |
| VID-01 | Accept an operator's multipart MP4 upload for analysis, assign a persistent job ID, report queued/running/completed/failed state and return the same job for retries with the same request key and bytes. | T03, T04 |
| VID-02 | Validate size, media signature, decodability and duration before inference. Pilot limits are 250 MiB, 10 min, 1920×1080 and H.264 video. Reject invalid content with an actionable reason. | T04 |
| VID-03 | Process accepted uploads by presentation time, preserve clip offsets, and identify every upload result and outgoing alert as recorded media. A new deliberate submission is a distinct job. | T03 |
| DET-01 | Apply the same versioned detector and class mapping to both inputs. Draw bounded boxes, species or unknown label, model score, policy level and observation time on a frame aligned with its annotations. | T05 |
| DET-02 | Maintain track IDs scoped to a run. Record the model hash, source snapshot, temporal settings and policy version used for each persisted decision. | T05, T08 |
| POL-01 | Load an approved preset or allow an admin to define one. Validate model mapping, site, eligible wildlife taxon, score, zone, level, approver and rationale before activation. An empty eligible set produces zero danger alerts. | T06 |
| POL-02 | Require all eligibility conditions on each counted observation. For a track and species require six distinct qualifying samples among the last ten sample slots, counting missing evidence as zero. Excluded categories, low scores and unknown predictions produce zero danger decisions in policy fixtures. | T06, T07 |
| POL-03 | Use one incident per confirmed track and rule in a run. Apply the scoped re-entry cooldown defined in the architecture. Preserve events for separately tracked animals, sources and uploads. | T08 |
| EVT-01 | Persist the decision, evidence metadata and per-recipient delivery intent atomically. Retried evaluation of an incident key yields at most one logical alert per recipient. | T08, T09 |
| EVT-02 | Store one annotated, privacy-filtered JPEG or an explicit evidence failure. Keep the incident accessible during capture, storage or delivery failure. | T09, T15 |
| TEL-01 | Queue Critical and High alerts at confirmation and send the authorized recipient the species, level, score, source kind, name, location, appropriate times, incident ID and evidence when available. | T03, T09 |
| TEL-02 | Enforce account, role, private chat, subscription and mute checks at send time. Support all ten commands in the bot contract and reject unsolicited enrollment. | T10 |
| TEL-03 | Persist API acceptance, delayed retry, permanent failure or uncertain outcome per recipient. Honor Telegram retry delays and recover pending work after restart. | T09, T11 |
| REV-01 | Require an operator identity, timestamp and evidence-based disposition for Critical review closure. Keep acknowledgement distinct from confirmation, dismissal and inconclusive review. | T12 |
| UI-01 | Provide Overview, Live Monitoring with Uploads, Alert Center, History, Analytics, Cameras and Settings, with the role gates, stale/empty states and mobile layouts in the wireframes. | T13 |
| UI-02 | Filter and paginate history by species, UTC interval, source, level and review result. Expose unavailable evidence with the recorded reason. | T13, T15 |
| UI-03 | Show interval-specific track, policy-qualified, generated-alert and Critical counts, online camera count, recent activity, delivery backlog and capture health. Keep upload and live series separately selectable. | T13 |
| UI-04 | Show daily/weekly encounter counts, camera/species distributions, alert frequency and reviewed false-positive fraction with its denominator. Expose zero-denominator metrics as unavailable. | T13 |
| API-01 | Serve the versioned routes, status codes, pagination, input limits, concurrency and error envelope in the interface contract. Authenticated media routes enforce the same role checks as history. | T14 |
| DB-01 | Enforce foreign keys and uniqueness of incident and recipient intents, retain historical configurations used by runs and support schema restore from backup. | T08, T16 |
| SEC-01 | Allow direct operator access for the loopback-only synthetic demo with simulated delivery. For station and external delivery profiles require named accounts with salted slow password hashes, expiring sessions and server-side role checks. Reject cross-site browser writes without a valid CSRF token. | T14 |
| SEC-02 | Keep secrets out of source, URLs visible to users, error responses and logs. Restrict source locators, private evidence, uploads, database and backups to the service identity and authorized administrators. | T14, T17 |
| SEC-03 | Audit policy changes, user/recipient changes, reviews, media access and retention actions with actor, target, UTC time and outcome. Disable an account's sessions and deliveries on revocation. | T10, T17 |
| PRIV-01 | Save event evidence only by default, apply configured privacy masks before display/storage/transmission, expire media under the retention schedule and log the purge. | T15 |
| ML-01 | Produce an intake report covering provenance, labels, corrupt files, duplicate groups, taxonomy, imbalance and independent split groups before training. | T18 |
| ML-02 | Publish model and dataset hashes, class mapping, thresholds, seed, software versions and split manifests for each candidate. Isolate test data from training, augmentation and threshold selection. | T18, T19 |
| ML-03 | Report per-species precision, recall, F1, mAP50 and mAP50–95 as applicable, confusion matrix, event misses, false alarms/hour, FPR/FNR, FPS and latency with denominators and condition slices. | T19, T20 |
| ML-04 | Before field alerting, record a signed per-species minimum encounter recall and maximum false alerts/hour, test support and confidence intervals. Disable field alerting for any species/condition without sufficient evidence or failing the agreed gate. | T19, T24 |
| PERF-01 | On the declared pilot host, target 5 sampled frames/s on one 720p live feed at 640 input, p95 confirmation-to-first-send-attempt ≤2 s online and p95 preview age ≤2 s. Report missed sampling slots and upstream latency separately. | T20 |
| REL-01 | Continue local incident logging for a 15-minute network outage with disk available, show backlog, and resume delivery under the freshness rules when connectivity returns. | T11 |
| REL-02 | Recover committed records and unfinished jobs after process restart, expose degraded dependencies, and restore the tested daily backup with proposed RPO 24 h and RTO 2 h. | T16 |
| USA-01 | Allow keyboard-only upload and Critical review at 360 px and 1280 px viewport widths, with visible focus, text severity labels and an accessible data alternative to every chart. | T13 |
| SCALE-01 | Bound preview buffering to one latest frame per camera and concurrent upload inference to one job. Under saturation defer upload processing and expose queued age and live frame drops. | T20 |
| SAFE-01 | Limit outputs to observations, review records and messages. Display pending human verification on each Critical alert until disposition is recorded. | T12, T24 |

## 6. Use cases

| Use case / actor | Preconditions and trigger | Main success path | Alternative and outcome |
|---|---|---|---|
| UC1 Monitor webcam / operator | Local device permitted, selected camera and model ready. Operator starts monitor. | Frames arrive → preview shows aligned boxes → eligible track confirms → evidence and incident become available. | Unplug device → last fresh time and reconnect state. Empty policy permits observation. |
| UC2 Analyze video / operator | Signed in, chosen site zone, valid file. Operator selects Analyze & notify. | Upload → validate → queue → sample clip → qualifying incident sends labeled Telegram photo → job summary links to results. | Invalid media yields reason. Zero qualifying animals yields completed job with zero alerts. |
| UC3 Verify alert / operator | Authorized user opens incident from dashboard. | Inspect image, source and confidence → acknowledge → record species correctness, disposition and note → audit and analytics update. | Evidence missing or ambiguous → inconclusive with reason. Concurrent edits require reload. |
| UC4 Configure site / administrator | Local expertise or documented site-approved preset and model vocabulary available. | Review taxon mapping and levels → preview gate behavior → activate a version → new runs use it. | Unsupported or excluded taxon fails validation. No preset means monitor-only until configured. |
| UC5 Inspect system / enrolled user | Private chat and active account. | Send status or recent query → receive permitted site summary. | Revoked or unrecognized sender receives generic enrollment guidance. |

```mermaid
flowchart LR
  O[Operator] --> W([Monitor webcam])
  O --> U([Analyze uploaded video])
  O --> R([Review incident])
  A[Administrator] --> P([Activate site policy])
  A --> C([Manage cameras and recipients])
  W --> Q([Check tracked wildlife against policy])
  U --> Q
  Q --> N([Notify eligible recipient])
  N --> T[Telegram recipient]
  V[Viewer] --> H([Browse history and health])
```

## 7. System architecture and data flow

```mermaid
flowchart LR
  WC[Webcam] --> CP[Capture adapter]
  UP[Private upload] --> JD[Validated job decoder]
  CP --> AI[Detector and tracker]
  JD --> AI
  AI --> PE[Zone and threat policy]
  PE --> DB[(SQLite)]
  PE --> FS[(Private evidence)]
  DB --> NW[Notification worker]
  NW --> TG[Telegram]
  DB --> API[Flask API and dashboard]
  FS --> API
  AI --> PV[Masked latest preview]
  PV --> API
```

**Data flow.** The operator supplies bytes and a zone to the private intake boundary. Decode yields frame pixels and source time. Inference emits normalized boxes and scores. Policy joins track votes with the site rule. Persistence writes an incident and delivery intents. External egress contains only authorized caption fields and masked evidence. User reviews flow back to the event log. Component interactions, physical deployment and trust boundaries appear in the [architecture appendix](docs/architecture.md).

```mermaid
flowchart TD
  F[Sample slot] --> B{Mapped wildlife in zone above threshold?}
  B -->|No| Z[Record zero vote or review candidate]
  B -->|Yes| V[Update votes for this track and species]
  V --> K{Confirmed and independent encounter?}
  K -->|No| H[Continue tracking]
  K -->|Yes| L{Approved level}
  L -->|Low| D[History]
  L -->|Medium| M[Review queue]
  L -->|High or Critical| E[Commit incident and eligible deliveries]
  E --> R[Notify and request human review]
```

```mermaid
sequenceDiagram
  actor Operator
  participant Web
  participant Worker
  participant Store
  participant Bot
  participant Telegram
  Operator->>Web: Upload MP4 and choose Analyze and notify
  Web->>Store: Stage private file and persist job
  Web-->>Operator: Job ID
  Worker->>Store: Claim job and pinned configuration
  Worker->>Worker: Decode by clip time and confirm track
  Worker->>Store: Commit incident, evidence reference and outbox
  Bot->>Store: Lease eligible delivery
  Bot->>Telegram: Send photo marked Uploaded video
  Telegram-->>Bot: Message ID or API error
  Bot->>Store: Record outcome
  Operator->>Web: Inspect evidence and record review
  Web->>Store: Commit review and audit entry
```

## 8. Database, software and external interfaces

The single-site baseline uses SQLite on local disk with foreign keys enabled for every connection. The executable [database schema](database/schema.sql) defines keys, constraints, indexes, durable outbox attempts, access, configuration and retention. UTC fields are Unix milliseconds. External IDs are opaque. Per-frame coordinates are normalized to original frame dimensions. Media bytes reside outside the web root.

```mermaid
erDiagram
  ACCOUNT ||--o{ RECIPIENT : enrolls
  ACCOUNT ||--o{ REVIEW : records
  POLICY ||--o{ RULE : contains
  TAXON ||--o{ RULE : classifies
  MODEL ||--o{ MODEL_CLASS : maps
  TAXON ||--o{ MODEL_CLASS : identifies
  CAMERA o|--o{ RUN : supplies
  UPLOAD o|--o{ RUN : supplies
  MODEL ||--o{ RUN : pins
  POLICY ||--o{ RUN : pins
  RUN ||--o{ DETECTION : records
  DETECTION ||--o| INCIDENT : qualifies
  INCIDENT ||--o{ DELIVERY : schedules
  INCIDENT ||--o{ EVIDENCE : supports
  INCIDENT ||--o{ REVIEW : receives
  RECIPIENT ||--o{ DELIVERY : receives
  DELIVERY ||--o{ ATTEMPT : logs
```

OpenCV handles device/file decoding. PyTorch and Ultralytics provide the YOLOv8 comparison and ByteTrack. Flask serves JSON, server-rendered pages and authenticated previews. The bot uses outbound HTTPS with long polling for commands. The host requires camera access, a writable private volume, time synchronization, and outbound internet for Telegram. See the [API and deployment contract](docs/architecture.md), [dashboard wireframes](docs/dashboard.md) and [bot contract](docs/telegram.md).

## 9. Operating quality, risks and exception handling

| Failure / risk | System behavior | Residual limitation / verification |
|---|---|---|
| Rare species, darkness, fog, occlusion | Retain condition-specific misses, evaluate per species and route uncertain observations for review. | Misses can occur with no box at all. Evaluate against independently annotated full clips. |
| Domestic look-alike predicted as approved wildlife | Use hard negatives, local validation, temporal evidence and human dismissal feedback. | Policy can exclude a correctly labeled dog deterministically. A confidently misclassified dog can still trigger an alert. |
| Model missing, hash mismatch or taxonomy drift | Mark inference unavailable and block new inference jobs until assets match. | Health reports camera reachability separately from detector readiness. |
| Storage full, evidence unavailable, database busy | Mark media failure when DB writable. Retry transient locks within a bound. Suspend new analysis and signal degraded health if an incident cannot be committed. | Preserve accessible committed history. Never report an uncommitted alert as sent. |
| Dropped camera, decoder timeout or corrupt upload | Reset sample history, show degraded state, enforce decode limits, fail affected job with a reason and release resources. | No cross-gap temporal confirmation. |
| Telegram unavailable, revoked token or ambiguous send | Queue/retry recoverable failures, stop on permanent errors, expose uncertain delivery and permit audited operator action. | Remote send and local commit cannot form an atomic transaction. |
| Power loss or partial file write | Stage files privately, rename atomically, reconcile orphans and recover queued work using durable identifiers. | Backup/restore drill includes media and database. |
| Sensitive images or stale alerts | Use masks, minimum retention, named private recipients and explicit source, time and delivery age. | External Telegram copies have their own lifecycle. Upload time cannot establish when wildlife was physically present. |

## 10. Verification, acceptance and release

Requirements are accepted against the linked test cases. First establish that two independent runs on the same clip yield the same decisions under pinned settings. Compare the recorded proposal baseline (single-frame vs six-of-ten, camera-wide two-minute cooldown) with the product's per-encounter rule. Then demonstrate one real webcam session and one uploaded video, including a non-target clip and an authorized test chat. Report the actual evidence for each result.

**Lab release** requires all mandatory workflow, access, recovery and interface tests to pass on the declared hardware with no open safety-critical defects. **Field release** additionally requires locally approved policy and retention, sufficient independent day/night coverage, agreed species-level recall and false-alarm limits, measured latency, and documented reviewer sign-off. An unvalidated species remains disabled for field dispatch. Runtime tests are pending dataset, implementation, hardware and authorized recipients. The [validation plan](docs/validation.md) defines denominators, test inputs and reporting.

## 11. Deliverables, references and next decisions

| Companion artifact | Purpose |
|---|---|
| [Architecture, technology and hardware](docs/architecture.md) | Component, deployment and data-flow diagrams, design trade-offs, API contract, failure recovery and resource estimates |
| [Database DDL](database/schema.sql) | Executable initial schema for the proposed pilot |
| [Dashboard design](docs/dashboard.md) | Seven page wireframes, operator flows and responsive/error states |
| [Telegram experience](docs/telegram.md) | Message design, enrollment, commands, privacy, retries and receipt semantics |
| [Dataset and model plan](docs/model-plan.md) | Intake, cleaning, training, experimental design, optimization and export |
| [Validation plan](docs/validation.md) | Test cases, metrics, evidence, release gates and result fields |
| [Roadmap and repository guide](docs/roadmap.md) | Twelve phases, file ownership, setup, execution and troubleshooting |
| [Upload handoff](data/raw/README.md) | Location and instructions for the original dataset |

Before training, obtain the dataset and its class definitions, licensing and capture-group provenance where available. Before enabling site alerts, the administrator selects or supplies the approved preset. Before quoting throughput or field accuracy, record the actual webcam resolution, inference host and evaluation results. Technical references accompany the decisions in each appendix.
