# Dataset upload

Place the original dataset archive or its original directory under a new subfolder here, for example `data/raw/batch-001/`. Include the publisher's class list, annotation instructions, dataset metadata and license if supplied. Preserve original filenames, folder nesting, labels and any original splits. If you have source video IDs, site IDs, capture sessions or known day/night labels, include them beside the data. Unknown information can be marked unknown.

This folder is for **training and evaluation intake**. The local app uses **Uploaded videos → Analyze & notify** for the synthetic first milestone. See the [launch and demo instructions](../../README.md). Operational wildlife footage needs a validated detector and approved mapping.

No species, dataset format or model suitability has been established. The first review inventories files, decodes images, inspects annotations and looks for leakage across related captures. The [model plan](../../docs/model-plan.md) defines the audit and decisions. Raw media stays private and outside Git. Keep a separate copy of the originals before preparing any derived data.
