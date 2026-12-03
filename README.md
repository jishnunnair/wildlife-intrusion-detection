# Multi-Model Smart Animal Detection System for Surveillance

Start with the [software requirements specification](SRS.md) for the webcam and uploaded-video product. It links to the architecture, database schema, dashboard wireframes, Telegram contract, model plan, tests and development roadmap. The [dataset intake instructions](data/raw/README.md) identify where to place the original dataset. This workspace is at the design and data-intake stage.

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

To install the dependencies in a Python virtual environment, run `python -m pip install -r requirements.txt`.

For a fresh checkout on Windows, run these commands in PowerShell:

```powershell
git clone https://github.com/jishnunnair/wildlife-intrusion-detection.git
cd wildlife-intrusion-detection
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For current usage, follow the dataset intake guide above and review the [validation plan](docs/validation.md). The detector and dashboard are planned components.
