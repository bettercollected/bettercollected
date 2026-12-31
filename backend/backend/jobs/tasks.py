"""Job bodies. They call the same service methods the Temporal workers reach
today over HTTP (``/auth/user``, ``/temporal/delete/submissions/…``) — in
process, no HTTP hop, no API key. ``run_action`` is deliberately *not* defined
here: the backend only defers it by name; the actions-executor process owns
the body (temporal/actions-executor/procrastinate_worker.py) and is the only
consumer of the ``actions`` queue.
"""

from __future__ import annotations

from dataclasses import asdict

from procrastinate import BaseRetryStrategy, RetryStrategy
from procrastinate.retry import RetryDecision

from backend.app.services.credential_purge import PURGE_ATTEMPTS, PURGE_RETRY_SECONDS
from backend.app.services.sheets_grant_revocation import (
    REVOKE_ATTEMPTS,
    REVOKE_RETRY_SECONDS,
)
from backend.app.services.registration.retry import (
    MAX_ATTEMPTS as REGISTRATION_MAX_ATTEMPTS,
    RETRY_WAITS as REGISTRATION_RETRY_WAITS,
    RegistrationRetry,
)
from backend.app.services.user_service import user_for_deletion
from backend.config import settings
from backend.app.services.webhooks.retry import WebhookRetry, WebhookRetryStrategy
from backend.app.services.email_actions.retry import EmailRetry, EmailRetryStrategy
from backend.app.services.builtin_actions.sheets import SheetsRetry, SheetsRetryStrategy
from backend.jobs.app import (
    ACTIONS_QUEUE,
    DEFAULT_QUEUE,
    EMAILS_QUEUE,
    EXPORTS_QUEUE,
    IMPORTS_QUEUE,
    INTEGRATIONS_QUEUE,
    WEBHOOKS_QUEUE,
    app,
)

RUN_ACTION = "run_action"


def _container():
    from backend.app.container import container  # at call time: importing app boots it

    return container


@app.task(
    name="delete_user",
    queue=DEFAULT_QUEUE,
    retry=RetryStrategy(max_attempts=4, exponential_wait=2),
)
async def delete_user(encrypted_tokens: str, user_id: str) -> str:
    """The user's workspaces, forms, integrations, auth record and
    sessions — what the Temporal `delete_user` activity does via
    DELETE /auth/user. ``encrypted_tokens`` (historical name) is the
    encrypted ``UserDeletion`` naming the account; no token is involved, so the
    job works however long ago the user signed out."""
    container = _container()
    user = user_for_deletion(encrypted_tokens)
    if user.id != user_id:
        raise ValueError("deletion request does not match the job's user")
    await container.auth_service().delete_user(user=user)
    return "User Deleted Successfully"


@app.task(
    name="purge_provider_credentials",
    queue=DEFAULT_QUEUE,
    retry=RetryStrategy(max_attempts=PURGE_ATTEMPTS, wait=PURGE_RETRY_SECONDS),
)
async def purge_provider_credentials(sealed: str, user_id: str) -> str:
    """Erase a deleted account's stored provider credentials (one attempt;
    retried hourly for two days, then failed and reported by the admin
    portal's integrity monitor). ``sealed`` is the encrypted CredentialPurge."""
    from backend.app.services.credential_purge import unseal

    container = _container()
    purge = unseal(container.crypto(), sealed)
    if purge.user_id != user_id:
        raise ValueError("purge request does not match the job's user")
    return await container.credential_purge_service().purge(purge)


@app.task(
    name="revoke_google_grant",
    queue=DEFAULT_QUEUE,
    retry=RetryStrategy(max_attempts=REVOKE_ATTEMPTS, wait=REVOKE_RETRY_SECONDS),
)
async def revoke_google_grant(sealed: str, form_id: str, action_id: str) -> str:
    """Revoke at Google the broad grant a Google Sheets action held before it
    was reconnected with ``drive.file`` (one attempt; retried hourly for two
    days, then failed and reported by the admin portal's integrity monitor).
    The local copy is already gone; ``sealed`` is the encrypted
    GrantRevocation."""
    from backend.app.services.sheets_grant_revocation import unseal

    container = _container()
    revocation = unseal(container.crypto(), sealed)
    if (revocation.form_id, revocation.action_id) != (form_id, action_id):
        raise ValueError("revocation request does not match the job's action")
    return await container.sheets_grant_service().revoke(revocation)


