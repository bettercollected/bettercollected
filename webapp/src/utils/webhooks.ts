// Pure helpers of the webhooks screens (docs/webhooks.md): the same address
// rules the server applies (the server decides; this only tells people early),
// and the translation keys of what it answers.

export const URL_MAX = 2048;
export const MAX_FIELDS = 100;
export const KEY_PATTERN = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
/** A signing secret a person enters: printable ASCII without spaces. */
export const SECRET_PATTERN = /^[\x21-\x7e]{24,256}$/;

export const ERROR_CODES = [
    'webhooks_off',
    'invalid_url',
    'not_https',
    'not_allowed',
    'unreachable',
    'invalid_key',
    'unknown_variable',
    'variable_not_supported',
    'file_not_sent',
    'too_many_fields',
    'too_many_webhooks',
    'url_unreadable',
    'rate_limited',
    'forbidden',
    'not_found',
    'invalid_condition',
    'host_not_allowed',
    'format_locked',
    'format_has_no_fields',
    'format_has_no_context',
    'format_not_signed',
    'invalid_secret',
    'url_or_destination',
    'uses_destination',
    'format_has_no_destination',
    'destination_not_found',
    'changed_meanwhile',
    'invalid_name',
    'name_taken',
    'too_many_destinations',
    'destination_in_use',
    'audit_unavailable'
] as const;

export const DELIVERY_ERROR_CODES = [
    'http_4xx',
    'http_5xx',
    'timeout',
    'unreachable',
    'tls_error',
    'redirect_refused',
    'not_allowed',
    'invalid_url',
    'too_large',
    'secret_unreadable',
    'url_unreadable',
    'answers_unreadable',
    'disabled',
    'destination_changed',
    'webhook_changed',
    'internal_error',
    'condition_not_met',
    'condition_invalid'
] as const;

const isKnown = (list: readonly string[], code: unknown): code is string => typeof code === 'string' && list.includes(code);

/** The code of a failed call: the API's `code`, else one from the HTTP status. */
export function errorCodeOf(error: any): string {
    const code = error?.data?.code;
    if (typeof code === 'string') return code;
    switch (error?.status) {
        case 403:
            return 'forbidden';
        case 404:
            return 'not_found';
        case 429:
            return 'rate_limited';
        default:
            return 'unknown';
    }
}

export const errorKey = (code: unknown) => `WEBHOOKS.ERROR.${isKnown(ERROR_CODES, code) ? code : 'unknown'}`;

/**
 * What the form of a webhook or a destination says about reading it, or null. It is read again whenever the window gets
 * the focus: once it was read, a failure of that matters only when it is gone, or its address cannot be read any more.
 */
export function readErrorCode({ data, error }: { data?: unknown; error?: unknown }): string | null {
    if (!error) return null;
    const code = errorCodeOf(error);
    return !data || code === 'not_found' || code === 'url_unreadable' ? code : null;
}

/** The same on the page of the workspace's destinations, where a few codes are about a destination, not a webhook. */
export function destinationErrorKey(code: unknown): string {
    switch (code) {
        case 'not_found':
            return 'WEBHOOKS.DESTINATIONS.NOT_FOUND';
        case 'url_unreadable':
            return 'WEBHOOKS.DESTINATIONS.URL_UNREADABLE';
        case 'rate_limited':
            return 'WEBHOOKS.DESTINATIONS.RATE_LIMITED';
        default:
            return errorKey(code);
    }
}

/** For a form's webhook whose address is checked (it is saved or switched on): the address is its destination's when it uses one. */
export const addressErrorKey = (code: string, usesDestination: boolean) => (code === 'rate_limited' || (code === 'url_unreadable' && usesDestination) ? destinationErrorKey(code) : errorKey(code));

export const deliveryErrorKey = (code?: string | null) => `WEBHOOKS.DELIVERIES.ERROR.${isKnown(DELIVERY_ERROR_CODES, code) ? code : 'unknown'}`;

