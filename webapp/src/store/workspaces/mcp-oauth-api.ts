import type { AiAppsRule } from '@app/lib/mcp-oauth';
import { pathSegment, workspacesApi } from '@app/store/workspaces/api';

// The consent page and "Connected apps" of the MCP server's OAuth sign-in (backend
// controllers/mcp_oauth_consent_router.py, docs/mcp-oauth-design.md). Every route answers 404 while the server's
// MCP_OAUTH_ENABLED is off: the pages then show nothing of it. Answers are snake_case (plain JSON), bodies camelCase.

/** Why a workspace cannot be chosen on the consent page. */
export type ConsentRefusal = 'admins_only' | 'apps_off' | 'not_a_member' | 'no_scope' | 'sso_required' | 'mfa_required';

export interface ConsentWorkspace {
    id: string;
    title?: string | null;
    handle?: string | null;
    may_connect: boolean;
    reason?: ConsentRefusal | string | null;
    /** the scopes this person may give in this workspace, of those requested */
    scopes: string[];
    /** the scopes of a live connection of this client here, if any */
    connected_scopes?: string[] | null;
}

/** `GET /oauth/requests/{id}`: what the consent page shows, with a fresh CSRF token for its decision. */
export interface ConsentRequest {
    request_id: string;
    csrf_token: string;
    expires_at: string;
    client: { client_id: string; name?: string | null; redirect_host: string; verified: boolean };
    requested_scopes: string[];
    /** the scopes that need their own acknowledgement (`responses:read`, `deletion_requests:read`) */
    acknowledge_scopes: string[];
    workspaces: ConsentWorkspace[];
    /** an earlier connection this request fits: the "continue as before" screen */
    reusable?: { workspace_id: string; scopes: string[] } | null;
}

export interface ConsentDecision {
    requestId: string;
    csrfToken: string;
    approve: boolean;
    workspaceId?: string;
    scopes: string[];
    acknowledged: string[];
}

/** A live connection of an AI app: the person's own (with the workspace's title) or a workspace's (with the member). */
export interface OAuthGrant {
    id: string;
    client_id: string;
    client_name?: string | null;
    workspace_id: string;
    workspace_title?: string | null;
    user_id?: string;
    scopes: string[];
    connected_at?: string | null;
    last_used_at?: string | null;
    expires_at: string;
}

const OAUTH_GRANTS_TAG = 'OAUTH_GRANTS_TAG';
const AI_APPS_RULE_TAG = 'AI_APPS_RULE_TAG';

export const mcpOAuthApi = workspacesApi.enhanceEndpoints({ addTagTypes: [OAUTH_GRANTS_TAG, AI_APPS_RULE_TAG] }).injectEndpoints({
    endpoints: (builder) => ({
        getConsentRequest: builder.query<ConsentRequest, string>({
            query: (requestId) => ({ url: `/oauth/requests/${pathSegment(requestId)}`, method: 'GET' })
        }),
        decideConsent: builder.mutation<{ redirect: string }, ConsentDecision>({
            query: (body) => ({ url: '/oauth/authorize/decision', method: 'POST', body })
        }),
        getMyOAuthGrants: builder.query<OAuthGrant[], void>({
            query: () => ({ url: '/oauth/grants', method: 'GET' }),
            providesTags: [OAUTH_GRANTS_TAG]
        }),
        revokeMyOAuthGrant: builder.mutation<void, string>({
            query: (grantId) => ({ url: `/oauth/grants/${pathSegment(grantId)}`, method: 'DELETE' }),
            invalidatesTags: [OAUTH_GRANTS_TAG]
        }),
        getWorkspaceOAuthGrants: builder.query<OAuthGrant[], string>({
            query: (workspaceId) => ({ url: `/workspaces/${pathSegment(workspaceId)}/oauth/grants`, method: 'GET' }),
            providesTags: [OAUTH_GRANTS_TAG]
        }),
        revokeWorkspaceOAuthGrant: builder.mutation<void, { workspaceId: string; grantId: string }>({
            query: ({ workspaceId, grantId }) => ({ url: `/workspaces/${pathSegment(workspaceId)}/oauth/grants/${pathSegment(grantId)}`, method: 'DELETE' }),
            invalidatesTags: [OAUTH_GRANTS_TAG]
        }),
        getAiAppsRule: builder.query<{ ai_apps: AiAppsRule }, string>({
            query: (workspaceId) => ({ url: `/workspaces/${pathSegment(workspaceId)}/security/ai-apps`, method: 'GET' }),
            providesTags: [AI_APPS_RULE_TAG]
        }),
        // a stricter rule revokes the connections it no longer allows: both lists are asked again
        setAiAppsRule: builder.mutation<{ ai_apps: AiAppsRule }, { workspaceId: string; aiApps: AiAppsRule }>({
            query: ({ workspaceId, aiApps }) => ({ url: `/workspaces/${pathSegment(workspaceId)}/security/ai-apps`, method: 'PUT', body: { aiApps } }),
            invalidatesTags: [AI_APPS_RULE_TAG, OAUTH_GRANTS_TAG]
        })
    })
});

export const { useGetConsentRequestQuery, useDecideConsentMutation, useGetMyOAuthGrantsQuery, useRevokeMyOAuthGrantMutation, useGetWorkspaceOAuthGrantsQuery, useRevokeWorkspaceOAuthGrantMutation, useGetAiAppsRuleQuery, useSetAiAppsRuleMutation } =
    mcpOAuthApi;

/** The HTTP status and `code` of a refusal in an RTK Query error. Never throws. */
export function oauthFailureOf(error: unknown): { status?: number; code?: string } {
    const failure = error as { status?: unknown; data?: { code?: unknown } } | undefined;
    return {
        status: typeof failure?.status === 'number' ? failure.status : undefined,
        code: failure?.data && typeof failure.data === 'object' && typeof failure.data.code === 'string' ? failure.data.code : undefined
    };
}
