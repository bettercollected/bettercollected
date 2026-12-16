'use client';

import React, { useEffect, useState } from 'react';

import Link from 'next/link';

import BetterCollectedLogo from '@Components/icons/bettercollected-logo';
import { BadgeCheck, TriangleAlert } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import { PAGE_CARD } from '@app/components/ui/page-surface';
import { OFFLINE_SCOPE, consentPath, isFollowableRedirect, orderScopes, scopeHintKey, scopeLabelKey } from '@app/lib/mcp-oauth';
import { SSO_REQUIRED_NOTICE, selectWorkspaceUrl } from '@app/lib/workspace-selection';
import { Button } from '@app/shadcn/components/ui/button';
import { ConsentDecision, ConsentRequest, ConsentWorkspace, oauthFailureOf, useDecideConsentMutation, useGetConsentRequestQuery } from '@app/store/workspaces/mcp-oauth-api';
import { navigateTo } from '@app/utils/browser-navigation';

const T = 'STAFF.OAUTH_CONSENT';

/** The end states of the page: nothing more can be done here; the person starts again from the app. */
type Ended = 'MISSING' | 'EXPIRED' | 'OTHER_SESSION' | 'CLIENT_UNAVAILABLE' | 'RULE_CHANGED' | 'UNAVAILABLE' | 'ERROR';

const ENDED_BY_CODE: Record<string, Ended> = {
    request_expired: 'EXPIRED',
    request_other_session: 'OTHER_SESSION',
    client_unavailable: 'CLIENT_UNAVAILABLE',
    workspace_rule_changed: 'RULE_CHANGED'
};

// a refusal of the decision that the page can show next to the form, so the person can correct it
const NOTICE_BY_CODE: Record<string, string> = {
    workspace_required: 'WORKSPACE_REQUIRED',
    scope_required: 'SCOPE_REQUIRED',
    scope_not_requested: 'SCOPE_NOT_REQUESTED',
    acknowledgement_required: 'ACKNOWLEDGEMENT_REQUIRED',
    workspace_not_allowed: 'WORKSPACE_NOT_ALLOWED',
    scope_not_allowed_by_role: 'SCOPE_NOT_ALLOWED_BY_ROLE',
    sso_required: 'SSO_REQUIRED',
    mfa_required: 'MFA_REQUIRED',
    csrf_invalid: 'CSRF_INVALID'
};

const REASONS = ['admins_only', 'apps_off', 'not_a_member', 'no_scope', 'sso_required', 'mfa_required'];

/** Signed out, or signed in only to answer forms (a respondent-scoped session): sign in, then come back here. */
function signIn(requestId: string) {
    navigateTo(`/login?${new URLSearchParams({ redirect_to: consentPath(requestId) }).toString()}`);
}

const needsSignIn = (error: unknown) => {
    const { status, code } = oauthFailureOf(error);
    return status === 401 || code === 'respondent_session';
};

function endedBy(error: unknown): Ended {
    const { status, code } = oauthFailureOf(error);
    if (code && ENDED_BY_CODE[code]) return ENDED_BY_CODE[code];
    return status === 404 ? 'UNAVAILABLE' : 'ERROR';
}

/**
 * The consent page of the MCP server's OAuth sign-in (docs/mcp-oauth-design.md, "Consent"): which app asks, for which
 * workspace, with which permissions. Nothing is ever sent without a click: a previous connection only gets a short
 * "continue as before" screen. The server checks every rule again; the checkboxes are a convenience.
 */
