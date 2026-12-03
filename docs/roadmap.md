# Development roadmap and repository guide

The existing academic experiment uses recorded footage, YOLOv8n/s/m, ByteTrack, Flask and SQLite. Its 120-hour proposal is a planning constraint for the recorded prototype. The seven-page product, secure uploads and field validation add scope. Estimate them after intake and a measured vertical slice. The first demonstration milestone is one approved uploaded clip producing one private Telegram photo with a matching dashboard case.

## Twelve phases

| Phase | Tasks | Deliverable | Depends on | Completion criterion | Common mistake |
|---|---|---|---|---|---|
| 1 · Requirements and feasibility | Confirm webcam/upload flow, roles, taxonomy authority, mode and pilot workload. Review wireframes. | SRS, architecture, policy assumptions | Project brief and previous proposal | Supervisor can trace both inputs to messages, evidence and review. | Assuming that a named animal is dangerous everywhere. |
| 2 · Dataset inspection | Inventory original files, rights, labels, condition coverage, duplicate families and splits. | Intake report, issue log, frozen eligible classes | Actual dataset and provenance | Detection task established, exclusions recorded, zero split-group overlap. | Treating a folder of species photos as box-labeled data. |
| 3 · Model selection | Smoke-train, compare n/s/m, select thresholds on validation, freeze output mapping. | Candidate weights, model cards, environment manifest | Accepted data and compute | Frozen candidate has documented validation results and resource footprint. | Selecting weights using test data. |
| 4 · Input integration | Probe host webcam; add bounded, validated upload handling, media-clock decode, disconnect recovery. | Working webcam and finite job adapters | Access to host device and test MP4 | Operator can start/stop webcam and distinguish upload progress from capture time. | Opening an uploaded video as a live source. |
| 5 · Boxes and tracking | Undo resizing, align overlays, draw masked evidence, maintain source-local tracker. | Preview and aligned evidence fixtures | Phases 3–4 | Geometry, rotation and two-animal fixtures pass. | Showing stale boxes on a newer frame. |
| 6 · Local threat classification | Implement rules, region tests, vote window, episode merge and reproducible replay baseline. | Versioned decision engine and policy fixtures | Taxonomy, tracks, site guidance | Exclusion fixtures produce zero danger alerts; second independent animal still qualifies. | Letting a camera-wide cooldown hide a different animal. |
| 7 · Telegram | Build enrollment, commands, sendPhoto, mute and durable delivery contract against a fake sink first. | Bot adapter, contract tests, authorized test message | Incident contract; test token/chat for final send | Positive test clip reaches authorized chat once in healthy operation and errors are visible. | Retrying an ambiguous remote send silently. |
| 8 · Backend and persistence | Apply schema, add transactions, job leases, audit, sessions, media endpoints, backup and restore. | Local API and persistent job/incident store | Initial schema and interfaces from phase 1 | Role, replay, recovery and retention tests pass. | Keeping event, evidence and delivery state only in memory. |
| 9 · Dashboard | Implement the seven approved wireframes, role checks, accessible states and source-separated analytics. | Responsive operator console | API contracts, fixture data, design review | Operators can upload, observe result and close a Critical review at both target widths. | Displaying a recorded clip as a current intrusion. |
| 10 · Integration | Connect capture, uploads, inference, policies, storage, dashboard and bot. | Repeatable positive and negative end-to-end demonstrations | Phases 4–9 | Case ID and source time agree across image, message and history. | Testing only mocked connections. |
| 11 · Testing and optimization | Run scenario matrix, measure resource use, compare policy variants, evaluate export parity. | Signed test record, timings, limitations, release candidate | Frozen model and integrated application | Failed gates have fixes or capability remains disabled. | Reporting model-only FPS as alert latency. |
| 12 · Deployment and documentation | Package services, lock runtime, configure private secrets, run restoration and field shadow trial. | Runbook, backup evidence and release decision | Site permissions, reviewer, hardware and phase 11 | Lab/field readiness explicitly recorded; operator can recover a known case from backup. | Treating a successful lab notification as proof of field performance. |

Implement persistence for the first vertical slice as soon as its contract is stable. Phase numbers organize the academic report; integration tests and UI fixtures can be developed alongside their corresponding components.

## Repository map

The design documents, SQL schema, intake instructions and original proposal are available. The first upload milestone lives in `src/backend/`, `dashboard/` and `tests/`. Its Windows runtime store defaults to the user's local application data directory. The map below also includes planned components and example private storage locations for later phases.

