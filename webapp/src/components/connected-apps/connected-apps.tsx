'use client';

import React, { useMemo, useState } from 'react';

import { useTranslation } from 'react-i18next';

import { useIntlLocale } from '@app/lib/hooks/use-intl-locale';
import { useWorkspacePermissions } from '@app/lib/hooks/use-workspace-permissions';
import { AI_APPS_RULES, AiAppsRule, clientHost, orderScopes, ruleRevokes, scopeLabelKey } from '@app/lib/mcp-oauth';
import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import { useToast } from '@app/shadcn/components/ui/use-toast';
import { useAppSelector } from '@app/store/hooks';
import {
    OAuthGrant,
    oauthFailureOf,
    useGetAiAppsRuleQuery,
    useGetMyOAuthGrantsQuery,
    useGetWorkspaceOAuthGrantsQuery,
    useRevokeMyOAuthGrantMutation,
    useRevokeWorkspaceOAuthGrantMutation,
    useSetAiAppsRuleMutation
} from '@app/store/workspaces/mcp-oauth-api';
import { useGetWorkspaceMembersQuery } from '@app/store/workspaces/members-n-invitations-api';
import { selectWorkspace } from '@app/store/workspaces/slice';

const T = 'STAFF.CONNECTED_APPS';

const isOff = (error: unknown) => oauthFailureOf(error).status === 404;

/**
 * "Connected AI apps" on the MCP page (docs/mcp-oauth-design.md, "Consent"): for everyone, their own connections in
 * this workspace; for admins (`security.manage`), every connection of the workspace and who may connect apps. All of
 * it is hidden while the server's MCP_OAUTH_ENABLED is off (its routes answer 404), and until the server answered.
 */
export default function ConnectedApps() {
    const { t } = useTranslation();
    const workspace = useAppSelector(selectWorkspace);
    const workspaceId: string | undefined = workspace?.id;
    const { can } = useWorkspacePermissions();
    const isAdmin = can(WorkspacePermission.SECURITY_MANAGE);

    const mine = useGetMyOAuthGrantsQuery(undefined, { skip: !workspaceId });
    const rule = useGetAiAppsRuleQuery(workspaceId ?? '', { skip: !workspaceId || !isAdmin });
    const all = useGetWorkspaceOAuthGrantsQuery(workspaceId ?? '', { skip: !workspaceId || !isAdmin });

    if (!workspaceId || !mine.data || isOff(mine.error) || (isAdmin && isOff(rule.error))) return null;

    const myHere = mine.data.filter((grant) => grant.workspace_id === workspaceId);
    return (
        <section aria-labelledby="connected-apps-title" className="flex flex-col gap-6">
            <div className="flex flex-col gap-1.5">
                <h2 id="connected-apps-title" className="text-sm font-semibold text-black-900">
                    {t(`${T}.TITLE`)}
                </h2>
                <p className="max-w-[62ch] text-xs leading-relaxed text-black-600">{t(`${T}.INTRO`)}</p>
            </div>
            {isAdmin && rule.data && <RuleSetting workspaceId={workspaceId} rule={rule.data.ai_apps} />}
            {isAdmin && all.data && <WorkspaceConnections workspaceId={workspaceId} grants={all.data} />}
            <GrantList title={t(`${T}.MINE_TITLE`)} grants={myHere} scope="mine" workspaceId={workspaceId} />
        </section>
    );
}

/** Whether the signed-in person has AI apps connected in this workspace (asked only when `ask`; false while OAuth is off). */
export function useHasConnectedApps(ask: boolean): boolean {
    const workspace = useAppSelector(selectWorkspace);
    const workspaceId: string | undefined = workspace?.id;
    const { data } = useGetMyOAuthGrantsQuery(undefined, { skip: !ask || !workspaceId });
    return !!data && data.some((grant) => grant.workspace_id === workspaceId);
}

function RuleSetting({ workspaceId, rule }: { workspaceId: string; rule: AiAppsRule }) {
    const { t } = useTranslation();
    const { toast } = useToast();
    const [setRule, { isLoading }] = useSetAiAppsRuleMutation();

    const choose = async (next: AiAppsRule) => {
        if (next === rule || isLoading) return;
        if (ruleRevokes(rule, next) && !window.confirm(t(`${T}.RULE_CONFIRM`))) return;
        const result: any = await setRule({ workspaceId, aiApps: next });
        toast(result.error ? { description: t(`${T}.RULE_FAILED`), variant: 'destructive' } : { description: t(`${T}.RULE_SAVED`) });
    };

    return (
        <fieldset className="flex flex-col gap-2">
            <legend className="mb-1 text-sm font-semibold text-black-900">{t(`${T}.RULE_TITLE`)}</legend>
            <p className="max-w-[62ch] text-xs leading-relaxed text-black-600">{t(`${T}.RULE_HELP`)}</p>
            <div className="flex flex-col gap-1.5">
                {AI_APPS_RULES.map((choice) => (
                    <label key={choice} className="flex cursor-pointer items-center gap-2.5 text-[13px] text-black-800">
                        <input type="radio" name="ai-apps-rule" className="h-4 w-4" checked={rule === choice} disabled={isLoading} onChange={() => choose(choice)} />
                        <span>{t(`${T}.RULE.${choice.toUpperCase()}`)}</span>
                    </label>
                ))}
            </div>
        </fieldset>
    );
}