export default function ConsentView({ requestId }: { requestId: string | null }) {
    const { t } = useTranslation();
    // each load mints a new CSRF token (the latest one counts): not asked again on focus or reconnect
    const { data, error, isLoading, refetch } = useGetConsentRequestQuery(requestId ?? '', { skip: !requestId, refetchOnFocus: false, refetchOnReconnect: false });
    const [decide, { isLoading: deciding }] = useDecideConsentMutation();
    const [ended, setEnded] = useState<Ended | null>(null);
    const [notice, setNotice] = useState<string | null>(null);
    const [leaving, setLeaving] = useState(false);
    const [chooseDifferently, setChooseDifferently] = useState(false);

    const signInNeeded = !!requestId && !!error && needsSignIn(error);
    useEffect(() => {
        if (signInNeeded && requestId) signIn(requestId);
    }, [signInNeeded, requestId]);

    const submit = async (choice: Pick<ConsentDecision, 'approve' | 'workspaceId' | 'scopes' | 'acknowledged'>) => {
        if (!data || deciding || leaving) return;
        setNotice(null);
        const result = await decide({ requestId: data.request_id, csrfToken: data.csrf_token, ...choice });
        if ('data' in result && result.data) {
            if (isFollowableRedirect(result.data.redirect)) {
                setLeaving(true);
                navigateTo(result.data.redirect);
            } else {
                setNotice('GENERIC');
            }
            return;
        }
        const failure = 'error' in result ? result.error : undefined;
        if (needsSignIn(failure)) return signIn(data.request_id);
        const { status, code } = oauthFailureOf(failure);
        if (code && ENDED_BY_CODE[code]) return setEnded(ENDED_BY_CODE[code]);
        if (status === 429) return setNotice('TOO_MANY');
        setNotice((code && NOTICE_BY_CODE[code]) || 'GENERIC');
        // a stale token or a rule that changed: the page asks again (a new token, the workspaces as they are now)
        if (code === 'csrf_invalid' || code === 'workspace_not_allowed' || code === 'scope_not_allowed_by_role') refetch();
    };

    let body: React.ReactNode;
    if (!requestId) body = <EndedState state="MISSING" />;
    else if (ended) body = <EndedState state={ended} />;
    else if (isLoading || signInNeeded) body = <p className="text-sm text-black-700">{t(`${T}.LOADING`)}</p>;
    else if (error || !data) body = <EndedState state={endedBy(error)} onRetry={endedBy(error) === 'ERROR' ? () => refetch() : undefined} />;
    else if (leaving)
        body = (
            <p role="status" className="text-sm text-black-700">
                {t(`${T}.LEAVING`)}
            </p>
        );
    else if (data.reusable && !chooseDifferently) body = <ReuseScreen data={data} busy={deciding} notice={notice} onContinue={submit} onChooseDifferently={() => setChooseDifferently(true)} />;
    else body = <ConsentForm data={data} busy={deciding} notice={notice} onSubmit={submit} />;

    return (
        <div className="min-h-screen w-full bg-canvas">
            <div className="mx-auto flex min-h-screen w-full max-w-[560px] flex-col px-4 py-8 sm:px-6 sm:py-12">
                <div className="mb-8">
                    <BetterCollectedLogo className="h-[19px] w-auto" />
                </div>
                <main className={`${PAGE_CARD} flex flex-col gap-6`}>{body}</main>
            </div>
        </div>
    );
}

function EndedState({ state, onRetry }: { state: Ended; onRetry?: () => void }) {
    const { t } = useTranslation();
    return (
        <div role="alert" className="flex flex-col gap-2">
            <h1 className="text-xl font-semibold text-black-900">{t(`${T}.ENDED.${state}_TITLE`)}</h1>
            <p className="text-sm leading-relaxed text-black-700">{t(`${T}.ENDED.${state}_BODY`)}</p>
            {state !== 'UNAVAILABLE' && <p className="text-sm font-medium text-black-800">{t(`${T}.ENDED.START_AGAIN`)}</p>}
            {onRetry && (
                <div>
                    <Button type="button" variant="v2Button" onClick={onRetry}>
                        {t(`${T}.ENDED.RETRY`)}
                    </Button>
                </div>
            )}
        </div>
    );
}

const clientName = (data: ConsentRequest, t: (key: string) => string) => data.client.name?.trim() || t(`${T}.UNNAMED_CLIENT`);

/** Who asks: the name the app gave, where the browser goes back to, and whether that name is tied to a domain. */
function ClientHeader({ data, title }: { data: ConsentRequest; title: string }) {
    const { t } = useTranslation();
    const host = data.client.redirect_host;
    return (
        <header className="flex flex-col gap-2">
            <h1 className="text-xl font-semibold break-words text-black-900">{title}</h1>
            <div className="flex flex-wrap items-center gap-2">
                {data.client.verified ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#F0FAF5] px-2 py-0.5 text-xs font-medium text-[#1F6B4A]">
                        <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" />
                        {t(`${T}.VERIFIED`, { host })}
                    </span>
                ) : (
                    <span className="inline-flex items-center gap-1 rounded-full bg-[#FDF8EF] px-2 py-0.5 text-xs font-medium text-[#8A5A12]">
                        <TriangleAlert className="h-3.5 w-3.5" aria-hidden="true" />
                        {t(`${T}.UNVERIFIED`)}
                    </span>
                )}
            </div>
            <p className="text-sm leading-relaxed text-black-700">{t(`${T}.REDIRECT_HOST`, { host })}</p>
            {!data.client.verified && <p className="text-xs leading-relaxed text-black-700">{t(`${T}.UNVERIFIED_HINT`, { host })}</p>}
        </header>
    );
}

function Notice({ notice }: { notice: string | null }) {
    const { t } = useTranslation();
    if (!notice) return null;
    return (
        <p role="alert" className="rounded-lg border border-[#F0D9B5] bg-[#FDF8EF] px-3 py-2 text-sm text-black-800">
            {t(`${T}.NOTICE.${notice}`)}
        </p>
    );
}