```text
SRS.md                     Product requirements, diagrams and test traceability
README.md                  Entry point plus original recorded-video experiment
requirements.txt           Existing baseline Python dependency ranges
docs/                      Architecture, dashboard, Telegram, model, tests and roadmap
database/schema.sql        Initial single-site relational schema
data/raw/                  Immutable original training data and intake instructions
data/images/{train,val,test}/   Derived reviewed images
data/labels/{train,val,test}/   Matching normalized bounding boxes
data/videos/                Independent labeled recordings for evaluation
data/dataset.yaml           Generated only after taxonomy inspection
models/                    Approved weights, ordered labels and model manifests
src/training/              Intake, conversion, split and training entry points
src/inference/             Preprocessing, detection, tracking, zones and voting
src/camera/                Webcam adapter, file decoder and source clocks
src/backend/               Flask app, API, sessions, jobs and configuration services
src/telegram_bot/          Enrollment, commands, delivery worker and retries
dashboard/templates/       Server-rendered pages and shared components
dashboard/static/          Styles, preview controls and accessible charts
config/                    Non-secret schema, reviewed presets and example settings
tests/                     Fixtures, unit/integration/API/UI and recovery tests
evaluation/                Run manifests, release model cards and aggregate metrics
outputs/snapshots/         Private annotated evidence
outputs/uploads/           Private transient user uploads, separate from data/raw
outputs/logs/              Rotated structured operational logs
outputs/wildlife.sqlite    Runtime database on local disk
output/proposal/           Existing academic proposal, seminar and abstract
```

## Setup and execution

**Available now.** Follow the [Windows launch and demo instructions](../README.md) for the local upload console. The positive and negative fixtures exercise the path through decoding, a scripted detector, an incident and a simulated private notification. The independent wildlife clip and private-chat demonstration still require external inputs. To inspect the schema separately, the following Windows command prints its version, integrity result and foreign-key findings.

```powershell
python -c "import pathlib,sqlite3; db=sqlite3.connect(':memory:'); db.executescript(pathlib.Path('database/schema.sql').read_text(encoding='utf-8')); print(db.execute('PRAGMA user_version').fetchone(), db.execute('PRAGMA integrity_check').fetchone(), db.execute('PRAGMA foreign_key_check').fetchall())"
```

**For the modeling phase.** From the repository root, use a Python version supported by the chosen PyTorch/device combination. An activated shell is optional when the interpreter path is explicit. The current requirements cover the baseline ML, capture, Flask and HTTP client; they do not install a complete product. Record and lock the actual versions after the device smoke test. Install a compatible accelerator build using the [PyTorch selector](https://pytorch.org/get-started/locally/).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -c "import cv2, flask, torch, ultralytics; print(cv2.__version__, torch.__version__, torch.cuda.is_available())"
```

Run the training commands in the [model plan](model-plan.md) from the activated environment, or substitute `.\.venv\Scripts\yolo.exe` for `yolo`. The chosen training CLI and weights must exist before training. The local launcher applies the existing schema, starts one processing worker and one delivery worker, and serves Flask on loopback. Production WSGI, packaged FFmpeg and service deployment remain phase 12 work.

## Debugging and recovery

| Symptom | Inspect | Recovery |
|---|---|---|
| Webcam opens in another app but preview is blank | Host privacy permission, device index, exclusive owner, freshness and capture logs | Release competing capture, test the device in Cameras, restart only the capture run. |
| Uploaded clip ends with zero alerts | Job completion, supported taxa, policy version, zone coverage, sample count, thresholds and excluded reason | Inspect a bounded observation and its gate result. Review labels/validation before changing policy. |
| Job fails before inference | Effective size/duration, MP4 signature, codec, rotation/PTS, free storage and probe detail | Supply a decodable local H.264 MP4 or recover disk space; submit a distinct corrected file. |
| Incident exists but no Telegram message | Source mode, recipient role/enrollment, mute, configuration, outbox, retry time and uncertainty | Fix the recorded cause; manually reconcile uncertain sends using incident ID. |
| Stored times look wrong | Source type, media offset, host UTC and site timezone | Correct the clock/display zone. Do not manufacture a recording date from upload time. |
| Device underperforms | Per-stage latencies, missed slots, RAM/VRAM, backlog and thermal state | Pause uploads, benchmark smaller model/input, then re-evaluate recall and latency. |
| Database or file recovery required | Backup timestamp, schema version, media hashes, pending sends, orphaned staging | Restore to isolated storage, run integrity and foreign-key checks, verify media samples and reconcile leases before enabling dispatch. |

## Next handoff

The offline phase 2 checker is available. Its first repository scan found the intake instructions and empty input locations. The software has synthetic test coverage. Freezing eligible classes requires real, reviewed examples. Place an extracted dataset under `data/raw/batch-001/`, independent positive and negative recordings under `data/videos/` and shared capture identifiers in `data/intake.csv`. Run the [dataset check](../README.md#check-a-wildlife-dataset) before selecting a model. A validated detector, tracker, authorized private-chat trial and webcam trial remain subsequent work.