function WorkspaceConnections({ workspaceId, grants }: { workspaceId: string; grants: OAuthGrant[] }) {
    const { t } = useTranslation();
    const { can } = useWorkspacePermissions();
    // the members list the members page reads, when this person may read it; else a connection says "a member"
    const { data: members } = useGetWorkspaceMembersQuery({ workspaceId }, { skip: grants.length === 0 || !can(WorkspacePermission.MEMBERS_MANAGE) });
    const names = useMemo(() => new Map((members ?? []).map((member) => [member.id, `${member.firstName ?? ''} ${member.lastName ?? ''}`.trim()])), [members]);
    const memberName = (userId?: string) => (userId && names.get(userId)) || t(`${T}.A_MEMBER`);
    return <GrantList title={t(`${T}.WORKSPACE_TITLE`)} grants={grants} scope="workspace" workspaceId={workspaceId} memberName={memberName} />;
}

/** An app by the name it gave, with the host of its client id when that ties it to a domain. */
function useClientLabel() {
    const { t } = useTranslation();
    return (grant: Pick<OAuthGrant, 'client_id' | 'client_name'>) => grant.client_name?.trim() || clientHost(grant.client_id) || t(`${T}.UNNAMED_CLIENT`);
}

function GrantList({ title, grants, scope, workspaceId, memberName }: { title: string; grants: OAuthGrant[]; scope: 'mine' | 'workspace'; workspaceId: string; memberName?: (userId?: string) => string }) {
    const { t } = useTranslation();
    const locale = useIntlLocale();
    const { toast } = useToast();
    const label = useClientLabel();
    const [revokeMine] = useRevokeMyOAuthGrantMutation();
    const [revokeInWorkspace] = useRevokeWorkspaceOAuthGrantMutation();
    const [revoking, setRevoking] = useState<string | null>(null);

    const revoke = async (grant: OAuthGrant) => {
        const client = label(grant);
        if (!window.confirm(t(`${T}.REVOKE_CONFIRM`, { client }))) return;
        setRevoking(grant.id);
        const result: any = scope === 'mine' ? await revokeMine(grant.id) : await revokeInWorkspace({ workspaceId, grantId: grant.id });
        setRevoking(null);
        toast(result.error ? { description: t(`${T}.REVOKE_FAILED`), variant: 'destructive' } : { description: t(`${T}.REVOKED_TOAST`, { client }) });
    };
    const date = (value?: string | null) => (value ? new Date(value).toLocaleDateString(locale) : '');

    return (
        <div className="flex flex-col gap-3">
            <h3 className="text-sm font-semibold text-black-900">{title}</h3>
            {grants.length === 0 ? (
                <p className="rounded-md border border-dashed border-app-edge-strong px-3 py-4 text-center text-xs text-black-600">{t(`${T}.NONE`)}</p>
            ) : (
                <ul className="flex flex-col gap-2">
                    {grants.map((grant) => {
                        const client = label(grant);
                        const host = clientHost(grant.client_id);
                        return (
                            <li key={grant.id} className="flex items-start justify-between gap-3 rounded-md border border-app-edge px-3.5 py-3">
                                <div className="flex min-w-0 flex-col gap-1">
                                    <div className="flex flex-wrap items-center gap-2">
                                        <span className="truncate text-[13px] font-medium text-black-900">{client}</span>
                                        {host && host !== client && <span className="text-xs text-black-600">{host}</span>}
                                    </div>
                                    {memberName && <span className="text-xs text-black-700">{t(`${T}.BY`, { member: memberName(grant.user_id) })}</span>}
                                    <div className="flex flex-wrap items-center gap-1.5">
                                        {orderScopes(grant.scopes).map((s) => (
                                            <span key={s} className="rounded bg-app-wash px-1.5 py-0.5 text-[10.5px] text-black-600">
                                                {scopeLabelKey(s) ? t(scopeLabelKey(s)!) : s}
                                            </span>
                                        ))}
                                    </div>
                                    <span className="text-[10.5px] text-black-600">
                                        {grant.connected_at ? t(`${T}.CONNECTED_ON`, { date: date(grant.connected_at) }) : ''}
                                        {grant.connected_at ? ' · ' : ''}
                                        {grant.last_used_at ? t(`${T}.LAST_USED`, { date: date(grant.last_used_at) }) : t(`${T}.NEVER_USED`)}
                                    </span>
                                </div>
                                <button
                                    type="button"
                                    aria-label={t(`${T}.REVOKE_LABEL`, { client })}
                                    disabled={revoking === grant.id}
                                    onClick={() => revoke(grant)}
                                    className="min-h-11 min-w-11 shrink-0 rounded px-2 py-1 text-xs text-black-600 transition-colors hover:bg-[#FBEFEF] hover:text-[#C43D3D] sm:min-h-0 sm:min-w-0"
                                >
                                    {t(`${T}.REVOKE`)}
                                </button>
                            </li>
                        );
                    })}
                </ul>
            )}
        </div>
    );
}