@app.task(
    name="delete_response",
    queue=DEFAULT_QUEUE,
    retry=RetryStrategy(max_attempts=4, exponential_wait=2),
)
async def delete_response(response_id: str) -> str:
    """Scheduled at the response's expiration (`schedule_at`); one-shot, so
    unlike the Temporal path there is no schedule left to delete afterwards."""
    await _container().form_response_service().delete_response(response_id=response_id)
    return response_id


IMPORT_FORM_ATTEMPTS = 3


@app.task(
    name="import_form",
    queue=DEFAULT_QUEUE,
    retry=RetryStrategy(max_attempts=IMPORT_FORM_ATTEMPTS, exponential_wait=5),
    pass_context=True,
)
async def import_form(context, import_id: str) -> str:
    """Run (or resume) a PDF form import; finished stages are checkpointed on
    the import record, so a retry only redoes the stage that failed. On the
    last attempt an unreachable sandbox fails the import instead of leaving
    it queued."""
    from common.ids import RecordId

    from backend.app.services.pdf_import.sandbox import SandboxUnavailable

    pipeline = _container().pdf_import_pipeline()
    import_id = RecordId(import_id)
    try:
        # the heartbeat keeps a long stage from looking interrupted
        record = await pipeline.keep_alive(import_id, pipeline.run(import_id))
    except SandboxUnavailable:
        if context.job.attempts + 1 < IMPORT_FORM_ATTEMPTS:
            raise
        record = await pipeline.give_up(import_id)
    return record.status if record else "missing"


@app.periodic(
    cron=settings.pdf_import.STALE_SWEEP_CRON, periodic_id="expire_stale_imports"
)
@app.task(
    name="expire_stale_imports",
    queue=DEFAULT_QUEUE,
    queueing_lock="expire_stale_imports",
)
async def expire_stale_imports(timestamp: int) -> str:
    """Fail form imports whose job died mid-run (no heartbeat for
    ``PDF_IMPORT_STALE_AFTER_S``) so they free their workspace's import slot
    (#703). Starting an import and looking at one expire them too; this sweep
    only makes sure nothing stays "running" in between."""
    expired = await _container().pdf_import_service().expire_stale_everywhere()
    return f"{expired} expired"


@app.periodic(cron="17 * * * *", periodic_id="expire_open_formulieren_attempts")
@app.task(
    name="expire_open_formulieren_attempts",
    queue=DEFAULT_QUEUE,
    queueing_lock="expire_open_formulieren_attempts",
)
async def expire_open_formulieren_attempts(timestamp: int) -> str:
    """Delete the notes of refused Open Formulieren import attempts after two
    days: they only exist for the per-workspace daily attempts count and hold
    no content (docs/open-formulieren.md)."""
    deleted = await _container().open_formulieren_import_service().expire_attempts()
    return f"{deleted} deleted"


@app.periodic(cron=settings.scim.RECONCILE_CRON, periodic_id="scim_reconcile")
@app.task(
    name="scim_reconcile",
    queue=DEFAULT_QUEUE,
    queueing_lock="scim_reconcile",
    retry=RetryStrategy(max_attempts=2, exponential_wait=60),
)
async def scim_reconcile(timestamp: int) -> str:
    """Nightly SCIM resync of every workspace directory (docs/sso.md): pulls
    users and groups from Polis and applies them, catching webhook events
    that never arrived. Runs wherever the procrastinate worker runs; without
    it, use the admin button or ``python -m backend.scim resync --all``."""
    result = await _container().scim_directory_service().resync_all("schedule")
    return f"{result['directories']} resynced, {result['failed']} failed"


@app.periodic(cron="47 3 * * *", periodic_id="sso_release_retry")
@app.task(
    name="sso_release_retry",
    queue=DEFAULT_QUEUE,
    queueing_lock="sso_release_retry",
)
async def sso_release_retry(timestamp: int) -> str:
    """Daily: delete in Polis the SSO connections of deleted workspaces that
    a failed Polis call left behind, so they never keep holding an identity
    provider's entity ID (docs/sso.md). ``python -m backend.sso
    release-pending`` does the same by hand."""
    result = await _container().sso_connection_service().retry_pending_releases()
    return f"{result['released']} released, {result['failed']} failed"


