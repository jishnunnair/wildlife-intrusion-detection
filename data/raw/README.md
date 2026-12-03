# Dataset intake

Keep the original files and publisher documentation together in a new batch directory. Preserve filenames, split assignments, annotations, camera or recording IDs and license terms. Use an extracted copy for inspection. Archives receive a checksum and require local extraction before their contents can be assessed.

## Where each input goes

| Repository-relative path | Contents |
|---|---|
| `data/raw/batch-001/` | Original dataset. For YOLO, place `classes.txt` (one name per line in ID order) or `data.yaml` with an ordered `names` list or index mapping at the batch root. Keep any source and license documents here. |
| `data/raw/batch-001/images/train/frame001.jpg` | Example training frame. Keep the corresponding `labels/train/frame001.txt`. Nested folders and the equivalent `train/images` and `train/labels` layout are supported. |
| `data/raw/batch-001/annotations/instances.json` | Optional COCO export containing `images`, `categories` and `annotations`. Use original category IDs and relative image paths. For example, `images/train/frame001.jpg` can resolve from the batch root. |
| `data/images/{train,val,test}/`, `data/labels/{train,val,test}/` | Optional prepared YOLO copies with matching stems and subpaths. Place their class map at `data/dataset.yaml`. Duplicates between original and prepared files appear in the report. |
| `data/videos/` | Independent target-positive and target-negative recordings. Provide human labels with species and encounter entry/exit offsets where available. Keep any original ground-truth files with the clips. |
| `evaluation/` | Additional held-out inputs and evaluation annotations. Images in a named split or with an explicit manifest split can participate in split checks. Generated media under `evaluation/runs/` are inventoried as run artifacts. |
| `models/` | Optional existing weights and their own ordered class map and source documentation. The checker hashes recognized weight files. A weight file still requires separate validation. |
| `data/intake.csv` | Optional private per-file declarations for provenance, rights, split, capture group and clip role. |

## Capture and source declarations

Save `data/intake.csv` as UTF-8. The required column is `path`, spelled exactly as inventoried relative to the repository root. Include one row per file for which you have information. Extra columns can retain your own notes. This **synthetic example** illustrates a training frame and two separately recorded evaluation clips.

```csv
path,split,capture_group,source,license,clip_role
data/raw/batch-001/images/train/frame001.jpg,train,site-a-recording-01,example provider,unknown,
data/videos/positive.mp4,test,site-b-recording-06,unknown,unknown,positive
data/videos/negative.mp4,test,site-b-recording-11,unknown,unknown,negative
```

Use the same stable `capture_group` for all frames, bursts, edits and clips from a related capture. Use globally distinct identifiers for unrelated recordings across batches. The checker also links images with an explicit COCO `seq_id` within one raw batch. Supply `train`, `val` or `test` for a known split. Directory split names supply a fallback. Clips placed in `data/videos/` or `evaluation/` default to intended test inputs. A conflict between a declared split and an explicit directory split is reported as unresolved.

Missing provenance and license information appears as `unknown`. The checker also reads an explicit COCO dataset URL and a named or linked license associated with an individual image. It flags differences with CSV declarations for review. A nearby license document appears in the inventory. A reviewer determines which permissions apply to each file.

## Running and reading the audit

From the repository root after the [Windows setup](../../README.md#run-on-windows), run:

```powershell
.\.venv\Scripts\python.exe -m src.training.intake
```

The latest report is written to `outputs/intake/report.json`. Intake media, manifests, weights and reports in the locations above are Git-ignored. The upload console stores its own private demo fixtures elsewhere.

| Report field | How to use it |
|---|---|
| `inventory`, `media` | Find file paths, archived inputs, weight candidates, supplied rights/source, media checksums and decode results. Inspect `corrupt` and `unchecked` reasons before using a file. The video check decodes the first motion-video stream through its end. |
| `annotations` | Read the original class names, image status, per-split usable box counts and row-level problems. YOLO uses normalized center coordinates and size. COCO uses pixel top-left coordinates and size. Usable boxes require a mapped class, a decoded image and valid in-bounds geometry. Counts include repeated files. The report distinguishes image-level labels, class-folder hints, missing labels and empty annotations. |
| `relationships` | Review confirmed byte/pixel duplicate families and split overlaps, including chains linked by a common capture ID. Image similarity candidates require manual review. Check the lists of missing split and capture information. |
| `test_clip_candidates` | Check the declared positive/negative role, decode status and split links for each intended test clip. Independently review the source recording and human annotations. A renamed, trimmed or re-encoded clip can evade an exact-file check. |
| `intake_issues` | Resolve unreadable locations, skipped links, inconsistent splits, duplicate manifest entries and paths that do not match an input. Re-run after corrections. |

The checker reads COCO JSON up to 64 MiB per document in an extracted raw batch. Larger files, XML/VOC and other unsupported annotation layouts require a separate format review. Positive/negative clip roles are declarations. A reviewer still needs to inspect example overlays, verify negatives and compare the test recordings against the training sources. Training and field alert eligibility follow the [model plan](../../docs/model-plan.md).
