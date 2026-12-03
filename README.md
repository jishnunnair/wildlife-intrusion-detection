# Multi-Model Smart Animal Detection System for Surveillance

The first runnable milestone lets a named operator upload a video, follow its processing status and open an incident with an evidence image, playable source, clip time and Telegram delivery state. It runs on one computer using Flask, OpenCV, FFmpeg and the existing SQLite schema. The demo uses scripted detector outputs and a local Telegram simulator.

## Run on Windows

Use PowerShell from the repository root. Install Python 3.13 and a full FFmpeg build with `ffmpeg`, `ffprobe` and the `libx264` encoder on PATH. On Windows, `winget install --id Gyan.FFmpeg --exact` provides the FFmpeg package used here. Open a new PowerShell window after installing it. For a fresh checkout, set up the app dependencies once:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-app.txt
```

**Launch command**

```powershell
.\.venv\Scripts\python.exe -m src.backend --demo
```

On the first launch, the terminal prompts for a named administrator and a password of at least 12 characters. Open [the local console](http://127.0.0.1:5000) and sign in. Keep the terminal open while using the app. Ctrl+C stops it. Subsequent launches reuse the database and accounts. To add a separate operator or viewer, stop the app and run the same command with `--add-user operator` or `--add-user viewer`, then relaunch. Administrators can also run the operator demo.

## Try the upload workflow

1. In **Uploaded videos**, download **Positive MP4**. Select that file under **Video file** and click **Analyze & notify**. The status page refreshes until the job completes.
2. Choose **Open incident**. The positive fixture confirms one track at **00:01.400** in a three-second clip. Inspect the annotated JPEG, play the privacy-filtered source from the same offset, and match the case ID to the **Telegram notification** panel. **Simulated acceptance** means the local sender handled the photo and caption.
3. Repeat with **Negative MP4**. The job completes with zero incidents and zero notification intents.
4. Try uploading a text file renamed to `.mp4`. The form explains which format to choose. An invalid submission creates no job.

Both downloads are synthetic calibration scenes. The demo identifies their bytes by SHA-256 and applies a scripted track to the positive sample. Renaming a clip preserves its result. A different clip requires real inference. Launching without `--demo` opens a separate station with inference disabled. The repository has no wildlife recordings, dataset labels, validated weights, release class map or operational detector adapter.

## Private storage and delivery

The server binds to loopback. The default Windows store is `%LOCALAPPDATA%\WildlifeIntrusion\demo-local`. Accounts use scrypt password hashes. Sessions expire after 30 minutes idle or eight hours total. The server checks the current role and account status, and forms require a CSRF token. Site viewers can read cases. Operators and admins can upload. Use the default private profile directory or a comparably restricted directory supplied via `--state-dir`.

Each job pins its source, model, demo policy, full-frame zone and privacy mask. Original uploads remain outside the web root. The browser receives a masked, silent playback copy and the same masked evidence image used by the sender. Media routes check the session and expiration, disable caching and audit access. Upload bytes expire 24 hours after terminal processing and JPEGs after seven days. The app sweeps at startup and hourly while running. Queued jobs survive restart. A job interrupted during processing is marked failed with its committed incidents visible. Check them before deliberately resubmitting.

**Optional private-chat demonstration.** After obtaining permission, verify the recipient's numeric sender and private chat IDs out of band after they start the bot. Configure `TELEGRAM_BOT_TOKEN` privately in the host environment. Append `--telegram` to the demo launch command. This opens a separate `demo-telegram` store, prompts for the local admin account on first setup, and requires administrator authentication to bind the operator or admin recipient. Only this profile uses the real Bot API. Its photos and captions carry the DEMO label, uploaded source, clip time and incident ID. Ambiguous sends remain visible as uncertain. The real chat enrollment and delivery still require an authorized end-to-end trial. See the [Telegram contract](docs/telegram.md).

## Verify the milestone

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite generates disposable H.264 clips, uses real decoding and SQLite, and replaces external Telegram requests with a test sender or HTTP mock. To repeat the optional browser check with Node.js, Chrome and the Playwright package available to Node, run `node tests/browser_smoke.cjs`. It launches the same CLI on a separate loopback port with a temporary account and store, drives the upload forms, verifies seek/playback and removes its test state.

For execution results and remaining acceptance gates, see the [validation record](docs/validation.md#upload-milestone-execution--3-december-2026). [SRS.md](SRS.md) governs the full product, including webcam monitoring, the seven dashboard pages and field qualification. The [roadmap](docs/roadmap.md) and [dataset intake instructions](data/raw/README.md) describe the next inputs.

## Original academic experiment

**Multi-Species Wildlife Intrusion Detection, Tracking and Real-Time Alerts Using YOLOv8**

The prototype will monitor recorded video from a defined area, such as a farm entrance, in any region. During dataset preparation, select target wildlife classes with enough labelled images and independent video clips to train and evaluate each class. Record the supported class list with the results.

## Phase 1 folder structure

```text
College Project/
├── requirements.txt
├── data/
│   ├── raw/                 Original public images and annotations
│   ├── images/              YOLO images in train/, val/ and test/
│   ├── labels/              Matching bounding boxes in train/, val/ and test/
│   └── videos/              Recorded clips for tracking and alert evaluation
├── src/                     Dataset preparation, training, tracking and alert code
├── dashboard/
│   └── templates/           Flask incident-history pages
├── evaluation/              Model comparisons and alert measurements
└── outputs/
    └── snapshots/           Alert images, with the SQLite database under outputs/
```

## Project phases

1. Set up the folders and Python dependencies.
2. Prepare labelled examples for each target wildlife class. Include empty scenes, people and livestock as negative examples when no target wildlife is present. Keep every frame from a source video in the same split.
3. Train YOLOv8n, YOLOv8s and YOLOv8m using the same data and settings.
4. Track animals with ByteTrack. Count each sampled frame once if any target animal is visible in the monitored area. Confirm an alert when at least six of the last ten sampled frames qualify. Apply a two-minute cooldown per camera using video time. Send the annotated snapshot, detected class names, time and camera name through Telegram.
5. Display the SQLite incident log and recorded species on a Flask dashboard.
6. Compare precision and recall per class, overall mAP@0.5, processing FPS and false alarms per hour on held-out recordings. Compare single-frame alerts with six-of-ten confirmation using the same detections and cooldown. Measure missed intrusion events and time to first alert.

For model training, install the additional dependencies with `python -m pip install -r requirements.txt` in a suitable ML environment. Keep the camera-wide cooldown for academic replay. The upload milestone confirms per track and job under the SRS product policy.
