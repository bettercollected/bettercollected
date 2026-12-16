"""The repository of the MCP server's OAuth sign-in (Postgres only; revision
0042, docs/mcp-oauth-design.md): clients, authorization requests, grants,
authorization codes and tokens.

Every change that must not be half done runs in one transaction on locked
rows: claiming a code (two requests presenting it cannot both win), rotating a
refresh token (two refreshes with the same token get the same successor or a
revocation, never two live successors) and revoking a grant. Locks are always
taken on tokens (or a code) first, a token before its successor, and the grant
last, so the paths cannot deadlock.

A token is only accepted while its grant is live: revoking a grant is one row,
and every code and token of it stops working at once.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

from common.records.codec import decode, row_values
from common.records.repository import RecordRepository
from sqlalchemy import TIMESTAMP, and_, cast, func, or_, select
from sqlalchemy.exc import IntegrityError

from backend.app.schemas.mcp_oauth import (
    ACCESS,
    CLIENT_CIMD,
    CLIENT_DCR,
    REFRESH,
    REVOKED_BY_USER,
    REVOKED_CODE_REUSE,
    REVOKED_EXPIRED,
    REVOKED_REFRESH_REUSE,
    OAuthClientDocument,
    OAuthCodeDocument,
    OAuthGrantDocument,
    OAuthRequestDocument,
    OAuthTokenDocument,
)
from backend.db.models import (
    OAuthClientRow,
    OAuthCodeRow,
    OAuthGrantRow,
    OAuthRequestRow,
    OAuthTokenRow,
)

# claim_code outcomes
CODE_OK = "ok"
CODE_UNKNOWN = "unknown"  # no such code, or it expired, or its grant ended
CODE_REUSED = "reused"  # already used: its grant was revoked

# bind_request / claim_request outcomes
REQUEST_OK = "ok"
REQUEST_GONE = "gone"  # unknown, expired or already used
REQUEST_OTHER_SESSION = "other_session"  # opened in another browser session
REQUEST_BAD_CSRF = "bad_csrf"

# rotate_refresh outcomes
REFRESH_ISSUED = "issued"  # a new pair
REFRESH_REPLAYED = "replayed"  # the same pair again, within the grace window
REFRESH_REUSED = "reused"  # a used token after the window: the grant was revoked
REFRESH_INVALID = "invalid"  # unknown, expired, revoked, another client's, ended grant

# How long an expired code or request is kept before the purge deletes it, and
# an ended (revoked or expired) grant, for "Connected apps" and the audit.
EXPIRED_CODE_KEEP = dt.timedelta(days=1)
ENDED_GRANT_KEEP = dt.timedelta(days=90)


def grant_is_live(grant: Optional[OAuthGrantDocument], now: dt.datetime) -> bool:
    return grant is not None and grant.revoked_at is None and grant.expires_at > now


@dataclass
class RefreshOutcome:
    status: str
    grant: Optional[OAuthGrantDocument] = None
    # REFRESH_ISSUED: the new rows; REFRESH_REPLAYED: the stored successor
    access: Optional[OAuthTokenDocument] = None
    refresh: Optional[OAuthTokenDocument] = None
    sealed: Optional[str] = None


# make_pair(grant, presented refresh token row) -> (access row, refresh row,
# the pair sealed for the grace window, or None)
PairMaker = Callable[
    [OAuthGrantDocument, OAuthTokenDocument],
    Tuple[OAuthTokenDocument, OAuthTokenDocument, Optional[str]],
]


class PostgresMcpOAuthRepository(RecordRepository):
    row = OAuthGrantRow
    document = OAuthGrantDocument

    # -- grants ----------------------------------------------------------------
    async def get_grant(self, grant_id: str) -> Optional[OAuthGrantDocument]:
        return await self.one(OAuthGrantRow.id == str(grant_id))

    async def live_grant_for(
        self, user_id: str, workspace_id, client_id: str, now: dt.datetime
    ) -> Optional[OAuthGrantDocument]:
        """The person's live grant for this client in this workspace, if any."""
        return await self.one(
            OAuthGrantRow.user_id == str(user_id),
            OAuthGrantRow.workspace_id == str(workspace_id),
            OAuthGrantRow.client_id == str(client_id),
            OAuthGrantRow.revoked_at.is_(None),
            OAuthGrantRow.expires_at > now,
        )

    async def live_grants(
        self, *, user_id: Optional[str] = None, workspace_id=None, now: dt.datetime
    ) -> List[OAuthGrantDocument]:
        where = [OAuthGrantRow.revoked_at.is_(None), OAuthGrantRow.expires_at > now]
        if user_id is not None:
            where.append(OAuthGrantRow.user_id == str(user_id))
        if workspace_id is not None:
            where.append(OAuthGrantRow.workspace_id == str(workspace_id))
        return await self.many(*where)

    async def save_grant(self, grant: OAuthGrantDocument) -> OAuthGrantDocument:
        return await self.save_document(grant)

    async def consent(
        self,
        user_id: str,
        workspace_id,
        client_id: str,
        now: dt.datetime,
        apply: Callable[[Optional[OAuthGrantDocument]], OAuthGrantDocument],
    ) -> OAuthGrantDocument:
        """Record a consent: the person's unrevoked grant for this client in
        this workspace is updated by ``apply`` (re-consent), or a new one made
        (``apply(None)``). One unrevoked grant per (person, workspace, client)
        is guaranteed by a partial unique index; an unrevoked one past its
        longest life is revoked first. Two consents at once: the one that loses
        the insert retries once and updates the winner's grant."""
        for attempt in (1, 2):
            try:
                async with self._session() as session, session.begin():
                    doc = (
                        await session.execute(
                            select(OAuthGrantRow.doc)
                            .where(
                                OAuthGrantRow.user_id == str(user_id),
                                OAuthGrantRow.workspace_id == str(workspace_id),
                                OAuthGrantRow.client_id == str(client_id),
                                OAuthGrantRow.revoked_at.is_(None),
                            )
                            .with_for_update()
                        )
                    ).scalar_one_or_none()
                    current = None if doc is None else decode(OAuthGrantDocument, doc)
                    if current is not None and not grant_is_live(current, now):
                        self._mark_revoked(current, REVOKED_EXPIRED, now)
                        await session.execute(
                            self._upsert_statement(row_values(current))
                        )
                        current = None
                    grant = apply(current)
                    await session.execute(self._upsert_statement(row_values(grant)))
                return grant
            except IntegrityError:
                if attempt == 2:
                    raise
        raise AssertionError("unreachable")

    async def touch_grant(self, grant_id: str, now: dt.datetime) -> None:
        """Record a use of a live grant (``last_used_at`` only)."""
        async with self._session() as session, session.begin():
            grant = await self._locked_grant(session, grant_id)
            if grant_is_live(grant, now):
                grant.last_used_at = now
                await session.execute(self._upsert_statement(row_values(grant)))

    async def revoke_grant(self, grant_id: str, reason: str, now: dt.datetime) -> bool:
        """Revoke one live grant; False when it is not live."""
        return bool(
            await self._revoke_where(now, reason, OAuthGrantRow.id == str(grant_id))
        )

    async def revoke_grants(
        self,
        reason: str,
        now: dt.datetime,
        *,
        user_id: Optional[str] = None,
        workspace_ids: Optional[Iterable] = None,
    ) -> List[str]:
        """Revoke the live grants of a person (in some workspaces, or all), or
        of whole workspaces. Returns the revoked grants' ids."""
        where = []
        if user_id is not None:
            where.append(OAuthGrantRow.user_id == str(user_id))
        if workspace_ids is not None:
            ids = [str(w) for w in workspace_ids]
            if not ids:
                return []
            where.append(OAuthGrantRow.workspace_id.in_(ids))
        if not where:
            raise ValueError("revoke_grants needs a person or workspaces")
        return await self._revoke_where(now, reason, *where)

    async def _revoke_where(self, now, reason, *where) -> List[str]:
        async with self._session() as session, session.begin():
            docs = (
                (
                    await session.execute(
                        select(OAuthGrantRow.doc)
                        .where(*where, OAuthGrantRow.revoked_at.is_(None))
                        .order_by(OAuthGrantRow.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            revoked = []
            for doc in docs:
                grant = decode(OAuthGrantDocument, doc)
                self._mark_revoked(grant, reason, now)
                await session.execute(self._upsert_statement(row_values(grant)))
                revoked.append(str(grant.id))
        return revoked

    @staticmethod
    def _mark_revoked(grant: OAuthGrantDocument, reason: str, now: dt.datetime):
        grant.revoked_at = now
        grant.revoked_reason = reason
        grant.updated_at = now

    async def _locked_grant(self, session, grant_id) -> Optional[OAuthGrantDocument]:
        doc = (
            await session.execute(
                select(OAuthGrantRow.doc)
                .where(OAuthGrantRow.id == str(grant_id))
                .with_for_update()
            )
        ).scalar_one_or_none()
        return None if doc is None else decode(OAuthGrantDocument, doc)

    # -- clients ---------------------------------------------------------------
    async def get_client(self, client_id: str) -> Optional[OAuthClientDocument]:
        return await self.one_of(
            OAuthClientRow, OAuthClientDocument, OAuthClientRow.client_id == client_id
        )

    async def save_client(self, client: OAuthClientDocument) -> OAuthClientDocument:
        """Store a client. Two first fetches of one CIMD document at once: the
        second finds the first's row (``client_id`` is unique) and updates it."""
        try:
            return await self.save_document(client, OAuthClientRow)
        except IntegrityError:
            stored = await self.get_client(client.client_id)
            if stored is None:
                raise
            client.id = stored.id
            client.created_at = stored.created_at
            return await self.save_document(client, OAuthClientRow)

    async def purge_clients(self, now: dt.datetime, unused: dt.timedelta) -> int:
        """Delete DCR clients unused for ``unused`` that have no live grant, and
        cached CIMD documents
        whose cache ended more than ``EXPIRED_CODE_KEEP`` ago (fetched again
        when next used). The table is small: the times are read from the doc."""

        def stamp(field):  # a datetime in the doc is {"$date": "<ISO>"}
            return cast(
                OAuthClientRow.doc[field]["$date"].astext, TIMESTAMP(timezone=True)
            )

        last_used = func.coalesce(stamp("last_used_at"), OAuthClientRow.created_at)
        cache_until = stamp("cache_until")
        kind = OAuthClientRow.doc["kind"].astext
        # a client with a live grant stays, however long ago it last authorized:
        # refreshing never resolves the client, and its next /authorize needs it
        live_grant = (
            select(OAuthGrantRow.id)
            .where(
                OAuthGrantRow.client_id == OAuthClientRow.client_id,
                OAuthGrantRow.revoked_at.is_(None),
                OAuthGrantRow.expires_at > now,
            )
            .exists()
        )
        return await self.delete_where(
            or_(
                and_(kind == CLIENT_DCR, last_used <= now - unused, ~live_grant),
                and_(kind == CLIENT_CIMD, cache_until <= now - EXPIRED_CODE_KEEP),
            ),
            row=OAuthClientRow,
        )

    # -- requests (the consent page) --------------------------------------------
    async def add_request(self, request: OAuthRequestDocument) -> OAuthRequestDocument:
        return await self.save_document(request, OAuthRequestRow)

    async def get_request(self, request_id: str) -> Optional[OAuthRequestDocument]:
        return await self.one_of(
            OAuthRequestRow, OAuthRequestDocument, OAuthRequestRow.id == str(request_id)
        )

    async def _locked_request(self, session, request_id):
        doc = (
            await session.execute(
                select(OAuthRequestRow.doc)
                .where(OAuthRequestRow.id == str(request_id))
                .with_for_update()
            )
        ).scalar_one_or_none()
        return None if doc is None else decode(OAuthRequestDocument, doc)

    async def bind_request(
        self, request_id: str, session_id: str, csrf_hash: str, now: dt.datetime
    ) -> Tuple[str, Optional[OAuthRequestDocument]]:
        """Bind a pending request to the browser session that opened the
        consent page, and store the hash of the page's new CSRF token (the
        latest page load's token is the one that counts). ``(REQUEST_OK,
        request)``, ``(REQUEST_GONE, None)`` (unknown, expired or used) or
        ``(REQUEST_OTHER_SESSION, None)``."""
        async with self._session() as session, session.begin():
            request = await self._locked_request(session, request_id)
            if request is None or request.used_at or request.expires_at <= now:
                return REQUEST_GONE, None
            if request.session_id and request.session_id != session_id:
                return REQUEST_OTHER_SESSION, None
            request.session_id = session_id
            request.csrf_hash = csrf_hash
            await session.execute(
                self._upsert_statement(row_values(request), OAuthRequestRow)
            )
            return REQUEST_OK, request

    async def claim_request(
        self,
        request_id: str,
        session_id: str,
        check_csrf: Callable[[str], bool],
        now: dt.datetime,
    ) -> Tuple[str, Optional[OAuthRequestDocument]]:
        """Use a pending request once, for the decision: it must be live,
        bound to ``session_id``, and ``check_csrf(stored hash)`` must pass.
        ``(REQUEST_OK, request)`` or ``(REQUEST_GONE | REQUEST_OTHER_SESSION |
        REQUEST_BAD_CSRF, None)``; only an OK claim marks it used."""
        async with self._session() as session, session.begin():
            request = await self._locked_request(session, request_id)
            if request is None or request.used_at or request.expires_at <= now:
                return REQUEST_GONE, None
            if not request.session_id or request.session_id != session_id:
                return REQUEST_OTHER_SESSION, None
            if not request.csrf_hash or not check_csrf(request.csrf_hash):
                return REQUEST_BAD_CSRF, None
            request.used_at = now
            await session.execute(
                self._upsert_statement(row_values(request), OAuthRequestRow)
            )
            return REQUEST_OK, request

    # -- codes -----------------------------------------------------------------
    async def add_code(self, code: OAuthCodeDocument) -> None:
        await self.save_document(code, OAuthCodeRow)

    async def claim_code(
        self, code_hash: str, now: dt.datetime
    ) -> Tuple[str, Optional[OAuthCodeDocument], Optional[OAuthGrantDocument]]:
        """Use a code once. A second use revokes its grant, and with it every
        token issued from the first (RFC 6749 §4.1.2)."""
        async with self._session() as session, session.begin():
            doc = (
                await session.execute(
                    select(OAuthCodeRow.doc)
                    .where(OAuthCodeRow.code_hash == code_hash)
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if doc is None:
                return CODE_UNKNOWN, None, None
            code = decode(OAuthCodeDocument, doc)
            grant = await self._locked_grant(session, code.grant_id)
            if code.used_at is not None:
                if grant_is_live(grant, now):
                    self._mark_revoked(grant, REVOKED_CODE_REUSE, now)
                    await session.execute(self._upsert_statement(row_values(grant)))
                return CODE_REUSED, code, grant
            if code.expires_at <= now or not grant_is_live(grant, now):
                return CODE_UNKNOWN, code, grant
            code.used_at = now
            code.updated_at = now
            await session.execute(
                self._upsert_statement(row_values(code), OAuthCodeRow)
            )
            return CODE_OK, code, grant

    # -- tokens ----------------------------------------------------------------
    async def add_tokens(self, *tokens: OAuthTokenDocument) -> None:
        async with self._session() as session, session.begin():
            for token in tokens:
                await session.execute(
                    self._upsert_statement(row_values(token), OAuthTokenRow)
                )

    async def live_access(
        self, token_hash: str, now: dt.datetime
    ) -> Optional[Tuple[OAuthTokenDocument, OAuthGrantDocument]]:
        """The access token and its grant, while both are live."""
        token = await self.one_of(
            OAuthTokenRow,
            OAuthTokenDocument,
            OAuthTokenRow.token_hash == token_hash,
            OAuthTokenRow.kind == ACCESS,
            OAuthTokenRow.expires_at > now,
        )
        if token is None or token.revoked_at is not None:
            return None
        grant = await self.get_grant(token.grant_id)
        if not grant_is_live(grant, now):
            return None
        return token, grant

    async def find_token(self, token_hash: str) -> Optional[OAuthTokenDocument]:
        return await self.one_of(
            OAuthTokenRow, OAuthTokenDocument, OAuthTokenRow.token_hash == token_hash
        )

    async def revoke_token(self, token_hash: str, client_id: str, now) -> bool:
        """Revoke one token of ``client_id`` (RFC 7009). A refresh token takes
        its whole grant with it, as RFC 7009 §2.1 allows: the grant is what the
        person sees and the client asked to end."""
        async with self._session() as session, session.begin():
            token = await self._locked_token(session, token_hash)
            if token is None or token.client_id != client_id:
                return False
            if token.kind == REFRESH:
                grant = await self._locked_grant(session, token.grant_id)
                if grant_is_live(grant, now):
                    self._mark_revoked(grant, REVOKED_BY_USER, now)
                    await session.execute(self._upsert_statement(row_values(grant)))
            if token.revoked_at is None:
                token.revoked_at = now
                token.updated_at = now
                await session.execute(
                    self._upsert_statement(row_values(token), OAuthTokenRow)
                )
            return True

    async def _locked_token(self, session, token_hash) -> Optional[OAuthTokenDocument]:
        doc = (
            await session.execute(
                select(OAuthTokenRow.doc)
                .where(OAuthTokenRow.token_hash == token_hash)
                .with_for_update()
            )
        ).scalar_one_or_none()
        return None if doc is None else decode(OAuthTokenDocument, doc)

    async def rotate_refresh(
        self,
        token_hash: str,
        client_id: str,
        now: dt.datetime,
        make_pair: PairMaker,
        grace: dt.timedelta,
    ) -> RefreshOutcome:
        """Use a refresh token, all in one transaction:

        * unused and live: mark it rotated and store the new pair
          (``make_pair``), keeping the sealed pair for ``grace``;
        * already rotated, within ``grace``, and its successor not used yet:
          the same pair again (a client retrying a lost response, or two of
          its workers refreshing at once);
        * already rotated otherwise: reuse, so the grant is revoked;
        * unknown, expired, revoked, another client's, or of an ended grant:
          refused, nothing changes."""
        async with self._session() as session, session.begin():
            token = await self._locked_token(session, token_hash)
            if token is None or token.kind != REFRESH or token.client_id != client_id:
                return RefreshOutcome(REFRESH_INVALID)
            # tokens before the grant, always (token -> successor -> grant): a
            # refresh or revocation with the successor locks successor ->
            # grant, so this order leaves no cycle to deadlock on
            successor = None
            if token.successor_id is not None:
                successor = await self._locked_token_by_id(session, token.successor_id)
            grant = await self._locked_grant(session, token.grant_id)
            if not grant_is_live(grant, now) or token.revoked_at is not None:
                return RefreshOutcome(REFRESH_INVALID)
            if token.rotated_at is not None:
                if (
                    token.grace_until is not None
                    and now < token.grace_until
                    and token.successor_sealed
                    and successor is not None
                    and successor.rotated_at is None
                    and successor.revoked_at is None
                ):
                    return RefreshOutcome(
                        REFRESH_REPLAYED, grant, sealed=token.successor_sealed
                    )
                self._mark_revoked(grant, REVOKED_REFRESH_REUSE, now)
                await session.execute(self._upsert_statement(row_values(grant)))
                token.successor_sealed = None
                token.updated_at = now
                await session.execute(
                    self._upsert_statement(row_values(token), OAuthTokenRow)
                )
                return RefreshOutcome(REFRESH_REUSED, grant)
            if token.expires_at <= now:
                return RefreshOutcome(REFRESH_INVALID)
            access, refresh, sealed = make_pair(grant, token)
            token.rotated_at = now
            token.successor_id = str(refresh.id)
            token.successor_sealed = sealed if grace.total_seconds() > 0 else None
            token.grace_until = now + grace if token.successor_sealed else None
            token.updated_at = now
            for row in (token, access, refresh):
                await session.execute(
                    self._upsert_statement(row_values(row), OAuthTokenRow)
                )
            return RefreshOutcome(REFRESH_ISSUED, grant, access, refresh)

    async def _locked_token_by_id(self, session, token_id):
        doc = (
            await session.execute(
                select(OAuthTokenRow.doc)
                .where(OAuthTokenRow.id == str(token_id))
                .with_for_update()
            )
        ).scalar_one_or_none()
        return None if doc is None else decode(OAuthTokenDocument, doc)

    async def tokens_of(self, grant_id: str) -> Sequence[OAuthTokenDocument]:
        return await self.many(
            OAuthTokenRow.grant_id == str(grant_id),
            row=OAuthTokenRow,
            document=OAuthTokenDocument,
        )

    # -- the purge -------------------------------------------------------------
    async def purge(self, now: dt.datetime) -> int:
        """Delete expired tokens, codes and requests, and grants that ended
        more than ``ENDED_GRANT_KEEP`` ago. A rotated refresh token stays
        until it expires, so its reuse is still recognised (and revokes the
        grant) until then. Returns how many rows went."""
        deleted = await self.delete_where(
            OAuthTokenRow.expires_at <= now, row=OAuthTokenRow
        )
        deleted += await self.delete_where(
            OAuthCodeRow.expires_at <= now - EXPIRED_CODE_KEEP, row=OAuthCodeRow
        )
        deleted += await self.delete_where(
            OAuthRequestRow.expires_at <= now - EXPIRED_CODE_KEEP, row=OAuthRequestRow
        )
        ended = now - ENDED_GRANT_KEEP
        deleted += await self.delete_where(
            or_(OAuthGrantRow.revoked_at <= ended, OAuthGrantRow.expires_at <= ended),
            row=OAuthGrantRow,
        )
        return deleted