@app.periodic(cron="53 3 * * *", periodic_id="audit_log_purge")
@app.task(
    name="audit_log_purge",
    # the former name (it deleted every kind of entry, not only single sign-on
    # ones): a job queued under it before an upgrade is still found and run
    aliases=["sso_audit_purge"],
    queue=DEFAULT_QUEUE,
    queueing_lock="audit_log_purge",
)
async def audit_log_purge(timestamp: int) -> str:
    """Daily: delete the workspaces' audit entries that are older than the
    workspace's own retention (6, 12, 24 or 60 months, default 12; never newer
    than six months), in batches. A workspace whose delete fails is logged
    (ids only) and the others still run; the job then fails so that it shows.
    Counts only."""
    result = await _container().audit_retention().purge()
    if result.failed:
        raise RuntimeError(f"{result.deleted} deleted, {result.failed} failed")
    return f"{result.deleted} deleted"


@app.periodic(cron="29 3 * * *", periodic_id="totp_pending_purge")
@app.task(
    name="totp_pending_purge",
    queue=DEFAULT_QUEUE,
    queueing_lock="totp_pending_purge",
)
async def totp_pending_purge(timestamp: int) -> str:
    """Daily: delete the authenticator-app factors that were started and never
    confirmed (docs/totp.md). Counts only."""
    deleted = await _container().mfa_service().purge_pending()
    return f"{deleted} deleted"


@app.periodic(cron="41 3 * * *", periodic_id="mcp_oauth_purge")
@app.task(
    name="mcp_oauth_purge",
    queue=DEFAULT_QUEUE,
    queueing_lock="mcp_oauth_purge",
)
async def mcp_oauth_purge(timestamp: int) -> str:
    """Daily: delete the MCP server's expired OAuth tokens, codes and requests,
    connections that ended 90 days ago, registered clients unused for 90 days
    and stale client metadata (services/mcp_oauth). Counts only. Runs whatever
    MCP_OAUTH_ENABLED says: switching it off leaves nothing behind."""
    deleted = await _container().mcp_oauth_service().purge()
    deleted += await _container().mcp_oauth_clients().purge()
    return f"{deleted} deleted"


DOMAIN_RECHECK_BATCH = 100
DOMAIN_RECHECK_MAX_BATCHES = 20


@app.periodic(cron="23 * * * *", periodic_id="recheck_verified_domains")
@app.task(
    name="recheck_verified_domains",
    queue=DEFAULT_QUEUE,
    queueing_lock="recheck_verified_domains",
)
async def recheck_verified_domains(timestamp: int) -> str:
    """Re-check the TXT record of every verified email domain once its
    ``VERIFIED_DOMAINS_RECHECK_INTERVAL_HOURS`` (24) have passed
    (docs/verified-domains.md). Runs hourly so each domain is checked about
    a day after the last check, not up to two; at most
    ``DOMAIN_RECHECK_MAX_BATCHES`` batches per run (the rest wait an hour).
    Logs and returns counts only."""
    from loguru import logger

    service = _container().workspace_domain_service()
    totals = {"checked": 0, "passed": 0, "failed": 0, "lost": 0}
    for _ in range(DOMAIN_RECHECK_MAX_BATCHES):
        counts = await service.recheck_verified_domains(limit=DOMAIN_RECHECK_BATCH)
        for key in totals:
            totals[key] += counts.get(key, 0)
        if counts.get("checked", 0) < DOMAIN_RECHECK_BATCH:
            break
    logger.info("verified domains re-checked: {}", totals)
    return ", ".join(f"{totals[k]} {k}" for k in totals)


# How long the rows of finished action runs stay in the queue: a week for the
# ones that succeeded, a month for the ones that did not (to look into them).
# They hold ids only, but the queue is not an archive.
ACTION_JOBS_KEEP_SUCCEEDED_HOURS = 7 * 24
ACTION_JOBS_KEEP_FAILED_HOURS = 30 * 24


