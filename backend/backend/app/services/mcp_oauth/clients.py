"""The clients of the MCP server's OAuth sign-in (docs/mcp-oauth-design.md,
"Clients" and "Redirect URIs").

A client is known one of two ways:

* **CIMD** (client ID metadata document): the ``client_id`` is an ``https``
  URL, and the document at that URL names the client and its redirect URIs.
  It is fetched through the SSRF guard (``services/safe_http.py``): https on
  the default port, public addresses only, pinned to the address checked, no
  redirects, 5 seconds, 64 KiB. It is cached for its ``Cache-Control`` max-age,
  at most a day; a document that cannot be fetched again once its cache ends
  refuses the client rather than serving the stale one.
* **DCR** (dynamic client registration, RFC 7591): a public client (no
  secret) registered through ``/register``, with a generated ``client_id``.
  Pruned when unused for ``DCR_UNUSED_DAYS``.

**Redirect URIs** are matched exactly against the client's, except for
loopback (``http://localhost`` and ``http://127.0.0.1``), where the port is
ignored (RFC 8252 §7.3). Anything else must be ``https`` on a host of
``MCP_OAUTH_REDIRECT_HOSTS``, matched exactly: a client may call itself
anything, so the host is what limits where a code can go. A redirect URI with a
fragment or a user name is refused.
"""

import asyncio
import datetime as dt
import json
import re
import secrets
import ssl
from dataclasses import dataclass
from typing import Awaitable, Callable, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

import httpcore
from common.clock import utcnow
from loguru import logger

from backend.app.repositories.postgres.mcp_oauth import PostgresMcpOAuthRepository
from backend.app.schemas.mcp_oauth import CLIENT_CIMD, CLIENT_DCR, OAuthClientDocument
from backend.app.services import safe_http
from backend.app.services.mcp_oauth.service import OAuthError
from backend.config import settings