const ackKey = (scope: string) => (scope === 'responses:read' ? 'ACK_RESPONSES' : scope === 'deletion_requests:read' ? 'ACK_DELETIONS' : 'ACK_OTHER');

const scopeLabel = (scope: string, t: (key: string) => string) => {
    const key = scopeLabelKey(scope);
    return key ? t(key) : scope;
};

/** "Continue as before": the client already has a connection this request fits. One click approves it again. */
function ReuseScreen({
    data,
    busy,
    notice,
    onContinue,
    onChooseDifferently
}: {
    data: ConsentRequest;
    busy: boolean;
    notice: string | null;
    onContinue: (choice: Pick<ConsentDecision, 'approve' | 'workspaceId' | 'scopes' | 'acknowledged'>) => void;
    onChooseDifferently: () => void;
}) {
    const { t } = useTranslation();
    const reusable = data.reusable!;
    const client = clientName(data, t);
    const workspace = data.workspaces.find((w) => w.id === reusable.workspace_id);
    const scopes = orderScopes(reusable.scopes);
    const acknowledged = scopes.filter((scope) => data.acknowledge_scopes.includes(scope));
    return (
        <>
            <ClientHeader data={data} title={t(`${T}.REUSE_TITLE`, { client })} />
            <p className="text-sm leading-relaxed text-black-800">{t(`${T}.REUSE_BODY`, { client, workspace: workspaceName(workspace, t) })}</p>
            <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-black-800">
                {scopes.map((scope) => (
                    <li key={scope}>{scopeLabel(scope, t)}</li>
                ))}
            </ul>
            {acknowledged.map((scope) => (
                <p key={scope} className="text-xs leading-relaxed text-black-700">
                    {t(`${T}.${ackKey(scope)}`, { client })}
                </p>
            ))}
            <Notice notice={notice} />
            <div className="flex flex-wrap gap-3">
                <Button type="button" variant="primary" isLoading={busy} disabled={busy} onClick={() => onContinue({ approve: true, workspaceId: reusable.workspace_id, scopes, acknowledged })}>
                    {t(`${T}.CONTINUE`)}
                </Button>
                <Button type="button" variant="v2Button" disabled={busy} onClick={onChooseDifferently}>
                    {t(`${T}.CHOOSE_DIFFERENTLY`)}
                </Button>
            </div>
        </>
    );
}

const workspaceName = (workspace: ConsentWorkspace | undefined, t: (key: string) => string) => workspace?.title?.trim() || workspace?.handle || t(`${T}.UNTITLED_WORKSPACE`);

/** The first choice: the one workspace that can be picked, else none (the person picks; a wrong default is easy to miss). */
function initialWorkspace(data: ConsentRequest): ConsentWorkspace | undefined {
    const eligible = data.workspaces.filter((w) => w.may_connect);
    return eligible.length === 1 ? eligible[0] : undefined;
}