@app.periodic(cron="31 3 * * *", periodic_id="purge_finished_action_jobs")
@app.task(
    name="purge_finished_action_jobs",
    queue=DEFAULT_QUEUE,
    queueing_lock="purge_finished_action_jobs",
)
async def purge_finished_action_jobs(timestamp: int) -> str:
    """Daily: delete the finished rows of the ``actions`` queue (and their
    events) once their retention is over. Also clears the rows that earlier
    releases queued with the whole response in them. Counts nothing, logs
    nothing about the jobs."""
    manager = app.job_manager
    await manager.delete_old_jobs(
        nb_hours=ACTION_JOBS_KEEP_SUCCEEDED_HOURS, queue=ACTIONS_QUEUE
    )
    await manager.delete_old_jobs(
        nb_hours=ACTION_JOBS_KEEP_FAILED_HOURS,
        queue=ACTIONS_QUEUE,
        include_failed=True,
        include_cancelled=True,
        include_aborted=True,
    )
    return "purged"


def run_action_deferrer(queueing_lock: str):
    """Defer ``run_action`` to the actions queue without importing its body."""
    return app.configure_task(
        name=RUN_ACTION, queue=ACTIONS_QUEUE, queueing_lock=queueing_lock
    )


class RegistrationRetryStrategy(BaseRetryStrategy):
    """Waits of ``REGISTRATION_RETRY_WAITS`` between attempts (a longer
    ``Retry-After`` of the destination wins), then gives up."""

    def get_retry_decision(self, *, exception, job):
        if job.attempts + 1 >= REGISTRATION_MAX_ATTEMPTS:
            return None
        wait = REGISTRATION_RETRY_WAITS[min(job.attempts, len(REGISTRATION_RETRY_WAITS) - 1)]
        after = getattr(exception, "retry_after", None) or 0
        return RetryDecision(retry_in={"seconds": max(wait, after)})


@app.task(
    name="register_submission",
    queue=DEFAULT_QUEUE,
    retry=RegistrationRetryStrategy(),
    pass_context=True,
)
async def register_submission(context, delivery_id: str) -> str:
    """One attempt to send a stored submission to the form's registration
    service (docs/open-formulieren-registration.md). The only argument is the
    delivery id: the answers are decrypted inside the attempt and never queued.
    A transient failure raises so the job is retried on the schedule; a
    permanent one, or the last attempt, ends with the delivery ``failed``."""
    outcome = await _container().registration_service().run_delivery(
        delivery_id, job_attempt=context.job.attempts
    )
    if outcome.retry:
        raise RegistrationRetry(outcome.retry_after)
    return outcome.status


@app.periodic(cron="*/5 * * * *", periodic_id="registration_redefer")
@app.task(
    name="registration_redefer",
    queue=DEFAULT_QUEUE,
    queueing_lock="registration_redefer",
)
async def registration_redefer(timestamp: int) -> str:
    """Queue again deliveries whose job was never queued or whose worker died
    (no-op while OPEN_FORMULIEREN_REGISTRATION is off). Counts only."""
    counts = await _container().registration_service().redefer_pending()
    return f"{counts['queued']} queued, {counts['rescued']} rescued"


@app.periodic(cron="17 3 * * *", periodic_id="registration_sweep")
@app.task(
    name="registration_sweep",
    queue=DEFAULT_QUEUE,
    queueing_lock="registration_sweep",
)
async def registration_sweep(timestamp: int) -> str:
    """Nightly: delete delivery records of responses that no longer exist and
    registrations of removed forms (no-op while the switch is off)."""
    counts = await _container().registration_service().sweep_orphans()
    return f"{counts['deliveries']} deliveries, {counts['registrations']} registrations"


@app.task(
    name="deliver_webhook",
    queue=WEBHOOKS_QUEUE,
    retry=WebhookRetryStrategy(),
    pass_context=True,
)
async def deliver_webhook(context, log_id: str) -> str:
    """One attempt to send one webhook delivery (docs/webhooks.md). The only
    argument is the log row's id: the answers are decrypted inside the attempt,
    reduced to the questions the webhook maps, and never queued. A transient
    failure raises so the job is retried with exponential backoff and jitter; a
    permanent one, or the last attempt, ends with the delivery ``failed``."""
    outcome = await _container().webhook_service().run_delivery(
        log_id, job_attempt=context.job.attempts
    )
    if outcome.retry:
        raise WebhookRetry(outcome.retry_after)
    return outcome.status


