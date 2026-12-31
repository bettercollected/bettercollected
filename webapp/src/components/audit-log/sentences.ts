import { clientHost, isAiAppsRule, orderScopes, OAUTH_SCOPES } from '@app/lib/mcp-oauth';
import { AuditEntryDto, AuditLabels } from '@app/models/dtos/audit-log-dto';

// One plain sentence per audit entry, in the reader's language. The server sends codes, ids and the current labels of
// the ids on the page (never prose, never an answer or an address); the words are here and in
// `public/locales/<lang>/common.json` under `AUDIT_LOG.SENTENCE`. No id of a person, form or response reaches the sentence (a session id, which the server sends only to an Owner or an Admin, is shown beside it): a person who has left
// is "a member who has left", a form or team that is gone is "an item that no longer exists". An event kind this file
// does not know gets the neutral fallback sentence, so a newer server never breaks the page.

export type Translate = (key: string, options?: Record<string, unknown>) => string;

/** The event kinds the server can return today (backend services/audit_log/catalog.py `AREAS`). */
export const AUDIT_EVENTS = [
    'access_grant_added',
    'access_grant_changed',
    'access_grant_removed',
    'access_mode_changed',
    'team_created',
    'team_renamed',
    'team_deleted',
    'team_member_added',
    'team_member_removed',
    'team_linked',
    'access_member_purged',
    'member_invited',
    'member_invitation_revoked',
    'member_invitation_accepted',
    'member_removed',
    'member_role_changed',
    'form_published',
    'form_deleted',
    'form_creator_reassigned',
    'response_staff_edit',
    'response_revision_read',
    'responses_deleted',
    'response_export',
    'api_key_revoked',
    'api_key_created',
    'api_key_role_changed',
    'api_key_scope_changed',
    'api_key_form_added',
    'api_key_form_removed',
    'sso_break_glass_request',
    'sso_break_glass_sign_in',
    'totp_policy_changed',
    'totp_reset',
    'sso_connection_created',
    'sso_connection_enabled',
    'sso_connection_disabled',
    'sso_connection_deleted',
    'sso_required_changed',
    'sso_default_role_changed',
    'domain_claimed',
    'domain_verified',
    'domain_removed',
    'scim_token_created',
    'scim_token_rotated',
    'scim_token_revoked',
    'scim_group_role_changed',
    'ai_consent_changed',
    'captcha_setting_changed',
    'app_theme_changed',
    'custom_domain_changed',
    'custom_domain_removed',
    'audit_retention_changed',
    'email_action_created',
    'email_action_updated',
    'email_action_enabled',
    'email_action_disabled',
    'email_action_deleted',
    'registration_service_created',
    'registration_service_updated',
    'registration_service_deleted',
    'form_registration_enabled',
    'form_registration_changed',
    'form_registration_disabled',
    'webhook_destination_created',
    'webhook_destination_updated',
    'webhook_destination_deleted',
    'form_copied_out',
    'form_promoted',
    'audit_log_exported',
    'report_view_created',
    'report_view_updated',
    'report_view_deleted',
    'report_view_shared',
    'report_view_unshared',
    'report_exported',
    'oauth_app_connected',
    'oauth_app_revoked',
    'oauth_token_reuse',
    'ai_apps_policy_changed'
] as const;

/** The parts of an integration's configuration an entry may name as changed (backend `AUTOMATION_PARTS`); any other is not shown. */
export const AUDIT_PARTS = [
    'name',
    'en',
    'nl',
    'fields',
    'team_recipients',
    'respondent_copy',
    'condition',
    'all_questions',
    'base_url',
    'objecttypes_base_url',
    'auth',
    'secret',
    'organisation_name',
    'service',
    'path',
    'variables',
    'object_type',
    'reference_path',
    'url',
    'previous_secrets',
    'scope',
    'definition'
] as const;

// Private-use characters that mark the names in a finished sentence, so the page can set them in bold. They are
// stripped from every name first, so a name can never forge a mark.
const OPEN = '\uE000';
const CLOSE = '\uE001';
const SENTENCE = 'AUDIT_LOG.SENTENCE';