function ConsentForm({ data, busy, notice, onSubmit }: { data: ConsentRequest; busy: boolean; notice: string | null; onSubmit: (choice: Pick<ConsentDecision, 'approve' | 'workspaceId' | 'scopes' | 'acknowledged'>) => void }) {
    const { t } = useTranslation();
    const client = clientName(data, t);
    const [selectedId, setSelectedId] = useState<string | null>(() => initialWorkspace(data)?.id ?? null);
    const [checked, setChecked] = useState<string[]>(() => initialWorkspace(data)?.scopes ?? []);
    const [acks, setAcks] = useState<string[]>([]);
    // the workspaces as the server last answered: a choice that can no longer be made is not kept
    const selected = data.workspaces.find((w) => w.id === selectedId && w.may_connect);
    const offered = selected ? orderScopes(selected.scopes) : [];
    const chosen = checked.filter((scope) => offered.includes(scope));
    const needsAck = chosen.filter((scope) => data.acknowledge_scopes.includes(scope));
    const canApprove = !!selected && chosen.some((scope) => scope !== OFFLINE_SCOPE) && needsAck.every((scope) => acks.includes(scope)) && !busy;

    const pick = (workspace: ConsentWorkspace) => {
        setSelectedId(workspace.id);
        // every requested scope the workspace allows starts ticked; acknowledgements always start unticked
        setChecked(workspace.scopes);
        setAcks([]);
    };
    const toggle = (list: string[], scope: string) => (list.includes(scope) ? list.filter((s) => s !== scope) : [...list, scope]);

    return (
        <>
            <ClientHeader data={data} title={t(`${T}.TITLE`, { client })} />

            <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-semibold text-black-900">{t(`${T}.WORKSPACE_LEGEND`)}</legend>
                {data.workspaces.length === 0 && <p className="text-sm text-black-700">{t(`${T}.NO_WORKSPACES`)}</p>}
                {data.workspaces.map((workspace) => (
                    <WorkspaceRow key={workspace.id} workspace={workspace} requestId={data.request_id} checked={workspace.id === selected?.id} disabled={busy} onPick={() => pick(workspace)} />
                ))}
            </fieldset>

            <fieldset className="flex flex-col gap-2">
                <legend className="mb-1 text-sm font-semibold text-black-900">{t(`${T}.SCOPES_LEGEND`, { client })}</legend>
                {!selected ? (
                    <p className="text-sm text-black-700">{t(`${T}.CHOOSE_WORKSPACE_FIRST`)}</p>
                ) : (
                    offered.map((scope) => (
                        <label key={scope} className="flex cursor-pointer items-start gap-2.5">
                            <input type="checkbox" className="mt-0.5 h-4 w-4" checked={chosen.includes(scope)} disabled={busy} onChange={() => setChecked((current) => toggle(current, scope))} />
                            <span className="flex flex-col">
                                <span className="text-sm font-medium text-black-800">{scopeLabel(scope, t)}</span>
                                {scopeHintKey(scope) && <span className="text-xs text-black-700">{t(scopeHintKey(scope)!)}</span>}
                            </span>
                        </label>
                    ))
                )}
            </fieldset>

            {needsAck.length > 0 && (
                <fieldset className="flex flex-col gap-2 rounded-md border border-[#F0D9B5] bg-[#FDF8EF] p-3">
                    <legend className="px-1 text-sm font-semibold text-black-900">{t(`${T}.ACK_TITLE`)}</legend>
                    {needsAck.map((scope) => (
                        <label key={scope} className="flex cursor-pointer items-start gap-2 text-sm text-black-800">
                            <input type="checkbox" className="mt-0.5 h-4 w-4" checked={acks.includes(scope)} disabled={busy} onChange={() => setAcks((current) => toggle(current, scope))} />
                            <span>{t(`${T}.${ackKey(scope)}`, { client })}</span>
                        </label>
                    ))}
                </fieldset>
            )}

            <Notice notice={notice} />

            <div className="flex flex-wrap gap-3">
                <Button type="button" variant="primary" isLoading={busy} disabled={!canApprove} onClick={() => selected && onSubmit({ approve: true, workspaceId: selected.id, scopes: chosen, acknowledged: needsAck })}>
                    {t(`${T}.APPROVE`)}
                </Button>
                <Button type="button" variant="v2Button" disabled={busy} onClick={() => onSubmit({ approve: false, scopes: [], acknowledged: [] })}>
                    {t(`${T}.DENY`)}
                </Button>
            </div>
        </>
    );
}

function WorkspaceRow({ workspace, requestId, checked, disabled, onPick }: { workspace: ConsentWorkspace; requestId: string; checked: boolean; disabled: boolean; onPick: () => void }) {
    const { t } = useTranslation();
    const reason = workspace.may_connect ? null : REASONS.includes(workspace.reason ?? '') ? workspace.reason!.toUpperCase() : 'OTHER';
    // a second factor promotes this same session, so its page can bring the person back to this request
    const mfaLink = workspace.reason === 'mfa_required' && workspace.handle ? `/${encodeURIComponent(workspace.handle)}/security/verify?${new URLSearchParams({ next: consentPath(requestId) }).toString()}` : null;
    return (
        <div className={`flex flex-col gap-1 rounded-lg border px-3 py-2.5 ${checked ? 'border-app-primary' : 'border-app-edge'} ${workspace.may_connect ? '' : 'bg-black-50'}`}>
            <label className={`flex items-start gap-2.5 ${workspace.may_connect ? 'cursor-pointer' : 'cursor-not-allowed'}`}>
                <input type="radio" name="workspace" className="mt-0.5 h-4 w-4" checked={checked} disabled={!workspace.may_connect || disabled} onChange={onPick} />
                <span className="flex min-w-0 flex-col">
                    <span className={`text-sm font-medium break-words ${workspace.may_connect ? 'text-black-900' : 'text-black-600'}`}>{workspaceName(workspace, t)}</span>
                    {reason && <span className="text-xs text-black-700">{t(`${T}.REASON.${reason}`)}</span>}
                    {workspace.may_connect && workspace.connected_scopes && <span className="text-xs text-black-700">{t(`${T}.ALREADY_CONNECTED`)}</span>}
                </span>
            </label>
            {mfaLink && (
                <Link href={mfaLink} className="pl-6 text-xs font-medium text-app-primary-deep underline">
                    {t(`${T}.MFA_ACTION`)}
                </Link>
            )}
            {workspace.reason === 'sso_required' && (
                <Link href={selectWorkspaceUrl(SSO_REQUIRED_NOTICE)} className="pl-6 text-xs font-medium text-app-primary-deep underline">
                    {t(`${T}.SSO_ACTION`)}
                </Link>
            )}
        </div>
    );
}
