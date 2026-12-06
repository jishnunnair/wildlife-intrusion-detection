# Operator dashboard · interaction design and wireframes

The first question on opening the console is “Does anything need my attention?” On receipt of a Telegram alert it becomes “What did the camera or uploaded file actually show?” The primary navigation connects those two tasks. All wireframes below show design states. Bracketed values bind to actual observations.

## Visual system and navigation

Use a charcoal workspace (#10161B), slightly raised panels (#192229), high-contrast primary text (#EDF3F5) and muted metadata (#B0BDC4). Teal (#64D9BC) marks selected controls and healthy connections. Reserve coral (#FF827C) for Critical, amber (#F4BA69) for High and blue (#8DBBFF) for review. Pair color with a text label and icon. Use Inter or the system sans-serif for controls and tabular numerals for scores, offsets and time. Use a 12-column desktop grid, 8 px spacing increments, at least 44 px touch targets and clearly visible focus outlines. Keep buttons with their affected object.

Persistent desktop rail in task order: Overview, Live Monitoring, Alert Center, Detection History, Analytics, Cameras, Settings. Header shows site name, site timezone, account menu and data freshness. On narrow screens use a menu button, page title and immediate action. A deep link restores the selected incident or run after sign-in. Preserve filters when returning from detail. Keep a visible distinction between Live webcam, Uploaded video and Evaluation. Evaluation data is excluded from operational totals by default.

## 1 · Overview

```text
Overview                       [Site ▼]  [Today ▼]  [Live + uploads ▼]
┌──────────────┬───────────────┬────────────┬────────────┬─────────────┐
│ Encounters   │ Policy hits   │ Cameras up │ Alerts     │ Critical    │
│ [tracks]     │ [High + Crit] │ [up/total] │ [incidents]│ [incidents] │
└──────────────┴───────────────┴────────────┴────────────┴─────────────┘
┌────────────────────────────────────┬────────────────────────────────┐
│ Encounters by hour   [View table]  │ Needs review                   │
│ time →     live ━   uploaded ┄     │ [level] [species] [age] [Open] │
├────────────────────────────────────┼────────────────────────────────┤
│ Recent activity                    │ System health                  │
│ [time] [source] [event]            │ Camera · Detector · Bot · Disk │
└────────────────────────────────────┴────────────────────────────────┘
```

Count each retained track once. Policy hits count distinct High/Critical qualifying encounters before cooldown suppression; Alerts counts created High/Critical incidents, independent of recipient count. Critical is the Critical subset. Clicking a tile opens the filtered history, camera or alert list. Camera health uses current status regardless of date range. Empty site shows “Connect webcam” to admins and “Analyze video” to operators. Partial failure keeps successful panels visible with per-panel last-updated times and Retry. On phones, show Critical and Needs review first, then a two-column KPI grid and chart/table.

## 2 · Live Monitoring and video upload

```text
Live Monitoring                   [ Webcam | Uploaded videos ]
┌──────────────────────────────────────────┬─────────────────────────┐
│ [Camera ▼]  ● Live / stale  [last frame] │ This session            │
│                                          │ Started · Location      │
│      ┌─ [species] [score] [level] ─┐     │ Processed FPS · Drops   │
│      │                             │     │ Current tracks          │
│      └─────────────────────────────┘     │ [ID] [species] [score]  │
│ [captured time and UTC offset]           │ [Open related incident] │
└──────────────────────────────────────────┴─────────────────────────┘
[Start webcam]  [Stop session]  [Show boxes]  [Show zone]

Uploaded videos                         [Choose H.264 MP4]
[File name] [Site location / zone ▼] [Privacy masks] [Analyze & notify]
Telegram [ready / setup needed]     Audience [eligible private recipients]
Queue   [file] [Queued / Analyzing] [clip offset / duration] [Cancel]
Result  [encounters] [qualifying alerts] [delivery status] [View detections]
```

Camera selection chooses the device on the inference host. Show both the latest frame and its timestamp; a stale frame dims under “Disconnected · last frame at …”. The toggle changes local visualization only. Render overlay coordinates in the image's coordinate space before fitting the frame. Keep boxes aligned during resizing and rotation. No active camera shows “Start webcam” or admin setup.

Uploading is a complete path from file picker to notification. Show accepted size, codec and duration beside the picker. Preview the chosen location and full-frame or saved zone, show “Uploaded video” on results, and keep transfer progress separate from inference progress. If Telegram is unavailable, explain that local analysis continues and show the delivery state. Show “Completed · No qualifying wildlife” on a valid negative clip. Never display a live badge or infer the date of recording. Unsupported files preserve the form and show the specific limit; retrying a network transfer retains the request key. Mobile places preview first, with run controls and a collapsible track list below it. Upload remains available without webcam permission.

## 3 · Alert Center

```text
Alert Center   [Open ▼] [Critical / High / Medium ▼] [Source ▼] [Time ▼]
┌─────────────────────────┬─────────────────────────────────────────┐
│ Priority queue          │ [Level] [species]  ·  [incident ID]      │
│ [Critical] [source/time]│ [Uploaded video / Webcam] [location]     │
│ [High]     [source/time]│ ┌──────── annotated evidence ─────────┐  │
│ [Medium]   [source/time]│ └─────────────────────────────────────┘  │
│                         │ Score · Rule version · Clip/capture time │
│                         │ Telegram status · Review history         │
└─────────────────────────┴─────────────────────────────────────────┘
                      [Acknowledge] [Review outcome ▼] [Note] [Save]
```

Sort unreviewed Critical first, then High and Medium, by newest within each level. Medium is marked “Review only.” Acknowledging records who has seen the case; closing records confirmed, false positive or inconclusive and a required note. Read-only viewers see the history. Open queues with no records show “No alerts awaiting review.” An expired image shows its expiry reason; inconclusive remains available. When another reviewer saves first, show the new state and offer reload while keeping the draft note. On mobile, use list → detail → Back, restoring scroll position.

## 4 · Detection History

```text
Detection History       [Search ID or species]              [List | Gallery]
[Date range] [Species] [Source / camera] [Location] [Level] [Review] [Clear]
┌──────────────────┬───────────────────┬───────────────────┐
│ [evidence/thumb] │ [metadata only]   │ [evidence/thumb]  │
│ [species] [score]│ [species] [score] │ [species] [score] │
│ [level] [source] │ [level] [source]  │ [level] [source]  │
│ [time / offset]  │ [time / offset]   │ [time / offset]   │
└──────────────────┴───────────────────┴───────────────────┘
                         [Load more]
```

Cards open encounter detail with original camera/file name, location, observation or analysis time, clip offset, model, policy, decision reason and linked incident. Routine detections can be metadata-only. Distinguish an expired image from an encounter for which none was captured. A filter with no matches offers “Clear filters”; an empty installation offers the first upload. Fetch errors retain the current result page and filters. Use a single column on phones, with filters in a labeled drawer.

## 5 · Analytics

```text
Analytics             [Last 7 days ▼] [Day | Week] [Source ▼] [Camera ▼]
┌───────────────────────────────────┬──────────────────────────────┐
│ Encounters and alerts over time   │ Species distribution         │
│ [line / accessible data table]    │ [ranked bars + counts]       │
├───────────────────────────────────┼──────────────────────────────┤
│ Camera activity and alert rate    │ Reviewed false positives     │
│ [camera] [hours online] [alerts/h]│ [dismissed / adjudicated]    │
│                                   │ [pending] [inconclusive]     │
└───────────────────────────────────┴──────────────────────────────┘
```

Click a bar to open filtered history. Use site-local day/week boundaries and show timezone. Normalize live activity by observed online hours, upload activity by analyzed media hours, and label the denominator. Show chart and table views. The reviewed false-positive fraction divides false positives by confirmed plus false positives; display the reviewed counts and pending cases. True detector FPR requires labeled negatives from evaluation. An empty period displays zero totals and “Insufficient reviewed cases” for undefined rates. Failed aggregation shows the last successful query time and Retry. Stack all four panels vertically on mobile.

## 6 · Cameras

```text
Cameras                                                     [+ Add camera]
[Name] [Location] [USB index] [Online / stale / disabled] [Test] [Edit]
┌────────────────────────────────────┬───────────────────────────────┐
│ Masked test frame                  │ Name [         ]              │
│ [draw zone polygon] [privacy mask] │ Location [     ] Device [ ▼ ] │
│ [undo point] [full frame]          │ [Test connection] [Save]      │
└────────────────────────────────────┴───────────────────────────────┘
                                        [Disable and remove from list]
```

Only admins change devices. Test checks the selected webcam without stealing it from an active run. Draw at least three non-collinear vertices, reject self-intersection, and preview the saved region using normalized coordinates. Provide editable numeric vertices for keyboard users. Removing a camera requires confirmation, stops capture and preserves historical labels. Empty inventory offers Add camera. Permission denied, device busy and device absent have distinct messages. Mobile stacks test preview over the form and supports full-frame selection without drawing.

## 7 · Settings

```text
Settings   [Species policy] [Telegram] [Users] [Storage and privacy]
Active version [v… / Observe only]     Site [name]       [Import preset]
[Taxon] [Category] [Eligible] [Level ▼] [Min score] [Field qualified]
[Local basis and approver]   [Preview on fixtures] [Activate version]

Telegram   [Configured / Missing] [Authorized recipients] [Test delivery]
Users      [Name] [Role] [Enabled]           [Add / Change access]
Storage    [Evidence days] [Raw upload hours] [Metadata days] [Save]
```

An existing site preset is the first choice. When none exists, an admin builds the policy here. Show unmapped labels, disabled field classes and excluded categories. Preview a proposed change against a fixture set before activation. Activation records a version and timestamp. Warn that changing an active webcam's policy starts a new session. User management includes revocation and role changes. Telegram displays masked connection state, recipient preferences, test outcome and token-reference configuration. The token remains in the host secret store. Test delivery requires an intentional admin action to a selected enrolled recipient. Empty policy explains “Monitoring available · Danger notifications disabled.” Invalid thresholds, unverified mappings, stale revisions and invalid retention return per-field messages. On mobile use section selector and full-width forms. Never reveal credentials through a copy or reveal control.

## Regional administration

The implemented lab extension adds an administrator-only console at `/admin`. It provides district and region management, camera assignment, user management, live monitoring links, detection and alert history, broadcast previews and settings. The existing live console owns camera configuration, connection tests, preview and start/stop controls. See the [regional administration guide](regional-alerts.md).

## Review checklist for the design

Walk through three scenarios before coding the pages: a webcam disconnect while an operator is watching, an uploaded clip that produces a Telegram photo and a negative clip that completes with zero alerts. At both target viewport widths, a reviewer should be able to identify source type, source time, policy level, notification status and the person responsible for the final disposition.