export interface SentenceSegment {
    text: string;
    /** A person, form or team named in the sentence. */
    strong: boolean;
}

export interface Sentence {
    /** The plain sentence. */
    text: string;
    segments: SentenceSegment[];
    /** The translation key used: `AUDIT_LOG.SENTENCE.FALLBACK` for an unknown kind. */
    key: string;
}

export interface SentenceContext {
    labels: Partial<AuditLabels> | undefined;
    t: Translate;
    /** The form this list is about: its own sentences say "this form", never its name. */
    formId?: string;
}

const clean = (value: string) => value.replace(/[\uE000\uE001]/g, '');
const mark = (value: string) => `${OPEN}${clean(value)}${CLOSE}`;
const present = (value: string | null | undefined): value is string => typeof value === 'string' && value.length > 0;

/** Split a finished sentence at its marks. */
export function toSegments(marked: string): SentenceSegment[] {
    const segments: SentenceSegment[] = [];
    let strong = false;
    let current = '';
    for (const char of marked) {
        if (char === OPEN || char === CLOSE) {
            if (current) segments.push({ text: current, strong });
            current = '';
            strong = char === OPEN;
        } else {
            current += char;
        }
    }
    if (current) segments.push({ text: current, strong });
    return segments;
}

/** A sentence starts with a capital, whether it begins with a name or with "a member who has left". */
function capitalise(marked: string): string {
    const index = [...marked].findIndex((char) => char !== OPEN && char !== CLOSE);
    if (index < 0) return marked;
    const chars = [...marked];
    chars[index] = chars[index].toLocaleUpperCase();
    return chars.join('');
}

