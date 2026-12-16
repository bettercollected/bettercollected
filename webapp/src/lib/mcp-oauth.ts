// The MCP server's OAuth sign-in as the webapp sees it (docs/mcp-oauth-design.md, "Consent"): the consent page's
// address, the words for the scopes and for a client, and the checks on where the browser may be sent. Pure
// functions, shared by the consent page, "Connected apps" and the audit log.

/** The consent page: the backend's `/authorize` sends the browser here with `?request=<id>`. */
export const CONSENT_PATH = '/oauth/authorize';

// a pending request's id: URL-safe characters only, as the backend makes them (and its routes accept at most 64)
const REQUEST_ID = /^[A-Za-z0-9_-]{1,64}$/;

/** The request id from the page's `request` query value, or null for a missing or malformed one. */
export function consentRequestId(value: unknown): string | null {
    const first = Array.isArray(value) ? value[0] : value;
    return typeof first === 'string' && REQUEST_ID.test(first) ? first : null;
}

/** The consent page's address for a request. */
export function consentPath(requestId: string): string {
    return `${CONSENT_PATH}?${new URLSearchParams({ request: requestId }).toString()}`;
}

/** Whether `path` is the consent page of one request and nothing else (a sign-in or a second step may return there). */
export function isConsentPath(path: string | null | undefined): boolean {
    if (typeof path !== 'string') return false;
    const [pathname, query, ...rest] = path.split('?');
    if (rest.length > 0 || pathname !== CONSENT_PATH || query === undefined || path.includes('#')) return false;
    const params = new URLSearchParams(query);
    return [...params.keys()].length === 1 && consentRequestId(params.get('request')) !== null;
}

/**
 * Where the browser may be sent after a decision: the client's redirect URI, which the server checked (https, or a
 * loopback http address). Anything that is not an http(s) URL is refused, so a `javascript:` or `data:` address can
 * never be followed even if one came back.
 */
export function isFollowableRedirect(value: unknown): value is string {
    if (typeof value !== 'string' || value.length > 4096) return false;
    try {
        const url = new URL(value);
        return url.protocol === 'https:' || url.protocol === 'http:';
    } catch {
        return false;
    }
}

/** Refresh tokens: on its own it lets the app do nothing. */
export const OFFLINE_SCOPE = 'offline_access';

/** The scopes an AI app can be given, in the order they are shown, with their words. */
export const OAUTH_SCOPES = ['forms:read', 'forms:write', 'responses:read', 'deletion_requests:read', 'offline_access'] as const;

const SCOPE_KEYS: Record<string, string> = {
    'forms:read': 'FORMS_READ',
    'forms:write': 'FORMS_WRITE',
    'responses:read': 'RESPONSES_READ',
    'deletion_requests:read': 'DELETIONS_READ',
    offline_access: 'OFFLINE'
};

/** The translation key of a scope's short label (`STAFF.OAUTH_SCOPES.<X>`), or null for a scope this page does not know. */
export function scopeLabelKey(scope: string): string | null {
    return SCOPE_KEYS[scope] ? `STAFF.OAUTH_SCOPES.${SCOPE_KEYS[scope]}` : null;
}

/** The translation key of a scope's one-line explanation, or null. */
export function scopeHintKey(scope: string): string | null {
    return SCOPE_KEYS[scope] ? `STAFF.OAUTH_SCOPES.${SCOPE_KEYS[scope]}_HINT` : null;
}

/** `scopes` in the order they are shown; scopes this page does not know go last, as the server sent them. */
export function orderScopes(scopes: readonly string[]): string[] {
    const known = OAUTH_SCOPES.filter((scope) => scopes.includes(scope));
    return [...known, ...scopes.filter((scope) => !(OAUTH_SCOPES as readonly string[]).includes(scope))];
}

/**
 * A client by a name nobody can choose: the host of an `https://` client id (a client metadata document, such as
 * `https://chatgpt.com/oauth/client.json`), else null (a registered `bcc_…` id names nothing).
 */
export function clientHost(clientId: string | null | undefined): string | null {
    if (typeof clientId !== 'string' || !clientId.startsWith('https://')) return null;
    try {
        const host = new URL(clientId).hostname;
        return /^[a-z0-9.-]+$/i.test(host) && host.includes('.') ? host.toLowerCase() : null;
    } catch {
        return null;
    }
}

/** Who may connect AI apps in a workspace (`ai_apps`). */
export const AI_APPS_RULES = ['admins', 'members', 'off'] as const;
export type AiAppsRule = (typeof AI_APPS_RULES)[number];

export function isAiAppsRule(value: unknown): value is AiAppsRule {
    return typeof value === 'string' && (AI_APPS_RULES as readonly string[]).includes(value);
}

/** Whether moving from `from` to `to` ends connections: only admins after all members, or off after anything. */
export function ruleRevokes(from: AiAppsRule, to: AiAppsRule): boolean {
    return from !== to && (to === 'off' || (to === 'admins' && from === 'members'));
}