@app.periodic(cron="*/2 * * * *", periodic_id="redact_erased_options")
@app.task(
    name="redact_erased_options",
    queue=DEFAULT_QUEUE,
    queueing_lock="redact_erased_options",
)
async def redact_erased_options(timestamp: int) -> str:
    """Work through the notes of erased answers that were offered as options of
    other forms (the erasure starts this too; this is the safety net): the
    choices made from them are redacted. Counts only."""
    counts = await _container().option_source_service().redact_erased()
    return ", ".join(f"{count} {name}" for name, count in counts.items())


@app.periodic(cron="*/5 * * * *", periodic_id="webhooks_redefer")
@app.task(
    name="webhooks_redefer",
    queue=WEBHOOKS_QUEUE,
    queueing_lock="webhooks_redefer",
)
async def webhooks_redefer(timestamp: int) -> str:
    """Queue again deliveries whose job was never queued or whose worker died
    (no-op while WEBHOOKS_ENABLED is off). Counts only."""
    counts = await _container().webhook_service().redefer_pending()
    return f"{counts['queued']} queued, {counts['rescued']} rescued"


@app.periodic(cron="41 3 * * *", periodic_id="purge_action_logs")
@app.task(
    name="purge_action_logs",
    queue=WEBHOOKS_QUEUE,
    queueing_lock="purge_action_logs",
)
async def purge_action_logs(timestamp: int) -> str:
    """Daily: delete the action log rows (ids, statuses and timings of each
    webhook delivery) older than 30 days, and the replaced signing secrets of
    webhooks and destinations whose 24 hours are over. Counts only."""
    deleted = await _container().webhook_service().purge_expired()
    return f"{deleted} deleted"


@app.task(
    name="deliver_email",
    queue=EMAILS_QUEUE,
    retry=EmailRetryStrategy(),
    pass_context=True,
)
async def deliver_email(context, log_id: str) -> str:
    """One attempt to send one email of an email action (docs/email-actions.md).
    The only argument is the log row's id: the message is built here, from the
    decrypted answers, and never queued. A transient failure raises so the job is
    retried with exponential backoff and jitter; a permanent one, or the last
    attempt, ends with the delivery ``failed``."""
    outcome = await _container().email_action_service().run_delivery(
        log_id, job_attempt=context.job.attempts
    )
    if outcome.retry:
        raise EmailRetry(outcome.retry_after)
    return outcome.status


@app.periodic(cron="*/5 * * * *", periodic_id="emails_redefer")
@app.task(
    name="emails_redefer",
    queue=EMAILS_QUEUE,
    queueing_lock="emails_redefer",
)
async def emails_redefer(timestamp: int) -> str:
    """Queue again emails whose job was never queued or whose worker died (no-op
    while EMAIL_ACTIONS_ENABLED is off). Counts only."""
    counts = await _container().email_action_service().redefer_pending()
    return f"{counts['queued']} queued, {counts['rescued']} rescued"


@app.periodic(cron="43 3 * * *", periodic_id="purge_email_logs")
@app.task(
    name="purge_email_logs",
    queue=EMAILS_QUEUE,
    queueing_lock="purge_email_logs",
)
async def purge_email_logs(timestamp: int) -> str:
    """Daily: delete the action log rows older than 30 days, so the log is kept
    that long even where this worker does not serve the webhooks queue (which
    has the same purge for every action type). Counts only."""
    deleted = await _container().email_action_service().purge_expired()
    return f"{deleted} deleted"


@app.task(
    name="run_sheets_append",
    queue=INTEGRATIONS_QUEUE,
    retry=SheetsRetryStrategy(),
)
async def run_sheets_append(log_id: str) -> str:
    """One attempt to append one submission to a form's Google Sheet (the
    built-in Google Sheets action, run by the backend). The only argument is the
    log row's id: the row is built here from the decrypted answers and never
    queued. A transient failure raises so the job is retried (5 s, then 25 s); a
    permanent one, or the last attempt, ends the run ``failed`` in the action log."""
    outcome = await _container().sheets_run_service().run_delivery(log_id)
    if outcome.retry:
        raise SheetsRetry(outcome.retry_after)
    return outcome.status


@app.periodic(cron="*/5 * * * *", periodic_id="sheets_redefer")
@app.task(
    name="sheets_redefer",
    queue=INTEGRATIONS_QUEUE,
    queueing_lock="sheets_redefer",
)
async def sheets_redefer(timestamp: int) -> str:
    """Queue again Google Sheets runs whose job was never queued or whose worker
    died. Counts only."""
    counts = await _container().sheets_run_service().redefer_pending()
    return f"{counts['queued']} queued, {counts['rescued']} rescued, {counts['failed']} failed"