/** Which field of the form a refusal belongs to (so it sits next to it), or null for the form as a whole. */
export function errorField(code: string): 'url' | 'fields' | 'condition' | 'secret' | 'destination' | 'name' | null {
    switch (code) {
        case 'invalid_url':
        case 'not_https':
        case 'not_allowed':
        case 'unreachable':
        case 'host_not_allowed':
            return 'url';
        case 'invalid_key':
        case 'unknown_variable':
        case 'variable_not_supported':
        case 'file_not_sent':
        case 'too_many_fields':
            return 'fields';
        case 'invalid_condition':
            return 'condition';
        case 'invalid_secret':
            return 'secret';
        case 'destination_not_found':
        case 'url_or_destination':
        case 'format_has_no_destination':
            return 'destination';
        case 'invalid_name':
        case 'name_taken':
            return 'name';
        default:
            return null;
    }
}

/**
 * What is wrong with an address before it is sent, or null. Mirrors the
 * server's syntax rules (https, no credentials, default port, no fragment);
 * the server still checks what the name resolves to.
 */
export function urlProblem(value: string): 'empty' | 'not_https' | 'invalid_url' | null {
    const text = value.trim();
    if (!text) return 'empty';
    if (text.length > URL_MAX || /[\s\\]/.test(text)) return 'invalid_url';
    let parsed: URL;
    try {
        parsed = new URL(text);
    } catch {
        return /^[a-z][a-z0-9+.-]*:/i.test(text) ? 'invalid_url' : 'not_https';
    }
    if (parsed.protocol !== 'https:') return 'not_https';
    if (parsed.username || parsed.password || text.includes('@')) return 'invalid_url';
    if (parsed.port && parsed.port !== '443') return 'invalid_url';
    if (!parsed.hostname || !parsed.hostname.includes('.') || /^[\d.]+$/.test(parsed.hostname) || parsed.hostname.startsWith('[')) return 'invalid_url';
    return null;
}

/** The translation key of what is wrong with an address, for the field it was typed in. */
export const urlProblemKey = (problem: 'empty' | 'not_https' | 'invalid_url') => (problem === 'empty' ? 'WEBHOOKS.EDITOR.URL_EMPTY' : errorKey(problem));

/** The host name of an address that `urlProblem` accepts, as the server shows it: without a dot at the end. */
export const hostOf = (value: string) => new URL(value.trim()).hostname.replace(/\.+$/, '');

/** At least this many different characters in an entered secret. */
export const SECRET_MIN_DISTINCT = 8;

/** Too few different characters, or a piece at most half as long said over and over ("passwordpassw..."): guessed offline from one signed delivery. */
const isWeakSecret = (value: string) => {
    if (new Set(value).size < SECRET_MIN_DISTINCT) return true;
    for (let period = 1; period <= value.length / 2; period++) if (value.slice(period) === value.slice(0, -period)) return true;
    return false;
};

/** Whether a secret someone entered can be used (the server decides; this is `signing.entered`'s rule). */
export const isValidSecret = (value: string) => SECRET_PATTERN.test(value) && !isWeakSecret(value);

/** Whether a webhook sends every question, so there is nothing to pick: a built-in action that moved here (`legacy_list`, `slack`, `discord`). */
export const sendsEveryQuestionByFormat = (format?: string | null) => !!format && format !== 'envelope';

/** Whether deliveries of this format are signed: a message to Slack or Discord is not. */
export const isSigned = (format?: string | null) => format !== 'slack' && format !== 'discord';

export const defaultKeyOf = (source: string) => source.replace(/[^A-Za-z0-9_]/g, '_');
export const isValidKey = (key: string) => KEY_PATTERN.test(key);

/**
 * The answer of a mutation, taken out of the query cache: it stays there as long as the page is open, and may have a
 * signing secret. Not with the `reset` of the hook: the one a handler has is from before its request, and knows nothing of it.
 */
export async function andForget<T>(request: Promise<T> & { reset: () => void }): Promise<T> {
    const response = await request;
    request.reset();
    return response;
}

export const WAITING_STATUSES = ['pending', 'in_progress', 'retrying'] as const;

/** A time in the reader's language, or an empty string when there is none. */
export function formatDateTime(value: string | null | undefined, language: string): string {
    if (!value) return '';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(language, { dateStyle: 'medium', timeStyle: 'short' });
}

/** `850 ms`, `2.4 s`; empty when unknown. */
export function formatDuration(ms: number | null | undefined): string {
    if (ms === null || ms === undefined) return '';
    return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`;
}
