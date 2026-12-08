# WildGuard AI — Wildlife Intrusion Detection System

The local station can analyze uploaded videos and monitor a webcam or RTSP camera with a local YOLOv8 ONNX export, ByteTrack and a laboratory threat policy. The password-free synthetic demo remains available for exercising the upload, evidence and simulated Telegram flow without a model. The offline intake checker audits private datasets.

## Station console

Named accounts open the [dashboard](http://127.0.0.1:5000/dashboard) after sign-in. It shows counts from the current SQLite store, seven days of detections by analysis date in IST, incident severity, recent evidence and current system health. Each detection is a retained track encounter. Enabled cameras count configured sources, including idle devices.

Use the sidebar to switch between live monitoring and video analysis. Administrators can also open detection and alert history, manage districts, regions, cameras and registered Telegram users, preview broadcasts and configure delivery. Alert History includes private and regional outcomes. The navigation button collapses the desktop sidebar and opens the mobile menu. The supplied logo, app icon and Poppins fonts load from the local server. Inference and console use work offline with the station dependencies installed. External Telegram delivery requires connectivity.

Form feedback appears beside the submitted form. A duplicate name, invalid location or protected deletion leaves the current page, entered values and selected upload in place. Correct the field and submit again. Success notices appear on the destination page. Each notice has a text label and a dismiss button. If a connection drops during submission, check the current records before retrying.

Delete, remove subscription, unassign camera and stop monitoring open a confirmation dialog. Cancel or press Escape to return to the control that opened it. The server checks permissions, CSRF, current records and deletion constraints when it receives the confirmed action.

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

Open [the upload page](http://127.0.0.1:5000). The local demo starts without a username or password. Keep the terminal open while using it. Ctrl+C stops it.

## Monitor a live camera

Use the existing station Python environment with OpenCV and Supervision. On the prototype host, launch the named-account laboratory station with its existing model manifest and policy.

```powershell
.\.venv\Scripts\python.exe -m src.backend --model outputs/runs/wildlife62-export/model.json --policy models/threat-policy-lab.json
```

1. Open [Live monitoring](http://127.0.0.1:5000/live) and sign in. In **Cameras**, an administrator can add a webcam using its local device index, usually `0`. For an IP camera, choose **RTSP / IP camera** and enter a reference such as `WILDLIFE_RTSP_GATE`. Set that environment variable privately on the host before launching the station. Its value is the camera's `rtsp://` or `rtsps://` URL. The database stores the reference name.
2. For full-frame monitoring, leave **Zone** blank. Otherwise enter a normalized polygon such as `[[0.1,0.1],[0.9,0.1],[0.9,0.9],[0.1,0.9]]`. Enter privacy masks as a JSON list of polygons. Use **Test connection** while monitoring is idle to verify a frame can be read.
3. In **Live monitoring**, select an enabled source with an operator or administrator account and click **Start camera**. The preview shows species, detector confidence, ByteTrack IDs, threat levels and IST. Live boxes appear at 65% confidence and above. Tracking and encounter confirmation still use the configured model and policy thresholds. The station keeps the latest frame in memory and retries failed connections with backoff capped at 30 seconds. It creates a fresh tracker and vote window after each disconnect. Click **Stop camera** before changing a camera configuration.
4. Refresh **Recent camera detections** for tracks confirmed in six of ten sampling slots. Low detections stay in history. Medium, High and Critical detections link to an incident and a privacy-filtered image. External delivery is disabled by default. See [station Telegram setup](docs/telegram.md#station-setup) for the private-chat opt-in.

The same ONNX loader accepts YOLOv8n and compatible YOLOv8s detection exports. Point `--model` to the new manifest once the export is ready, keeping the declared class order and input dimensions consistent with the model and using a compatible lab policy. The live path uses OpenCV CPU inference. Real model and policy assets stay local.

On Windows, USB webcams open with DirectShow at the device's native resolution. If opening fails, the station tries the default OpenCV backend. A disconnected or stalled source retries automatically. Check the station terminal for open failures, empty reads, worker exits and frame timeouts.

## Configure station locations

In **Districts**, choose a state or union territory and one of its official districts. In **Regions**, add the local areas monitored within that district. Video analysis, camera assignment and Telegram registration use the same hierarchy offline. A district with an ambiguous legacy name stays available for administrator verification. Delete asks for confirmation. A separate confirmation page is also available when JavaScript is disabled. A district must be empty, and a region must have no linked camera, subscription, upload or message target. Deactivate an in-use location to retain its history.

## Use regional Telegram alerts

From the repository root, run `.\Start-Station.ps1` to start the existing regional private-test station. The launcher uses the current Windows account to decrypt `%LOCALAPPDATA%\WildlifeIntrusion\telegram-token.enc` (PowerShell DPAPI format) and passes the token in the child process environment. It uses the existing lab-console store, wildlife62 model and Telegram-enabled lab policy. Run `.\Start-Station.ps1 -CheckOnly` to verify the token can be loaded by the station interpreter without contacting Telegram. The normal launch keeps private tester authorization, region, consent and privacy settings in effect.

The regional laboratory network delivers privacy-safe Telegram images for confirmed High and Critical encounters. A live camera uses its assigned region. For a privacy-safe live test, a named administrator can select the photo approval checkbox before starting the camera. Approval lasts for that run and covers only the commissioned private chat or authorized regional private testers. Configured masks always apply. Unreviewed, unmasked live footage produces a diagram for Telegram. For recorded footage, select the video, state or union territory, district and region, then click **Analyze Video**. The authenticated dashboard shows the annotated confirmation frame with any configured masks. Telegram sends a diagram for unreviewed footage. An administrator can approve a privacy-safe recording for a private Telegram test using the upload checkbox. Reviewed masked photos can also be shared using the optional rectangle editor. Playback remains available inside the authenticated station. Messages identify recorded footage as DEMO and include the clip offset and analysis time. Registered users receive alerts for their selected regions while their alerts are enabled.

An administrator enables automatic regional alerts in [Regional settings](http://127.0.0.1:5000/admin/settings). For a private trial, launch with `--regional-test-only` and authorize specific registrations in User Management. Use the [regional launch and verification guide](docs/regional-alerts.md) for the existing station store, prerequisites and troubleshooting.

## Check a wildlife dataset

If this checkout already has the original demo environment, refresh it once with `.\.venv\Scripts\python.exe -m pip install -r requirements-app.txt`. The checker uses Pillow and PyYAML in addition to the demo dependencies.

1. Place an **extracted copy** of the original dataset in `data/raw/batch-001/`, including annotations, the publisher's class map, original splits, source information and license. An archive alone can be inventoried and hashed. The checker reads its contents once you supply the extracted directory.
2. Place at least one independently recorded target-positive clip and one target-negative clip in `data/videos/`. Include human ground truth such as species and encounter times. Record source recording or burst IDs for clips **and** training frames in `data/intake.csv` so shared captures can be found. Use `unknown` for evidence you lack.
3. From the repository root, with the Windows environment above installed, run one command.

```powershell
.\.venv\Scripts\python.exe -m src.training.intake
```

Read the console summary and the private `outputs/intake/report.json` for per-file evidence, label issues, duplicate families and cross-split matches. The command can run on an empty checkout. An exit code of zero means the inspection finished. A reviewer still needs to check box placement, species identities, usage rights and recording independence before training. Synthetic tests run in temporary directories outside the intake inventory. See the [folder layouts, manifest example and report guide](data/raw/README.md).

## Try the upload workflow

1. In **Video analysis**, download **Positive MP4**. Select that file under **Video file** and click **Analyze & notify**. The status page refreshes until the job completes.
2. Choose **Open incident**. The positive fixture confirms one track at **00:01.400** in a three-second clip. Inspect the annotated JPEG, play the privacy-filtered source from the same offset, and match the case ID to the **Telegram notification** panel. **Simulated acceptance** means the local sender handled the photo and caption.
3. Repeat with **Negative MP4**. The job completes with zero incidents and zero notification intents.
4. Try uploading a text file renamed to `.mp4`. The form explains which format to choose. An invalid submission creates no job.

Both downloads are synthetic calibration scenes. The demo identifies their bytes by SHA-256 and applies a scripted track to the positive sample. Renaming a clip preserves its result. To analyze your own recording, launch the named-account station with the model and policy as shown above.

## Private storage and delivery

The server binds to loopback. The default Windows store is `%LOCALAPPDATA%\WildlifeIntrusion\demo-open`. Anyone using the local computer can open this synthetic demo. Previous named-account demo data stays in its original directory. In the station and Telegram profiles, accounts use scrypt password hashes. Sessions expire after 30 minutes idle or eight hours total. The server checks the current role and account status, and forms require a CSRF token. Site viewers can read cases. Operators and admins can upload. Use the default private profile directory or a comparably restricted directory supplied via `--state-dir`.

Each job pins its source, model, policy, zone and privacy choices. Original uploads remain outside the web root. The browser receives a silent playback copy with any selected masks and the annotated confirmation frame. With no masks selected, station users can review the full recording locally. Media routes check profile access and expiration, disable caching and audit access. Upload bytes expire 24 hours after terminal processing and JPEGs after seven days. The app sweeps at startup and hourly while running. Queued jobs survive restart. A job interrupted during processing is marked failed with its committed incidents visible. Check them before deliberately resubmitting.

**Optional private-chat demonstration.** After obtaining permission, verify the recipient's numeric sender and private chat IDs out of band after they start the bot. Configure `TELEGRAM_BOT_TOKEN` privately in the host environment. Append `--telegram` to the demo launch command. This opens a separate `demo-telegram` store, prompts for the local admin account on first setup, and requires administrator authentication to bind the operator or admin recipient. This profile sends synthetic demo alerts through the real Bot API. Its photos and captions carry the DEMO label, uploaded source, clip time and incident ID. Ambiguous sends remain visible as uncertain. The real chat enrollment and delivery still require an authorized end-to-end trial. See the [Telegram contract](docs/telegram.md). The named-account station can also send labeled laboratory alerts for confirmed High or Critical incidents from cameras and uploads after an administrator commissions a private chat.

## Verify the milestone

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The suite runs the synthetic dataset checks alongside the upload integration tests. It generates disposable images, annotations and H.264 clips, uses real decoding and SQLite, and replaces external Telegram requests with a test sender or HTTP mock. To repeat the optional browser check with Node.js, Chrome and the Playwright package available to Node, run `node tests/browser_smoke.cjs`. It launches the same CLI on a separate loopback port with an empty temporary store, drives the upload forms and verifies seek/playback. A second disposable named station exercises duplicate and invalid submissions, camera management, protected deletion, keyboard focus and mobile layout. Both test stores are removed on exit. Use `node tests/browser_smoke.cjs --station-only` to run just the named-station checks. Set `TEST_HTML_VALIDATION=1` with `html-validate` 10 available to Node to also check the rendered HTML source against its HTML standard preset.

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
