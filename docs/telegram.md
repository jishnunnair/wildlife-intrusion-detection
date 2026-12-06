# Telegram operator experience

An operator can receive a wildlife alert while away from the dashboard. Every push identifies whether the observation came from a webcam or an uploaded recording. The event ID connects the photo, dashboard case, delivery log and human decision. Chat membership alone grants no access.

## Commissioning

1. An administrator opens the official **@BotFather** chat, issues `/newbot`, supplies the display name and bot username, and receives the token privately. Configure the command menu below with BotFather. [Telegram bot setup](https://core.telegram.org/bots/tutorial)
2. Store the token under the service's secret name `TELEGRAM_BOT_TOKEN`. A service manager or protected local secret store injects it at runtime. A local development environment file, if used, is private to the service user and excluded from version control. Rotate through BotFather and restart the worker on exposure. Suppress request URLs and HTTP debug traces because the Bot API URL contains the token.
3. Each intended recipient opens a private conversation and sends `/start`. A single polling worker reads the update and obtains numeric `from.id` and `chat.id`. Return a short enrollment reference or the sender's own IDs privately. The admin verifies identity out of band and enters the pair against an existing named account under Settings → Telegram. Private chat, sender ID, active account and binding must all match on each command. Group/channel updates are ignored. Do not enroll based on a mutable username.
4. Admin selects enabled levels for each operator or admin, then explicitly sends a **TEST** message to the selected recipient. Show API result and timestamp. Viewers may use read commands once enrolled. Push alerts require an operator/admin role. A revoked or muted recipient receives no new alert.
5. Configure outbound HTTPS and run one long-polling consumer. Clear an earlier webhook when switching to polling; persist the processed update cursor after applying command effects. Idempotently process a replayed update, e.g. storing the mute expiry and cursor in one transaction. The API supports polling via `getUpdates`, sending text via `sendMessage` and uploading photos via multipart `sendPhoto`. [Telegram Bot API](https://core.telegram.org/bots/api)

## Notification content

Proposed upload caption, rendered with actual values at send time:

```text
HIGH · Wildlife detected · Uploaded video
[Locally approved species] · detector score [xx.x%]
File: [display name] · Location: [selected location]
Clip time: [hh:mm:ss.s] of [duration]
Analyzed: [date, time, timezone]
Detection: [detection ID] · Incident: [incident ID]
Human review pending
[Annotated, privacy-masked image]
```

For a webcam, use “Live webcam,” camera name, configured location and captured date/time with offset. In lab mode prepend “DEMO”. For Critical prepend “CRITICAL · Verify now”. Never label upload processing time as capture time. Sanitize filenames and labels; send plain text or escape Telegram formatting. Keep text within the platform caption limit and use the dashboard for long notes. If evidence failed, send a text alert containing the same ID and an explicit “Image unavailable” reason. A successful API response confirms Telegram accepted the message. User acknowledgement comes from the dashboard.

## Command contract

| Input | Who | Response and side effect |
|---|---|---|
| /start | Anyone in private chat | Unenrolled user sees enrollment instructions for their own account only. Enrolled user sees role and available commands. |
| /help | Anyone | Show allowed commands and clarify that uploaded media is recorded. No site data for unknown users. |
| /status | Bound viewer or above | Report monitoring state, inference readiness, last fresh capture and queue delay. Redact secrets and private paths. |
| /cameras | Bound viewer or above | Up to ten names, site locations and last-seen states, with dashboard navigation for more. |
| /recent | Bound viewer or above | Five latest encounter summaries with species, source type, time and detection ID. |
| /alerts | Bound viewer or above | Five most recent Critical/High cases with human review status and incident ID. Medium remains in the dashboard review queue. |
| /history [YYYY-MM-DD] | Bound viewer or above | Latest five encounters for the site-local date, default today. Invalid date returns usage. Return dashboard path for older results. |
| /mute [minutes] | Bound operator/admin | Mute own push notifications for 1–1440 minutes, default 30. Return absolute expiry and affected levels, including Critical. |
| /unmute | Bound operator/admin | Clear own mute and confirm. New qualifying incidents can notify immediately. |
| /settings | Bound viewer or above | Show site name, active policy version, enabled levels, own subscription and mute state. Configuration changes occur in the admin panel. |

Commands on an expired account receive generic denial. Rate-limit repeated commands per sender. All read commands handle empty results explicitly. Dashboard links use the configured HTTPS base when reachable; on a local-only demo send the incident ID and instructions to open Alert Center on the host. Token and session credentials never appear in links. A Telegram reply alone cannot close a Critical review.

## Station setup

The Flask laboratory station can send High and Critical photo alerts for confirmed webcam, RTSP and uploaded-video encounters. This uses the station's existing SQLite outbox and the masked JPEG from the incident page. Captions identify the animal, confidence, threat level, source, configured location and incident ID. Live captions show observed time in IST. Upload captions show the clip offset and analysis time in IST. A named administrator may approve an unmasked, privacy-safe camera view for one private test run when starting the camera. Other unmasked live runs use a diagram. All station alerts carry the DEMO label because the current policy is provisional.

1. Obtain a bot token privately. Have the recipient start the bot in a private chat. Verify the positive numeric private chat ID and the matching Telegram sender ID out of band. Use an enabled named operator or admin account for the binding.
2. Set the process environment variables with masked input in PowerShell. Use a private copy of the lab policy with JSON `"external_alerts": true` for the test. Configure and review camera privacy masks before sending live photos. The authenticated dashboard shows the annotated confirmation frame with any configured masks. Telegram sends a diagram for unreviewed footage. An administrator can approve a privacy-safe recording for a private Telegram test using the upload checkbox. Reviewed masked photos can also be shared using the optional rectangle editor. The policy is loaded at startup.

   ~~~powershell
   $env:TELEGRAM_BOT_TOKEN = Read-Host -MaskInput 'Bot token'
   $env:WILDLIFE_TELEGRAM_CHAT_ID = Read-Host -MaskInput 'Verified private chat ID'
   .\.venv\Scripts\python.exe -m src.backend --model outputs/runs/wildlife62-export/model.json --policy 'path/to/private-policy.json' --telegram
   ~~~
3. Complete the first-run administrator and recipient prompts in the terminal. Sign in as an administrator and open **Telegram settings**. Send the setup test and check for the message in the authorized chat. The test is a plain-text commissioning message with no incident data. Telegram API acceptance unlocks new alert intents and is saved for that bot token and recipient. The dashboard shows the message ID and timestamp.
4. Run an authorized positive and negative trial. For a qualifying incident, compare its dashboard incident ID, masked evidence and Telegram message ID with the private-chat photo. The setup message and delivery of an incident photo are separate checks.
5. To pause external delivery, restart without `--telegram`. Existing history stays available. Incidents confirmed while alerts are disabled or commissioning is pending do not backfill. Pending eligible alerts for the configured recipient can resume within their freshness window. A replaced token requires a new test.

The token stays in the host environment. The local SQLite store holds the administrator-verified chat binding and a fingerprint of the commissioned token. Treat the state directory as private. The dashboard shows the account name, test state, delivery outcomes, attempt counts, retry times and accepted message IDs. Telegram API acceptance records the service response. Human receipt and review are separate.

The station allows one configured private destination per launch. HTTP 429 and connection timeouts before transmission use bounded retries, with at most six attempts. HTTP 429 pauses the destination for the supplied interval. An ambiguous timeout, 5xx response or interrupted send is recorded as uncertain and requires manual reconciliation by incident ID. An invalid token invalidates commissioning. A forbidden delivery also disables the recipient. The worker expires live alerts after five minutes and upload alerts after 24 hours. Station delivery records failure when safe evidence is unavailable. The synthetic demo supports a labeled text fallback. The regional extension supplies its own bot menu and private self-registration.

## Regional lab network

The optional regional extension adds private self-registration, consent, My Regions, and equal free access to alerts from regions users select. The administrator can preview messages and inspect regional delivery independently of the existing named-account workflow. See the [regional Telegram and admin setup](regional-alerts.md).

## Queue, retries and operator visibility

| Situation | Worker decision |
|---|---|
| New Medium / Low / excluded observation | Medium stays in the review queue, Low in history, and excluded observations generate no danger push. |
| Confirmed High / Critical | In the incident transaction create one intent per configured destination; record suppressed reasons for disabled level or active mute. Drain Critical first, oldest first within level. Evaluation replay uses a local sink. Normal uploads use Telegram. |
| Worker takes an intent | Atomically lease the row, recheck entitlement and freshness, persist attempt start, then call the API with bounded connect/read timeouts. If permission changed, mark suppressed. |
| Accepted | Store returned message ID, attempt completion and acceptance time. The same incident/recipient pair cannot enqueue a second intent. |
| HTTP 429 | Respect the returned retry_after interval; suspend that destination until the due time. Show retry time. |
| Definite pre-send connection failure or explicit recoverable rejection | Retry with jittered exponential delays starting at 2 s, capped at 5 min, up to six attempts. Store next attempt on disk. Treat failures with ambiguous acceptance as uncertain. |
| Timeout after body transmission, ambiguous upstream 5xx, or crash after possible send | Mark uncertain after lease expiry. Never replay blindly. Admin can inspect and deliberately retry using the same visible event ID. An authorized retry can duplicate a remote message. |
| 400 invalid payload, 401 invalid token or 403 blocked bot | Record permanent failure and sanitized reason. A 401 degrades the bot service; a 403 disables delivery to the affected recipient until re-enrollment. Correct invalid media once with a text fallback only after definite rejection. |
| Prolonged outage | Keep local events. Proposed live freshness window is 5 minutes from confirmation; mark older live intents expired and show them in Alert Center. Upload intents may retry for 24 h from analysis with explicit upload labeling. Expire before any late send, including manual retry. |
| No eligible recipients | Preserve incident, show “No eligible recipients” in the dashboard and expose configuration health. Clearing a mute does not backfill suppressed messages. |

Keep the current attempt log separate from review outcome. Display queued, suppressed, retry scheduled, API accepted, failed, expired or uncertain. Put a copyable incident ID beside delivery details so an operator can reconcile a timeout with their private chat.