@app.task(
    name="build_response_export",
    queue=EXPORTS_QUEUE,
)
async def build_response_export(export_id: str) -> str:
    """Build the file of a large responses export (docs/response-export.md).
    The only argument is the export id: the filters sit sealed on the export
    row, the answers are decrypted inside the job and written as encrypted
    chunks, never queued or logged. A failed build ends the export as failed
    (the requester asks again); a worker that died is found by
    ``response_export_redefer``."""
    return await _container().response_export_service().run_job(export_id)


@app.periodic(cron="*/5 * * * *", periodic_id="response_export_redefer")
@app.task(
    name="response_export_redefer",
    queue=DEFAULT_QUEUE,
    queueing_lock="response_export_redefer",
)
async def response_export_redefer(timestamp: int) -> str:
    """Queue again exports whose job was never queued, rescue those whose
    worker died mid-build. Counts only."""
    counts = await _container().response_export_service().redefer_pending()
    return f"{counts['queued']} queued, {counts['rescued']} rescued, {counts['failed']} failed"


@app.periodic(cron="9 * * * *", periodic_id="response_export_purge")
@app.task(
    name="response_export_purge",
    queue=DEFAULT_QUEUE,
    queueing_lock="response_export_purge",
)
async def response_export_purge(timestamp: int) -> str:
    """Hourly: delete the stored files of exports that outlived their 24 hours
    (a file is also deleted when its requester discards it or responses of the form are deleted). Counts only."""
    deleted = await _container().response_export_service().purge_expired()
    return f"{deleted} deleted"


@app.task(
    name="run_response_import",
    queue=IMPORTS_QUEUE,
)
async def run_response_import(import_id: str) -> str:
    """Check or run an import of submissions from a CSV file
    (docs/response-import.md). The only argument is the import id: the file
    waits encrypted on its own row, the rows are read and stored inside the
    job and never queued or logged. A failed run ends the import as failed (the
    importer starts again); a worker that died is found by
    ``response_import_sweep``."""
    return await _container().response_import_service().run_job(import_id)


@app.periodic(cron="*/5 * * * *", periodic_id="response_import_redefer")
@app.task(
    name="response_import_redefer",
    queue=DEFAULT_QUEUE,
    queueing_lock="response_import_redefer",
)
async def response_import_redefer(timestamp: int) -> str:
    """Every 5 minutes: delete the uploads nobody used within their hour, fail
    (and undo) imports busy past it, queue again imports whose job was never
    queued, fail those that waited too long and those whose worker died, and try
    again the cleanups that failed. Cheap; the hourly sweep also does it. Counts
    only."""
    counts = await _container().response_import_service().redefer_pending()
    return (
        f"{counts['expired']} expired, {counts['queued']} queued, "
        f"{counts['failed']} failed, {counts['undone']} undone"
    )


@app.periodic(cron="23 * * * *", periodic_id="response_import_sweep")
@app.task(
    name="response_import_sweep",
    queue=DEFAULT_QUEUE,
    queueing_lock="response_import_sweep",
)
async def response_import_sweep(timestamp: int) -> str:
    """Hourly: delete the uploaded files of imports that were left unused for an
    hour, queue imports no worker took and fail those whose worker died (an
    import that stored rows undoes them). Runs whether or not CSV_IMPORT_ENABLED
    is on. Counts only."""
    counts = await _container().response_import_service().purge_expired()
    return (
        f"{counts['expired']} expired, {counts['orphans']} orphans, "
        f"{counts['queued']} queued, {counts['failed']} failed, {counts['undone']} undone"
    )


@app.periodic(cron="29 3 * * *", periodic_id="purge_form_drafts")
@app.task(
    name="purge_form_drafts",
    queue=DEFAULT_QUEUE,
    queueing_lock="purge_form_drafts",
)
async def purge_form_drafts(timestamp: int) -> str:
    """Daily: delete the saved drafts of forms that are past their expiry, and
    the ones of forms that no longer keep drafts. Counts only."""
    counts = await _container().form_draft_service().purge()
    return f"{counts['expired']} expired, {counts['unwanted']} of forms that keep none"
