# Wildlife Intrusion Detection project memory

## Objectives and scope

SRS.md v1.0 defines a single-site surveillance product. Operators monitor a webcam or upload a recorded video. Both workflows detect and track supported animals, evaluate encounters against a preset or administrator-managed site policy, and preserve evidence for dashboard review and Telegram alerts. Uploaded incidents retain their clip time and source identity. Audio and thermal sensing are future enhancements.

## Current state and design decisions

- The project is at design and dataset intake. Completed artifacts include the requirements, architecture and API contract, dashboard wireframes, bot contract, model comparison plan, acceptance plan, executable SQLite schema and academic proposal materials.
- The documented baseline uses OpenCV, Ultralytics YOLOv8 with ByteTrack, Flask and SQLite. Compare YOLOv8n, YOLOv8s and YOLOv8m before selecting release weights. The baseline proposes one active webcam and one concurrent upload job, with live processing taking priority.
- The schema and design use a durable notification queue to retain delivery state. Privacy-masked evidence and recipient authorization are part of the planned delivery flow.
- README.md describes the original academic comparison with a camera-wide cooldown. SRS.md specifies per-encounter product behavior. Preserve the original rule for evaluation replay.
- The tracked repository contains no detector, dashboard runtime or automated application test suite yet. No runtime bugs have been established. Species coverage, model weights, field thresholds, hardware capacity and measured accuracy remain open.

## Verification and next work

The SQLite schema was applied to a fresh in-memory database and passed SQLite integrity checking. Relative Markdown file links were checked. Product acceptance cases in docs/validation.md remain unexecuted. Throughput, alert delivery and detection performance still require working software and representative inputs.

Follow docs/roadmap.md. First obtain the original dataset, class definitions, licensing and capture-group metadata where available. Audit labels, provenance, duplicates and split independence before training. Compare the three models on common splits, implement and test the webcam and upload workflows, and demonstrate a positive and negative case using an authorized private chat. Record actual results against the acceptance register.

## Working preferences

Read this file with AGENTS.md, SRS.md and README.md at task start. Preserve approved requirements, keep implementation and documentation aligned, and record meaningful changes here. GitHub main is the default source of truth. Verify then commit and push completed changes. Keep private data, secrets and temporary build files local. Read-only questions need no commit.
