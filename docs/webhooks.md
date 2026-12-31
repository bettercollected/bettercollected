# Webhooks

A form's owners and admins can send the answers of chosen questions to an https address of their own, as soon as a response is submitted. Forms that send
to the same system can share its address and signing secret, as a [destination of the workspace](#destinations-of-the-workspace). Off by default
(`WEBHOOKS_ENABLED`). Webhooks contain no creator code: they run in the backend's jobs worker, on their own queue, never in the actions executor.

## Switch

`WEBHOOKS_ENABLED` (`true` / `false`, default `false`; [settings inventory](settings-inventory.md)). While it is off:

- creating a webhook or a destination, switching a webhook on and sending a test event answer **422** `webhooks_off`;
- no submission queues a delivery, the jobs send nothing (a delivery waiting for a retry is parked and queued again when the switch is turned on), and the
  respondent's privacy panel names no destination;
- everything else still answers: the list and detail reads, edits that do not switch one on, switching one off, deleting, rotating a secret, the delivery log and the change history. Saved webhooks, destinations and the log stay as they are. The workspace menu does not show the page of the destinations.

## What a webhook is

One webhook belongs to one form (at most 5 per form). It has:

| Part | Rule |
|---|---|
| Address | Its own, or that of a [destination](#destinations-of-the-workspace) of the workspace, never both. https only, port 443 only, no user name or password; a fragment (`#...`) is dropped. Stored and used in its ASCII (IDNA) form. See the SSRF rules below. May carry a query (some receivers put a token there), so the address is **sealed** at rest like the secret (bound to the workspace, the webhook or destination it belongs to, and its purpose). Only the host is kept in clear. The lists show the host only; only the owner-facing detail read (`workspace.manage`) returns the address. The server also opens it to send, to check it again when a webhook is switched on or starts to use a destination, to compare it with one that is entered, to verify moved built-in actions and to encrypt it again when the key is rotated. Never logged or queued. |
| Questions | Which questions are sent and the name each gets in the body (`^[A-Za-z_][A-Za-z0-9_]{0,63}$`, unique). Hidden fields can be sent too. File questions cannot (webhooks never carry files); calculated values can; a repeating group is one list. A multiple choice answer is a list of the chosen options' texts. The newer question types are sent too, in the shape the public API answers them in (see [Values](#values)). |
| Secret | Signs every delivery. Generated (`whsec_` + 256 random bits) and shown **once**, by the answer that generated it; or entered by a person (24 to 256 letters, digits and symbols, no spaces or accents, at least 8 different characters and no short part repeated, so it cannot be guessed from one signed delivery) and never shown. Stored encrypted (the same credential encryption as other secrets, bound to the workspace and the webhook or destination). No other response returns it. A webhook that uses a destination has no secret of its own: the destination's signs. See [Replacing a secret](#replacing-a-secret). |
| Condition | Optional: it runs only when a condition on the answers holds, built in the form's logic conditions and evaluated by the server when the submission is queued (see [email actions](email-actions.md#conditions)). One that does not hold writes a `cancelled` log row (`condition_not_met`) and queues nothing. |
| On or off | A switched-off webhook sends nothing; a test event may still be sent to it. |

Permissions: configuring, reading the list, rotating the secret, sending a test and everything about destinations need `workspace.manage` (owners and
admins), because the answers leave the system. Reading the delivery log and the change history needs `form.edit` or `audit.read` (editors, admins, owners and the privacy officer, who never reads
answers).

## Destinations of the workspace

A workspace whose forms send to one system keeps that system's address and signing secret once, as a **destination**: a name (1 to 100 characters, unique in
the workspace), an https address and one signing secret, at most 50 per workspace. Owners and admins manage them on the page **Webhooks** in the workspace
menu. A form's webhook then names the destination instead of an address of its own. The questions, their names, the condition and the on/off switch stay with
the form.

- **One change holds for every form.** The webhook stores the destination's id and nothing else of it; the address, the host and the secret are looked up each
  time they are needed (`services/webhooks/targets.py`). So a new address or secret counts at once for the deliveries, the lists and the respondents' privacy
  panels of all its forms. (Only a webhook that leaves a destination takes something along: the destination's secrets, for [24 hours](#replacing-a-secret).)
- **Another host** cancels the deliveries still waiting for the old one (`destination_changed`), as it does for a webhook's own address. A new path on the same
  host does not: they go to the new path.
- **One in use cannot be deleted:** 409 `destination_in_use`, with the forms (`forms: [{formId, title}]`). A webhook that is switched off counts too.
- **A webhook can move** to a destination and back to an address of its own. Back there it gets a new secret of its own, in that answer once, unless one was
  entered with the address.
- Only a webhook in the `envelope` [format](#formats) can use one (422 `format_has_no_destination`). What a built-in action became keeps its own address until it
  is switched to the signed format, which a Slack or Discord webhook cannot be.
- A destination of another workspace does not exist for a form: 404 `destination_not_found`, the same as for one that was deleted.
- Webhooks from before destinations existed keep their own address and secret. Nothing moves by itself.
- **Going back to an older release:** one from before destinations sends nothing for a webhook that uses one (`secret_unreadable`, `destination_changed`), also
  not later. Do not change such a webhook there: saving it drops the destination and the [replaced secrets](#replacing-a-secret). Choose the destination again
  afterwards, or enter an address: a webhook that has no secret then gets one, in that answer once.

Creating, changing and deleting a destination is recorded in the workspace's [audit log](audit-log.md): its id and the names of what changed (`name`, `url`,
`secret`, `previous_secrets`), never a value. The two webhooks of two forms on one destination are signed with the same secret; the body says
[which form a delivery comes from](#where-a-delivery-comes-from).

## Replacing a secret

A receiver that still has the old secret is not cut off. After a secret is rotated, another one is entered or a webhook starts to use a destination or leaves
one, the secret that was used until then keeps working for **24 hours**:

- Every delivery is signed with the **new** secret. When the receiver refuses the signature (**401** or **403**), the same delivery (same id, same body) is
  sent again at once, signed with the old one. Another 4xx (400, 404, 413, 422 ...) is about the request itself and is not sent again with an old secret;
  only an address saved meanwhile still gets the delivery.
- When that is accepted the delivery is `delivered` and the log says so (`previousSecretUsed`): the receiver still has to be given the new secret. When it is
  refused too, the delivery `failed` with the first answer.
- What the receiver has to do for this: answer a signature it does not accept with **401** or **403**. One that answers 2xx and drops the delivery is taken
  at its word, and after a 5xx or no answer the delivery is tried again later as always, first with the new secret.
- The last three replaced secrets are kept while their 24 hours run, so a new secret that got lost can simply be replaced again. A replaced secret is only used
  for the host it was used with: at another host it does not count.

**A secret that leaked:** rotate it, give the receiver the new one, then choose "Stop the old secret" (`POST .../stop-old-secrets`). From then on only the
secret in use counts. Without that the old one stops by itself after the 24 hours; the daily purge then removes it. A webhook that left a destination less than
24 hours ago keeps its own copy of the destination's secrets: stop the old secret there too.

## What is sent

`POST <address>` with `Content-Type: application/json` and this body (field order as shown, no spaces):

```json
{"event":"submission","delivery_id":"<24 hex>","form_id":"<id>","response_id":"<id>","submitted_at":"2026-10-31T09:00:00Z","data":{"full_name":"…","age":36},"workspace":{"id":"<id>","slug":"acme"},"form":{"slug":"intake","title":"Intake","url":"https://forms.example.com/acme/forms/intake","language":"nl","version":7},"questions":{"full_name":{"title":"Your full name","type":"short_text","hidden":false},"age":{"title":"Your age","type":"number","hidden":false}}}
```

Only the mapped questions are in `data`; nothing else about the response is. The answers are decrypted inside the delivery job, reduced to those
questions and sent: they are never stored, queued or logged. A **test event** has `"event":"test"`, `response_id` and `submitted_at` null and made-up values;
its other fields are those of a real delivery. A response that an API key made also has `"source":"api"`, right after `data`
([submissions API](submissions-api.md)).

### Where a delivery comes from

`workspace`, `form` and `questions` say it in terms a receiver knows (in the `envelope` [format](#formats) only). None of them holds an answer.

They are sent only by a webhook that has **Say where each submission comes from** on (`sendContext` in the [API](#api-workspace-staff-camelcase)), test
events included. A new webhook has it on unless its creator turns it off. A webhook saved before the switch existed, and a moved built-in action, has it
off: its receiver keeps getting the body it was built for until someone turns it on. A Slack, Discord or legacy format webhook cannot have it (422
`format_has_no_context`); one switched to the signed format starts with it off. Turning it on or off is recorded in the webhook's change history
(`send_context`).

Going back to a release from before the switch: that release does not know it. It sends no context for any webhook and leaves the switch out of a webhook it
saves, which turns it off once the newer release runs again.

| Field | What it is |
|---|---|
| `workspace.id`, `workspace.slug` | The workspace. A form's slug is unique only within one workspace, so a receiver that goes by slugs needs both. This slug can change too, the id cannot. |
| `form.slug`, `form.url` | The form's public address at the moment of sending: on the workspace's [own domain](custom-domain.md) once that is in use, else on `API_CLIENT_URL`, as in the mails the server sends. Set that to the address your forms are on. Both can change, `form_id` is the fixed reference. |
| `form.title`, `form.language`, `form.version` | Those of the published version that was filled in (the latest one when that version can no longer be read: `version` is always that of the form whose questions are named). The language is a tag such as `nl`, `null` when the form has none set. A test event has the latest published version, and `version` is `null` while the form was never published. |
| `questions` | The questions of `data`, under the same names and in the form's order, hidden fields last. Each has a `title` (plain text, at most 200 characters), a `type` and `hidden`. |

- **`type`** is `short_text`, `long_text`, `email`, `url`, `phone_number`, `number`, `rating`, `linear_rating`, `opinion_scale`, `yes_no`, `date`, `day`, `time`,
  `date_range`, `currency`, `tags`, `address`, `multiple_choice`, `dropdown`, `calculated` or `group`. See [Values](#values) for what each sends.
- **`hidden`** is `true` for a hidden field: the respondent did not fill it in, its value came with the link, and whoever opens the link can change it there. Its
  `type` is always `short_text` and its `title` is its name.
- **A repeating group** has `questions` of its own, under the ids its items use in `data`.
- **A title that quotes an earlier answer** names the question it quotes, never the answer. In a title of plain text, a `{{field:…}}` stays as it was written.
- **`null`** stands for what could not be read. It never stops a delivery.
- **The size [limit](#limits-and-abuse)** counts for the answers first. A body that would be over it has `null` for `questions`, and goes without all three fields when that
  is not enough.

A field that is added comes after the ones that were there, which stay as they are. So ignore a field you do not know instead of refusing the delivery.

### Formats

A webhook has a `format`. Every webhook a person makes is `envelope` (the body above). The other three exist for the built-in actions that moved into webhooks
in 4.4 ([Moving built-in actions](moving-builtin-actions.md)): they send **every question** the form has (the list of questions is not used) and a person cannot
choose them. The list shows the format and `allQuestions`.

| Format | Body | Signed |
|---|---|---|
| `envelope` | the signed object above, with the mapped questions under their names | yes |
| `legacy_list` | what the built-in "send a webhook" action posted: a bare JSON list `[{"field_id","title","answer"}, ...]`, one entry per question (repeating groups expanded, "Applicant 2 – Name"; calculated values formatted; internal fields left out), written as Python's `json.dumps` writes it (`", "` and `": "` separators, non-ASCII escaped) | yes: the headers below, with a secret made when the action moved |
| `slack` | the Slack message the built-in action posted: one `attachments` entry with a link to the responses and a field per question (a falsy answer is a dash). `&`, `<` and `>` in titles and answers are escaped, so an answer cannot make a link or a mention | no (the address is the secret) |
| `discord` | the Discord message the built-in action posted: one embed with up to 25 fields (names cut to 256 characters, values to 1,024, an empty answer is a dash), `allowed_mentions` set to nothing | no |

- `slack` and `discord` webhooks go only to their own addresses (`hooks.slack.com/services/...`; `discord.com` or `discordapp.com` under `/api/webhooks/`), checked when saved and
  again at every send (`host_not_allowed`, permanent). Everything else, the SSRF guard included, is the same as for any webhook. They have no signature headers and no secret to rotate.
- **Legacy format to signed format:** a person can move a `legacy_list` webhook to `envelope` (`PATCH` with `{"format": "envelope"}`, or "Switch to signed format" in the form's settings). The secret stays;
  it keeps sending every question (`allQuestions`, named by the questions' own ids) until questions are picked, which ends it. **The receiver must be ready for the new body and verify the signature first.** It cannot be moved back.
- `all_questions` (an `envelope` webhook that sends every question the form has now) cannot be turned on by a person: only the move of a built-in action sets it.

### Values

Each mapped question is one value under its key. Every question that was not answered is `null`, except text-like questions (`""`) and tags (`[]`). The
registration (Objects API / Generic JSON) body and the text of an email action read the same values; `values_schema` of a registration body describes them.

| Question | Value | Example | Not answered |
|---|---|---|---|
| Short text, long text, email, link, phone number | text | `"Ada"` | `""` |
| Number, rating, scales | number | `36` | `null` |
| Yes / no | boolean | `true` | `null` |
| Date | `"YYYY-MM-DD"` | `"2026-01-31"` | `null` |
| Day (a date typed as day, month and year) | `"YYYY-MM-DD"`, the same as a date (an empty string reads as not answered) | `"1990-01-02"` | `null` |
| Time | `"HH:MM"`, 24-hour | `"09:30"` | `null` |
| Currency | `{"code": "<ISO 4217>", "amount": "<decimal>"}`; the amount is the decimal string as it was entered (a dot, at most the currency's decimals), never a float, so no digit is lost | `{"code":"EUR","amount":"12.50"}` | `null` |
| Date range | `{"start": "YYYY-MM-DD", "end": "YYYY-MM-DD"}` | `{"start":"2026-01-31","end":"2026-02-03"}` | `null` |
| Tags | list of strings, in the order entered | `["alpha","beta"]` | `[]` |
| Address | `{"street", "house_number", "house_number_addition", "postcode", "city", "country"}`, each text or `null`; the country an ISO 3166-1 alpha-2 code (the question's one allowed country when the answer has none). Street and city may have been filled in by the lookup and are not verified | `{"street":"Keizersgracht","house_number":"12","house_number_addition":null,"postcode":"1015 CS","city":"Amsterdam","country":"NL"}` | `null` |
| Single choice, dropdown | the option's text | `"Red"` | `""` |
| Multiple choice (several allowed) | list of the options' texts | `["Red","Blue"]` | `[]` |
| Repeating group | list with one object per item, keyed by the question's id | `[{"pname":"Bo"}]` | `[]` |

These are the keys and values of the public API's answers (`code`, `amount`, `start`, `end`), flattened to one value per question. A currency or a
date range answered in part keeps both keys, the missing one `null`. Every part must be in the format named here, or it is sent as `null`: a date or day that is not a calendar
date (an empty string included), a time that is not `HH:MM`, a currency code that is not three capital letters, an amount that is not a plain decimal or is longer
than 17 characters (a sign, 12 digits, the point, 3 decimals), and a range whose end is before its start (`null` as a whole, not half a range). The form checks these when a question is shown; an answer that logic hid or a jump skipped is stored
with its type checked only, and this keeps it from reaching a receiver in a shape the published schema refuses. What is stored is not changed, and such answers are
still sent. Tags are cut to what the question allows: at most 30, each 1 to 40 characters (a tag outside that is left out, since a list holds no `null`). The
**test event** carries made-up values of the same shapes (a currency question's sample uses its first offered currency, EUR when it offers none). A
question that is no longer one of these types when a delivery runs is left out of `data`, as before. In an email action's text a currency reads `EUR 12.50`
and a date range `2026-01-31/2026-02-03`, as in the response export; an address reads `Keizersgracht 12, 1015 CS Amsterdam` (the
country code added when it is not `NL`).

Headers:

| Header | Value |
|---|---|
| `X-Bettercollected-Signature` | `sha256=` + hex HMAC-SHA256 of `<timestamp>.<body>` with the secret of the webhook or its destination |
| `X-Bettercollected-Timestamp` | Unix seconds when this attempt was sent |
| `X-Bettercollected-Delivery` | The delivery id, the same on every attempt: a receiver that stores it can drop a repeat |
| `X-Bettercollected-Event` | `submission` or `test` |
| `User-Agent` | `bettercollected-webhooks/1` |

### Verifying a delivery

Compute the HMAC over the timestamp, a dot and the **exact bytes** received, compare in constant time, and refuse timestamps more than a few minutes old
(that is what stops a captured request from being replayed). Answer one that does not verify with 401 (or 403): while a secret is being
[replaced](#replacing-a-secret), that is what makes the old one count.

```python
import hashlib, hmac, time

def verify(secret: str, headers, body: bytes, tolerance: int = 300) -> bool:
    stamp = headers["X-Bettercollected-Timestamp"]
    if abs(time.time() - int(stamp)) > tolerance:
        return False
    expected = "sha256=" + hmac.new(secret.encode(), f"{stamp}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, headers["X-Bettercollected-Signature"])
```

```js
import { createHmac, timingSafeEqual } from 'node:crypto';

export function verify(secret, headers, body /* Buffer */, tolerance = 300) {
    const stamp = headers['x-bettercollected-timestamp'];
    if (Math.abs(Date.now() / 1000 - Number(stamp)) > tolerance) return false;
    const expected = 'sha256=' + createHmac('sha256', secret).update(`${stamp}.`).update(body).digest('hex');
    const given = Buffer.from(headers['x-bettercollected-signature'] ?? '');
    return given.length === expected.length && timingSafeEqual(given, Buffer.from(expected));
}
```

Answer with any **2xx** status: the delivery is done. The reply body is read up to 4 KB and dropped; only the status code and the time taken are kept.

## Retries

6 attempts in all, with exponential backoff and jitter: waits of about 30 s, 2 min, 8 min, 32 min and 2 h (each x4, +-25%, capped at 6 h), or the
destination's `Retry-After` when that is longer (capped at one hour).

| Answer | Outcome |
|---|---|
| 2xx | delivered |
| 408, 429, 5xx, timeout, connection or TLS failure | retried, then `failed` after the last attempt |
| other 4xx | `failed` at once; while a [replaced secret](#replacing-a-secret) still counts, only after that was tried too |
| 3xx | `failed` at once: redirects are never followed |
| the address no longer passes the guard | `failed` at once (`not_allowed`) |

Timeouts of a request: 5 s to connect, 10 s per read or write, 20 s in all. Every attempt of one delivery uses the same delivery id and the same body, as long as
nothing it says is changed in between (the slugs and the link are those of the moment). When the questions or the format of the webhook are changed during an attempt, nothing
more is sent in it (`webhook_changed`) and the next one builds the new body, so a new address never gets what was chosen for the one before. A delivery is
bound to the host it was queued for (the one the respondent was shown): if the address of the webhook or its destination points to another host by the time an attempt runs, the delivery is cancelled (`destination_changed`) and nothing is sent, also for a retry. It is idempotent on its (webhook, response) pair: a repeated hand-off from the submit path never queues it twice, and a queued job is claimed atomically, so two
workers never send one delivery at the same time. A submission that was erased before the send is never sent (erasure wins over a late delivery). A pending
delivery whose job was never queued, or whose worker died, is queued again by a sweep every 5 minutes.

## SSRF guard

Applied when the address is saved, again when a webhook is switched on or starts to use a destination, and **at every connection**:

- https only; port 443 only (anything else would reach services that were never meant to be called from here); no user name or password; a fragment is dropped (it is never sent to a server); no dot
  segments or encoded slashes in the path; no whitespace, control characters or backslashes;
- an internationalised host is converted to its ASCII (IDNA) form first, so what is checked, stored and connected to is one name; a host that does not
  convert is refused;
- no IP address as the host in any spelling (dotted, decimal, hex, octal, IPv6), no single-label host, no local-only suffix (`.local`, `.internal`,
  `.localhost`, `.home.arpa`, ...);
- the name is resolved by us and **every** answer must be a public address. Refused: private (RFC 1918), loopback, link-local (the cloud metadata addresses
  169.254.169.254 and fd00:ec2::254 included), carrier-grade NAT (100.64.0.0/10), unique-local and site-local IPv6, multicast, reserved, documentation,
  benchmarking and unspecified ranges, and every one of those inside an IPv4-mapped, 6to4, NAT64 or Teredo IPv6 address;
- the connection goes to the address that was checked (so a second DNS answer cannot send it elsewhere: DNS rebinding), while TLS still verifies the
  certificate against the host name (SNI and `Host` unchanged);
- no redirects, no cookies, no proxy settings, no compression; the reply is read up to 4 KB and dropped.

The rules live in `backend/backend/app/services/safe_http.py` (shared with the other outgoing calls of the backend) and
`backend/backend/app/services/webhooks/guard.py`. There is no setting that relaxes them, and no plain-http mode.

## The delivery log (action log)

One row per delivery (one per enabled webhook and submission, plus one per test event): ids (workspace, form, webhook, response, delivery), the action type
(`webhook`), a status (`pending`, `in_progress`, `retrying`, `delivered`, `failed`, `cancelled`), the HTTP status, the number of attempts and timings
(first and last attempt, the next one, when it finished, how long the request took whose answer the row shows), and whether it was accepted only with a [replaced secret](#replacing-a-secret). **No answer content, no request or response body, no address, no
secret**; an error is one of our codes (`http_4xx`, `http_5xx`, `timeout`, `unreachable`, `tls_error`, `redirect_refused`, `not_allowed`, `invalid_url`,
`too_large`, `secret_unreadable`, `url_unreadable`, `answers_unreadable`, `disabled`, `destination_changed`, `webhook_changed`, `condition_not_met`, `condition_invalid`,
`internal_error`).

Rows are kept **30 days**; a job on the `webhooks` queue deletes older ones daily at 03:41 (and the replaced secrets whose 24 hours are over). The rows of a form or workspace that is deleted go with it. The
form's settings tab has a "Deliveries" view of the log (English and Dutch) for people who may read it.

Changes to a form's webhooks (created, updated with the **names** of what changed, switched on or off, secret rotated, deleted) are recorded with who and when,
never with values, addresses or secrets, and shown as "Changes" next to the deliveries. Changes to a destination are in the workspace's
[audit log](audit-log.md).

## Privacy panel

While the switch is on and a form has an enabled webhook, the respondent's privacy panel (English and Dutch) says that the answers are also sent to that
address, by **host name** only, and that deleting a response here does not delete the copy there. The published form carries `webhookDestination:
{"hosts": [...]}`, derived from the stored webhooks and the destinations they use, never from a request. The name of a destination is not shown to respondents.

## Where it runs, and what it cannot reach

- Job `deliver_webhook`, plus the sweep `webhooks_redefer` and the purge `purge_action_logs`, on the queue **`webhooks`** of the Postgres job queue, in the
  backend's jobs worker (`python -m backend.jobs.worker`, which now consumes `default,webhooks,emails,exports,imports,integrations`; override with `JOBS_QUEUES`: if you set it, include `webhooks` (and `emails`, `exports`, `imports`, `integrations`, the queues of email actions, large response exports, CSV imports and the Google Sheets action), or deliveries stay queued; the worker logs a warning at start when webhooks are on and it does not serve the queue). The job's only argument is the
  delivery id.
- The actions executor, which runs creator code, connects as `bc_jobs_exec`. Its row-level security policy limits it to `run_action` rows of the `actions`
  queue, so it cannot see, change, cancel or queue a webhook job, nor take a lock name that blocks one. `tests/app/jobs/test_executor_role.py` proves it
  against a real database.

## Limits and abuse

- 5 webhooks per form; 50 destinations per workspace; 100 questions per webhook; bodies up to 1 MB.
- Test events: 5 per webhook and 20 per workspace per minute, so one webhook cannot use up the workspace's budget; address checks (create, address edits, choosing a destination, switching on, each of which resolves the name; webhooks and destinations together): 30 per workspace per minute, so the
  answers "not public" / "does not resolve" cannot be used to probe names in bulk (429 `rate_limited` with `Retry-After`).
- Deliveries are signed when they are sent, so one that was queued before a secret was replaced is signed with the new one. The extra requests of the 24 hours
  after that ([Replacing a secret](#replacing-a-secret)) follow a refusal only, never a timeout or a 5xx: one per old secret that still counts, and one with the
  secret in use when that was replaced while the delivery was under way.
- The delivery's attempt count is the log row's own, so a job queued afresh (after the switch was off, or by the sweep) never gives a delivery more than 6 attempts.
- The destination can learn that a submission happened, the mapped answers with their questions, and the workspace and form they are from, nothing else. The creator learns only a status code, a time and one of our
  codes, never a reply: a webhook is not a way to read an internal service.
- Deliveries are sent by at most `JOBS_CONCURRENCY` (default 4) at a time per worker. Each request is bounded to 20 s. An attempt is one request; while
  [replaced secrets](#replacing-a-secret) still count and the receiver refuses, it is one more for each, at most 7 in all (the secret in use, three of the
  destination, three the webhook had of its own) and none that starts more than 40 s after the first.

## API (workspace staff, camelCase)

| | |
|---|---|
| `GET /workspaces/{ws}/webhooks/status` | `{"enabled": bool}` (any member) |
| `GET /workspaces/{ws}/forms/{form}/webhooks` | the form's webhooks: host, `destination` (`{id, name}`, or null for an address of its own), questions, `format`, `allQuestions`, `sendContext`, state, `secretSetAt`, `previousSecretUntil` (no secrets, no addresses) |
| `GET .../webhooks/{id}/detail` | one webhook with its address opened (to edit it; null when it uses a destination); `workspace.manage` |
| `GET .../webhooks/variables` | the form's questions that can be mapped |
| `POST .../webhooks` | `{url, secret?, fields:[{source,key}], condition, enabled, sendContext?}` (`sendContext` defaults to `true`) -> 201, with `secret` (once) when none was given; or `destinationId` in place of `url` and `secret` (422 `url_or_destination` for both or neither) |
| `PATCH .../webhooks/{id}` | `{url?, secret?, destinationId?, fields?, condition?, enabled?, format?, sendContext?}` (a null in any field but `condition` counts as not given; `url` on a webhook that uses a destination gives it an address of its own, `destinationId` moves it to a destination; `secret` on one that uses a destination: 422 `uses_destination`; `condition: null` removes it; `format` can only be `"envelope"`, on a `legacy_list` webhook: 422 `format_locked` otherwise; `fields` on a webhook that sends every question because of its format: 422 `format_has_no_fields`; `sendContext: true` on a webhook that is not in the signed format: 422 `format_has_no_context`; 409 `changed_meanwhile` when someone else moves it to or from a destination at the same moment) |
| `DELETE .../webhooks/{id}` | 204 |
| `POST .../webhooks/{id}/rotate-secret` | a new `secret`, once; the old one works for 24 more hours; 422 `uses_destination` when a destination signs |
| `POST .../webhooks/{id}/stop-old-secrets` | ends that at once |
| `POST .../webhooks/{id}/test` | queues a real, signed delivery of sample data; returns its log row |
| `GET .../webhooks/deliveries?status=&limit=&offset=` | the delivery log |
| `GET .../webhooks/audit` | the change history |
| `GET /workspaces/{ws}/webhooks/destinations` | the destinations: name, host, the `forms` that use each, `secretSetAt`, `previousSecretUntil` (no secrets, no addresses); `workspace.manage`, like every route below |
| `POST .../webhooks/destinations` | `{name, url, secret?}` -> 201, with `secret` (once) when none was given; 409 `name_taken` |
| `GET .../webhooks/destinations/{id}` | one with its address opened (to edit it) |
| `PATCH .../webhooks/destinations/{id}` | `{name?, url?, secret?}` |
| `POST .../webhooks/destinations/{id}/rotate-secret` | a new `secret`, once; the old one works for 24 more hours |
| `POST .../webhooks/destinations/{id}/stop-old-secrets` | ends that at once |
| `DELETE .../webhooks/destinations/{id}` | 204, or 409 `destination_in_use` with the `forms` |

Not (yet) on the public API or the MCP server.