export function describeEntry(entry: AuditEntryDto, { labels, t, formId: fixedForm }: SentenceContext): Sentence {
    const name = (key: string, options?: Record<string, unknown>) => mark(t(`AUDIT_LOG.NAME.${key}`, options));

    const member = (id: string | null | undefined, whenMissing: 'someone' | 'former' = 'someone'): string => {
        if (!present(id)) return name(whenMissing === 'someone' ? 'SOMEONE' : 'FORMER_MEMBER');
        const label = labels?.members?.[id];
        if (label?.status === 'member') return present(label.name) ? mark(label.name) : name('MEMBER_UNNAMED');
        return name('FORMER_MEMBER');
    };
    const form = (id: string | null | undefined): string => {
        if (present(id) && fixedForm && id === fixedForm) return t('AUDIT_LOG.NAME.THIS_FORM');
        const label = present(id) ? labels?.forms?.[id] : undefined;
        if (label?.status === 'available') return present(label.title) ? mark(label.title) : name('UNTITLED_FORM');
        return name('GONE');
    };
    const team = (id: string | null | undefined): string => {
        const label = present(id) ? labels?.teams?.[id] : undefined;
        if (label?.status === 'available' && present(label.name)) return mark(label.name);
        return name('GONE');
    };
    const roleName = (role: string | null | undefined): string => {
        const code = present(role) ? role.toUpperCase() : '';
        // COLLABORATOR is how the server stores an Editor
        const known = code === 'COLLABORATOR' ? 'EDITOR' : code;
        // an API key with no role of its own acts as the member who made it
        if (known === 'CREATOR') return t('AUDIT_LOG.NAME.ROLE_CREATOR');
        return ['OWNER', 'ADMIN', 'EDITOR', 'REVIEWER', 'VIEWER', 'PRIVACY_OFFICER'].includes(known) ? t(`WORKSPACE_ROLES.${known}.NAME`) : t('AUDIT_LOG.NAME.ROLE_UNKNOWN');
    };

    // an AI app by a name nobody can choose: the host of its client metadata URL, else "an AI app"
    const aiApp = (clientId: string | null | undefined): string => {
        const host = clientHost(clientId);
        return host ? t('AUDIT_LOG.NAME.AI_APP', { host: clean(host) }) : t('AUDIT_LOG.NAME.AI_APP_UNKNOWN');
    };

    // which parts of an integration changed, from the fixed vocabulary only (an unknown name is not shown)
    const changedParts = (source: AuditEntryDto, list: string[]) => {
        const parts = (source.changed ?? []).filter((part) => (AUDIT_PARTS as readonly string[]).includes(part)).slice(0, 6).map((part) => t(`AUDIT_LOG.PART.${part}`));
        if (parts.length > 0) list.push(t(`${SENTENCE}.DETAIL_CHANGED`, { parts: parts.join(', ') }));
    };

    const actor = member(entry.actorId);
    const target = member(entry.targetUserId, 'former');
    const hasCount = typeof entry.count === 'number';
    let key = '';
    let values: Record<string, unknown> = { actor };
    // extra facts appended in brackets (an export's format, a key that gained access)
    const details: string[] = [];

    switch (entry.event) {
        case 'access_grant_added':
        case 'access_grant_changed': {
            const subject = present(entry.targetUserId) ? member(entry.targetUserId) : present(entry.groupId) ? t(`${SENTENCE}.SUBJECT_TEAM`, { team: team(entry.groupId) }) : name('SOMEONE');
            key = entry.event === 'access_grant_added' && entry.grantExport ? 'ACCESS_GRANT_ADDED_EXPORT' : entry.event.toUpperCase();
            values = { actor, subject, role: roleName(entry.grantRole), form: form(entry.formId) };
            break;
        }
        case 'access_grant_removed': {
            const subject = present(entry.targetUserId) ? member(entry.targetUserId) : present(entry.groupId) ? t(`${SENTENCE}.SUBJECT_TEAM`, { team: team(entry.groupId) }) : name('SOMEONE');
            key = 'ACCESS_GRANT_REMOVED';
            values = { actor, subject, form: form(entry.formId) };
            break;
        }
        case 'access_mode_changed':
            key = entry.accessMode === 'restricted' ? 'ACCESS_MODE_CHANGED_RESTRICTED' : entry.accessMode === 'workspace' ? 'ACCESS_MODE_CHANGED_WORKSPACE' : 'ACCESS_MODE_CHANGED_OTHER';
            values = { actor, form: form(entry.formId) };
            break;
        case 'team_created':
        case 'team_renamed':
            key = entry.event.toUpperCase();
            values = { actor, team: team(entry.groupId) };
            break;
        case 'team_linked':
            // an entry that does not say (an older server) reads as a link
            key = entry.linked === false ? 'TEAM_UNLINKED' : 'TEAM_LINKED';
            values = { actor, team: team(entry.groupId) };
            break;
        case 'team_deleted':
            key = hasCount ? 'TEAM_DELETED' : 'TEAM_DELETED_NO_COUNT';
            values = { actor, count: entry.count };
            break;
        case 'team_member_added':
        case 'team_member_removed':
            key = entry.event.toUpperCase();
            values = { actor, target, team: team(entry.groupId) };
            break;
        case 'access_member_purged':
            key = hasCount ? 'ACCESS_MEMBER_PURGED' : 'ACCESS_MEMBER_PURGED_NO_COUNT';
            values = { target, count: entry.count };
            break;
        case 'member_invited':
            key = 'MEMBER_INVITED';
            values = { actor, role: roleName(entry.role) };
            break;
        case 'member_invitation_revoked':
            key = 'MEMBER_INVITATION_REVOKED';
            break;
        case 'member_invitation_accepted':
            key = 'MEMBER_INVITATION_ACCEPTED';
            values = { target: present(entry.targetUserId) ? target : actor, role: roleName(entry.role) };
            break;
        case 'member_removed':
            key = 'MEMBER_REMOVED';
            values = { actor, target };
            break;
        case 'member_role_changed':
            key = present(entry.previousRole) ? 'MEMBER_ROLE_CHANGED' : 'MEMBER_ROLE_CHANGED_NO_PREVIOUS';
            values = { actor, target, role: roleName(entry.role), previous: roleName(entry.previousRole) };
            break;
        case 'form_published':
        case 'form_deleted':
            key = entry.event.toUpperCase();
            values = { actor, form: form(entry.formId) };
            break;
        case 'form_copied_out':
            // the file download is recorded with the channel "file" (it names no other workspace); a copy to a workspace has none
            key = entry.exportChannel === 'file' ? 'FORM_COPIED_OUT_FILE' : 'FORM_COPIED_OUT';
            values = { actor, form: form(entry.formId) };
            break;
        case 'form_promoted':
            key = 'FORM_PROMOTED';
            values = { actor, form: form(entry.formId) };
            if (typeof entry.count === 'number' && entry.count > 0) details.push(t(`${SENTENCE}.DETAIL_ADJUSTED`, { count: entry.count }));
            break;
        case 'form_creator_reassigned':
            key = 'FORM_CREATOR_REASSIGNED';
            values = { actor, target, form: form(entry.formId), to: member(entry.toUserId) };
            break;
        case 'response_staff_edit':
        case 'response_revision_read':
            key = typeof entry.revision === 'number' ? entry.event.toUpperCase() : `${entry.event.toUpperCase()}_NO_REVISION`;
            values = { actor, form: form(entry.formId), revision: entry.revision };
            break;
        case 'responses_deleted':
            key = hasCount ? 'RESPONSES_DELETED' : 'RESPONSES_DELETED_NO_COUNT';
            values = { actor, form: form(entry.formId), count: entry.count };
            break;
        case 'response_export': {
            const channel = { response_pdf: 'PDF', all_submissions: 'ALL', api_key: 'API', mcp: 'MCP' }[entry.exportChannel ?? ''];
            key = channel ? `RESPONSE_EXPORT_${channel}` : 'RESPONSE_EXPORT';
            values = { actor, form: form(entry.formId) };
            if (present(entry.exportFormat)) details.push(clean(entry.exportFormat).toUpperCase().slice(0, 12));
            if (hasCount) details.push(t(`${SENTENCE}.DETAIL_ROWS`, { count: entry.count }));
            break;
        }
        case 'report_exported':
            key = 'REPORT_EXPORTED';
            values = { actor, form: form(entry.formId) };
            if (present(entry.exportFormat)) details.push(clean(entry.exportFormat).toUpperCase().slice(0, 12));
            if (hasCount) details.push(t(`${SENTENCE}.DETAIL_GROUPS`, { count: entry.count }));
            break;
        case 'audit_log_exported':
            key = entry.formId ? 'AUDIT_LOG_EXPORTED_FORM' : 'AUDIT_LOG_EXPORTED';
            values = { actor, form: form(entry.formId) };
            if (present(entry.exportFormat)) details.push(clean(entry.exportFormat).toUpperCase().slice(0, 12));
            if (hasCount) details.push(t(`${SENTENCE}.DETAIL_ENTRIES`, { count: entry.count }));
            break;
        case 'report_view_created':
        case 'report_view_deleted':
        case 'report_view_shared':
        case 'report_view_unshared':
            key = entry.event.toUpperCase();
            values = { actor, form: form(entry.formId) };
            break;
        case 'report_view_updated':
            key = 'REPORT_VIEW_UPDATED';
            values = { actor, form: form(entry.formId) };
            changedParts(entry, details);
            break;
        case 'api_key_created':
            key = entry.keyRole?.toLowerCase() === 'creator' ? 'API_KEY_CREATED_CREATOR' : present(entry.keyRole) ? 'API_KEY_CREATED_ROLE' : 'API_KEY_CREATED';
            values = { actor, role: roleName(entry.keyRole) };
            if (entry.formScope === 'listed') details.push(t(`${SENTENCE}.DETAIL_KEY_LISTED`));
            break;
        case 'api_key_revoked': {
            const reason = { member_removed: 'MEMBER_REMOVED', account_deleted: 'ACCOUNT_DELETED', scim_deprovisioned: 'DEPROVISIONED' }[entry.reason ?? ''];
            key = reason ? `API_KEY_REVOKED_${reason}` : 'API_KEY_REVOKED';
            values = { actor, target };
            break;
        }
        case 'api_key_role_changed':
            key = present(entry.keyRoleBefore) ? 'API_KEY_ROLE_CHANGED' : 'API_KEY_ROLE_CHANGED_NO_BEFORE';
            values = { actor, role: roleName(entry.keyRole), previous: roleName(entry.keyRoleBefore) };
            if (entry.widened) details.push(t(`${SENTENCE}.DETAIL_KEY_WIDENED`));
            break;
        case 'api_key_scope_changed':
            key = entry.formScope === 'listed' ? 'API_KEY_SCOPE_CHANGED_LISTED' : entry.formScope === 'all' ? 'API_KEY_SCOPE_CHANGED_ALL' : 'API_KEY_SCOPE_CHANGED';
            if (entry.widened) details.push(t(`${SENTENCE}.DETAIL_KEY_WIDENED`));
            break;
        case 'api_key_form_added':
        case 'api_key_form_removed':
            key = entry.event.toUpperCase();
            values = { actor, form: form(entry.formId) };
            if (entry.widened) details.push(t(`${SENTENCE}.DETAIL_KEY_WIDENED`));
            break;
        case 'totp_policy_changed':
            key = entry.required === true ? 'TOTP_POLICY_CHANGED_ON' : entry.required === false ? 'TOTP_POLICY_CHANGED_OFF' : 'TOTP_POLICY_CHANGED';
            break;
        case 'totp_reset':
            key = 'TOTP_RESET';
            values = { actor, target };
            break;
        case 'sso_connection_created':
        case 'sso_connection_enabled':
        case 'sso_connection_disabled':
        case 'sso_connection_deleted':
            key = entry.event.toUpperCase();
            if (present(entry.connectionType)) details.push(clean(entry.connectionType).toUpperCase().slice(0, 12));
            break;
        case 'sso_required_changed':
            key = entry.required === true ? 'SSO_REQUIRED_CHANGED_ON' : entry.required === false ? 'SSO_REQUIRED_CHANGED_OFF' : 'SSO_REQUIRED_CHANGED';
            break;
        case 'sso_default_role_changed':
            key = present(entry.previousRole) ? 'SSO_DEFAULT_ROLE_CHANGED' : 'SSO_DEFAULT_ROLE_CHANGED_NO_PREVIOUS';
            values = { actor, role: roleName(entry.role), previous: roleName(entry.previousRole) };
            break;
        case 'domain_claimed':
        case 'domain_verified':
        case 'domain_removed':
        case 'scim_token_created':
        case 'scim_token_rotated':
        case 'scim_token_revoked':
        case 'custom_domain_changed':
        case 'custom_domain_removed':
            key = entry.event.toUpperCase();
            break;
        case 'scim_group_role_changed':
            key = !present(entry.role) ? 'SCIM_GROUP_ROLE_CHANGED_UNMAPPED' : present(entry.previousRole) ? 'SCIM_GROUP_ROLE_CHANGED' : 'SCIM_GROUP_ROLE_CHANGED_NO_PREVIOUS';
            values = { actor, role: roleName(entry.role), previous: roleName(entry.previousRole) };
            break;
        case 'audit_retention_changed':
            key = typeof entry.retentionMonths === 'number' ? (typeof entry.previousRetentionMonths === 'number' ? 'AUDIT_RETENTION_CHANGED' : 'AUDIT_RETENTION_CHANGED_NO_PREVIOUS') : 'AUDIT_RETENTION_CHANGED_UNKNOWN';
            values = { actor, months: entry.retentionMonths, previous: entry.previousRetentionMonths };
            break;
        case 'ai_consent_changed':
            key = entry.enabled === true ? 'AI_CONSENT_CHANGED_ON' : entry.enabled === false ? 'AI_CONSENT_CHANGED_OFF' : 'AI_CONSENT_CHANGED';
            break;
        case 'captcha_setting_changed':
            // the workspace's default (no form) or one form's own setting
            key = entry.formId ? (entry.enabled === true ? 'CAPTCHA_SETTING_CHANGED_FORM_ON' : entry.enabled === false ? 'CAPTCHA_SETTING_CHANGED_FORM_OFF' : 'CAPTCHA_SETTING_CHANGED_FORM') : entry.enabled === true ? 'CAPTCHA_SETTING_CHANGED_ON' : entry.enabled === false ? 'CAPTCHA_SETTING_CHANGED_OFF' : 'CAPTCHA_SETTING_CHANGED';
            values = { actor, form: form(entry.formId) };
            break;
        case 'app_theme_changed': {
            // the two theme names are proper nouns and are the same in every language; anything else the server might
            // send is not shown
            const themeName = (value: string | null | undefined) => (value === 'daybreak' ? 'Daybreak' : value === 'pigment' ? 'Pigment' : '');
            const now = themeName(entry.appTheme);
            const before = themeName(entry.previousAppTheme);
            key = now ? (before ? 'APP_THEME_CHANGED' : 'APP_THEME_CHANGED_NO_PREVIOUS') : 'APP_THEME_CHANGED_UNKNOWN';
            values = { actor, theme: now, previous: before };
            break;
        }
        case 'email_action_created':
        case 'email_action_updated':
        case 'email_action_enabled':
        case 'email_action_disabled':
        case 'email_action_deleted':
        case 'form_registration_enabled':
        case 'form_registration_changed':
        case 'form_registration_disabled':
            key = entry.event.toUpperCase();
            values = { actor, form: form(entry.formId) };
            if (entry.event === 'email_action_updated' || entry.event === 'form_registration_changed') changedParts(entry, details);
            break;
        case 'registration_service_created':
        case 'registration_service_updated':
        case 'registration_service_deleted':
        case 'webhook_destination_created':
        case 'webhook_destination_updated':
        case 'webhook_destination_deleted':
            key = entry.event.toUpperCase();
            if (entry.event === 'registration_service_updated' || entry.event === 'webhook_destination_updated') changedParts(entry, details);
            break;
        case 'oauth_app_connected': {
            key = 'OAUTH_APP_CONNECTED';
            values = { actor, app: aiApp(entry.clientId) };
            // the permissions by their words; a scope this page does not know is not shown
            const scopes = orderScopes(entry.oauthScopes ?? [])
                .filter((scope) => (OAUTH_SCOPES as readonly string[]).includes(scope))
                .map((scope) => t(`AUDIT_LOG.SCOPE.${scope.replace(':', '_').toUpperCase()}`));
            if (scopes.length > 0) details.push(t(`${SENTENCE}.DETAIL_SCOPES`, { scopes: scopes.join(', ') }));
            break;
        }
        case 'oauth_app_revoked': {
            const reason = { revoked_by_user: 'BY_USER', revoked_by_admin: 'BY_ADMIN', apps_restricted: 'APPS_RESTRICTED', apps_off: 'APPS_OFF' }[entry.reason ?? ''];
            key = reason ? `OAUTH_APP_REVOKED_${reason}` : 'OAUTH_APP_REVOKED';
            values = { actor, app: aiApp(entry.clientId) };
            break;
        }
        case 'oauth_token_reuse':
            key = 'OAUTH_TOKEN_REUSE';
            values = { app: aiApp(entry.clientId), target };
            break;
        case 'ai_apps_policy_changed': {
            const rule = (value: string | null | undefined) => (isAiAppsRule(value) ? t(`AUDIT_LOG.NAME.AI_APPS_${value.toUpperCase()}`) : '');
            const now = rule(entry.aiApps);
            const before = rule(entry.previousAiApps);
            key = now ? (before ? 'AI_APPS_POLICY_CHANGED' : 'AI_APPS_POLICY_CHANGED_NO_PREVIOUS') : 'AI_APPS_POLICY_CHANGED_UNKNOWN';
            values = { actor, rule: now, previous: before };
            break;
        }
        case 'sso_break_glass_sign_in':
            key = 'SSO_BREAK_GLASS_SIGN_IN';
            break;
        case 'sso_break_glass_request':
            key = 'SSO_BREAK_GLASS_REQUEST';
            break;
        default:
            key = 'FALLBACK';
    }

    let marked = t(`${SENTENCE}.${key}`, values);
    if (details.length > 0) {
        // "... (CSV, 12 responses)." — the facts go before the full stop
        const stem = marked.replace(/\.\s*$/, '');
        marked = `${stem} (${details.join(', ')}).`;
    }
    marked = capitalise(marked);
    const segments = toSegments(marked);
    return { text: segments.map((segment) => segment.text).join(''), segments, key: `${SENTENCE}.${key}` };
}