DCR_PREFIX = "bcc_"
DCR_UNUSED_DAYS = 90
MAX_REDIRECT_URIS = 10
MAX_URI_LENGTH = 2048
MAX_NAME_LENGTH = 100
MAX_DOCUMENT_BYTES = 64 * 1024
CIMD_TIMEOUTS = {"connect": 5.0, "read": 5.0, "write": 5.0, "pool": 5.0}
CIMD_TOTAL_TIMEOUT_S = 5.0
# how long a CIMD document is kept: its max-age, within these
CIMD_CACHE_DEFAULT = dt.timedelta(hours=1)
CIMD_CACHE_MIN = dt.timedelta(minutes=1)
CIMD_CACHE_MAX = dt.timedelta(days=1)
# a client's last use is written at most this often
TOUCH_EVERY = dt.timedelta(days=1)

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_USER_AGENT = b"bettercollected-oauth-client-metadata/1.0"
_MAX_AGE = re.compile(r"(?:^|,)\s*max-age\s*=\s*(\d+)\s*(?:,|$)", re.IGNORECASE)
_NO_CACHE = re.compile(r"(?:^|,)\s*(?:no-store|no-cache)\s*(?:,|$)", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


# -- redirect URIs -----------------------------------------------------------------
def allowed_redirect_hosts() -> frozenset:
    hosts = settings.mcp_oauth.REDIRECT_HOSTS or ""
    return frozenset(h.strip().lower() for h in hosts.split(",") if h.strip())


@dataclass(frozen=True)
class _Uri:
    scheme: str
    host: str
    port: Optional[int]
    path: str
    query: str

    @property
    def loopback(self) -> bool:
        return self.host in LOOPBACK_HOSTS


def _parse(uri) -> Optional[_Uri]:
    if not isinstance(uri, str) or not uri or len(uri) > MAX_URI_LENGTH:
        return None
    if not uri.isascii() or any(ch.isspace() or ord(ch) < 0x20 for ch in uri):
        return None
    try:
        parts = urlsplit(uri)
        port = parts.port
    except ValueError:
        return None
    if parts.fragment or "#" in uri:
        return None
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        return None
    host = (parts.hostname or "").lower()
    if not host:
        return None
    return _Uri(parts.scheme.lower(), host, port, parts.path or "/", parts.query)


def redirect_uri_allowed(uri: str) -> bool:
    """Whether ``uri`` may be a redirect URI at all: loopback over http(s) on
    any port, or https on one of ``MCP_OAUTH_REDIRECT_HOSTS``."""
    parsed = _parse(uri)
    if parsed is None:
        return False
    if parsed.loopback:
        return parsed.scheme in ("http", "https")
    return parsed.scheme == "https" and parsed.host in allowed_redirect_hosts()


def redirect_uri_matches(uri: str, registered: Iterable[str]) -> bool:
    """Whether the requested ``uri`` is one of the client's ``registered``
    redirect URIs and is allowed: exactly equal, or, for loopback, equal but
    for the port (RFC 8252 §7.3)."""
    if not redirect_uri_allowed(uri):
        return False
    requested = _parse(uri)
    for candidate in registered:
        if candidate == uri:
            return True
        known = _parse(candidate)
        if (
            requested.loopback
            and known is not None
            and known.loopback
            and (known.scheme, known.host, known.path, known.query)
            == (requested.scheme, requested.host, requested.path, requested.query)
        ):
            return True
    return False


def redirect_host(uri: str) -> str:
    """The host the consent screen shows for a redirect URI."""
    parsed = _parse(uri)
    return parsed.host if parsed else ""


def _clean_name(value, fallback: str) -> str:
    if not isinstance(value, str):
        return fallback
    name = _CONTROL.sub("", value).strip()[:MAX_NAME_LENGTH]
    return name or fallback


# -- CIMD --------------------------------------------------------------------------
def is_cimd_client_id(client_id: str) -> bool:
    return isinstance(client_id, str) and client_id.startswith("https://")


def _cimd_url(client_id: str) -> Tuple[str, str]:
    """``(url, host)`` of a CIMD client_id, which must be an https URL with a
    path, no query and no fragment, and exactly as normalised."""
    invalid = OAuthError("invalid_client", "The client_id is not a usable URL.")
    try:
        url, host = safe_http.checked_https_url(
            client_id, max_length=MAX_URI_LENGTH, allow_query=False
        )
    except safe_http.UrlRefused:
        raise invalid
    if url != client_id or urlsplit(url).path in ("", "/") or "#" in client_id:
        raise invalid
    return url, host


# fetch(url, host) -> (status, headers, body); tests replace it
Fetcher = Callable[[str, str], Awaitable[Tuple[int, list, bytes]]]


async def resolve(host: str, port: int = 443) -> List[str]:
    """Looked up here on every fetch, so tests can replace it."""
    return await safe_http.resolve(host, port)


def network_backend(host: str, address: str) -> httpcore.AsyncNetworkBackend:
    """The connection for one fetch. Tests replace this."""
    return safe_http.PinnedBackend(host, address)


async def fetch_document(url: str, host: str) -> Tuple[int, list, bytes]:
    """GET ``url`` through the SSRF guard: a public address, pinned; no
    redirects followed; at most ``MAX_DOCUMENT_BYTES``."""
    try:
        address = await safe_http.public_address(host, lambda h, p: resolve(h, p))
    except safe_http.AddressRefused:
        raise OAuthError("invalid_client", "The client metadata could not be fetched.")
    headers = [
        (b"User-Agent", _USER_AGENT),
        (b"Accept", b"application/json"),
        (b"Accept-Encoding", b"identity"),
    ]
    async with httpcore.AsyncConnectionPool(
        ssl_context=safe_http.ssl_context(),
        network_backend=network_backend(host, address),
        max_connections=1,
        retries=0,
        http2=False,
    ) as pool:
        async with pool.stream(
            "GET", url, headers=headers, extensions={"timeout": CIMD_TIMEOUTS}
        ) as response:
            length = safe_http.header_value(response.headers, b"content-length")
            if length and length.isdigit() and int(length) > MAX_DOCUMENT_BYTES:
                raise OAuthError("invalid_client", "The client metadata is too large.")
            chunks, total = [], 0
            async for chunk in response.aiter_stream():
                total += len(chunk)
                if total > MAX_DOCUMENT_BYTES:
                    raise OAuthError(
                        "invalid_client", "The client metadata is too large."
                    )
                chunks.append(chunk)
            return response.status, list(response.headers), b"".join(chunks)


def _cache_for(headers: list) -> dt.timedelta:
    value = safe_http.header_value(headers, b"cache-control") or ""
    if _NO_CACHE.search(value):
        return CIMD_CACHE_MIN
    found = _MAX_AGE.search(value)
    if not found:
        return CIMD_CACHE_DEFAULT
    seconds = dt.timedelta(seconds=min(int(found.group(1)), 10**7))
    return max(CIMD_CACHE_MIN, min(CIMD_CACHE_MAX, seconds))


def _supports_public_auth(doc: dict) -> bool:
    """Whether the client can authenticate as a public client (``none``):
    its declared method, or one of the methods it lists as supported.
    ChatGPT's document declares ``private_key_jwt`` but supports ``none`` too,
    and picks a method both sides support (this server: ``none`` only)."""
    if doc.get("token_endpoint_auth_method", "none") == "none":
        return True
    supported = doc.get("token_endpoint_auth_methods_supported")
    return isinstance(supported, list) and "none" in supported


def parse_cimd(client_id: str, body: bytes) -> Tuple[str, List[str]]:
    """``(client_name, redirect_uris)`` of a client metadata document, which
    must name itself (``client_id`` equal to its URL), be able to act as a
    public client (``none``) and list its redirect URIs."""
    refused = OAuthError("invalid_client", "The client metadata is not usable.")
    try:
        doc = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise refused
    if not isinstance(doc, dict) or doc.get("client_id") != client_id:
        raise refused
    if "client_secret" in doc or not _supports_public_auth(doc):
        raise refused
    uris = doc.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise refused
    if not all(isinstance(u, str) and _parse(u) is not None for u in uris):
        raise refused
    return _clean_name(doc.get("client_name"), urlsplit(client_id).hostname), uris


# -- DCR ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Registration:
    client: OAuthClientDocument
    issued_at: int
    grant_types: List[str]

    def response(self) -> dict:
        """The registration response (RFC 7591 §3.2.1)."""
        return {
            "client_id": self.client.client_id,
            "client_id_issued_at": self.issued_at,
            "client_name": self.client.name,
            "redirect_uris": list(self.client.redirect_uris),
            "grant_types": self.grant_types,
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }


def _metadata_error(description: str) -> OAuthError:
    return OAuthError("invalid_client_metadata", description)


def validate_registration(metadata) -> Tuple[str, List[str], List[str]]:
    """``(client_name, redirect_uris, grant_types)`` of a registration request,
    or raises ``invalid_client_metadata`` / ``invalid_redirect_uri``. Public
    clients only (``token_endpoint_auth_method: none``); a request that leaves
    it out is registered as one, and told so in the response."""
    if not isinstance(metadata, dict):
        raise _metadata_error("The registration must be a JSON object.")
    method = metadata.get("token_endpoint_auth_method", "none")
    if method != "none":
        raise _metadata_error(
            "Only public clients are supported (token_endpoint_auth_method: none)."
        )
    grant_types = metadata.get("grant_types", ["authorization_code"])
    allowed = {"authorization_code", "refresh_token"}
    if (
        not isinstance(grant_types, list)
        or "authorization_code" not in grant_types
        or not set(grant_types) <= allowed
    ):
        raise _metadata_error(
            "grant_types must include authorization_code, and may add refresh_token."
        )
    response_types = metadata.get("response_types", ["code"])
    if response_types != ["code"]:
        raise _metadata_error('response_types must be ["code"].')
    uris = metadata.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise OAuthError(
            "invalid_redirect_uri",
            f"redirect_uris must list 1 to {MAX_REDIRECT_URIS} addresses.",
        )
    for uri in uris:
        if not redirect_uri_allowed(uri):
            raise OAuthError(
                "invalid_redirect_uri",
                "A redirect URI must be loopback, or https on an allowed host.",
            )
    name = _clean_name(metadata.get("client_name"), "Unnamed client")
    return name, list(dict.fromkeys(uris)), sorted(set(grant_types))


# -- the service -------------------------------------------------------------------
class McpOAuthClients:
    def __init__(
        self,
        repo: PostgresMcpOAuthRepository,
        clock: Callable[[], dt.datetime] = utcnow,
        fetch: Optional[Fetcher] = None,
    ):
        self._repo = repo
        self._clock = clock
        self._fetch = fetch

    async def register(self, metadata) -> Registration:
        name, uris, grant_types = validate_registration(metadata)
        now = self._clock()
        client = OAuthClientDocument(
            client_id=DCR_PREFIX + secrets.token_urlsafe(24),
            kind=CLIENT_DCR,
            name=name,
            redirect_uris=uris,
            last_used_at=now,
        )
        await self._repo.save_client(client)
        return Registration(client, int(now.timestamp()), grant_types)

    async def resolve(self, client_id: str) -> OAuthClientDocument:
        """The client ``client_id`` names, or raises ``invalid_client``: a
        registered DCR client, or a CIMD client whose document is cached or
        fetched now."""
        if not isinstance(client_id, str) or not client_id:
            raise OAuthError("invalid_client", "The client_id is missing.")
        if is_cimd_client_id(client_id):
            client = await self._cimd(client_id)
        else:
            client = await self._repo.get_client(client_id)
            if client is None or client.kind != CLIENT_DCR:
                raise OAuthError("invalid_client", "The client is not registered.")
        await self._touch(client)
        return client

    async def _cimd(self, client_id: str) -> OAuthClientDocument:
        url, host = _cimd_url(client_id)
        now = self._clock()
        cached = await self._repo.get_client(client_id)
        if (
            cached is not None
            and cached.kind == CLIENT_CIMD
            and cached.cache_until
            and cached.cache_until > now
        ):
            return cached
        fetch = self._fetch or fetch_document
        try:
            status, headers, body = await asyncio.wait_for(
                fetch(url, host), CIMD_TOTAL_TIMEOUT_S
            )
        except OAuthError:
            raise
        except (
            asyncio.TimeoutError,
            httpcore.TimeoutException,
            httpcore.NetworkError,
            httpcore.ProtocolError,
            ssl.SSLError,
            OSError,
        ) as error:
            logger.info(
                "mcp-oauth: client metadata of {} not fetched ({})",
                host,
                type(error).__name__,
            )
            raise OAuthError(
                "invalid_client", "The client metadata could not be fetched."
            )
        if status != 200:
            raise OAuthError(
                "invalid_client", "The client metadata could not be fetched."
            )
        name, uris = parse_cimd(client_id, body)
        client = (
            cached
            if cached is not None
            else OAuthClientDocument(client_id=client_id, kind=CLIENT_CIMD, name=name)
        )
        client.kind = CLIENT_CIMD
        client.name = name
        client.redirect_uris = uris
        client.cache_until = now + _cache_for(headers)
        return await self._repo.save_client(client)

    async def _touch(self, client: OAuthClientDocument) -> None:
        now = self._clock()
        if client.last_used_at is None or now - client.last_used_at >= TOUCH_EVERY:
            client.last_used_at = now
            await self._repo.save_client(client)

    async def purge(self) -> int:
        """Delete DCR clients unused for ``DCR_UNUSED_DAYS`` and CIMD
        documents whose cache ended more than a day ago."""
        return await self._repo.purge_clients(
            self._clock(), dt.timedelta(days=DCR_UNUSED_DAYS)
        )
