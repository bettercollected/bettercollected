import { cookies, headers } from 'next/headers';
import { redirect, unstable_rethrow } from 'next/navigation';

import environments from '@app/configs/environments';
import { isConsentPath } from '@app/lib/mcp-oauth';
import { getWorkspaceSelection } from '@app/lib/server/api';
import { afterSignInUrl, dashboardSignInUrl, deployBasePath } from '@app/lib/sign-in-destination';
import { SELECT_WORKSPACE_PATH, postSignInDestination } from '@app/lib/workspace-selection';
import { SERVER_PATH_ORIGIN, isSameSitePath } from '@app/utils/same-site-path';

import LoginView from '../_components/login-view';

const first = (value?: string | string[]) => (Array.isArray(value) ? value[0] : value);

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ redirect_to?: string | string[]; type?: string | string[]; workspace_id?: string }> }) {
    const headerList = await headers();
    const host = headerList.get('x-forwarded-host') || headerList.get('host') || '';

    const cookieStore = await cookies();
    const authCookie = cookieStore.get('Authorization');
    const refreshCookie = cookieStore.get('RefreshToken');
    const cookieHeader = `${authCookie ? `Authorization=${authCookie.value};` : ''}${refreshCookie ? `RefreshToken=${refreshCookie.value};` : ''}`;

    // where the sign-in started: a path of this app only, never an address elsewhere
    const { redirect_to, type } = await searchParams;
    const requested = first(redirect_to);
    const target = isSameSitePath(requested, SERVER_PATH_ORIGIN) ? requested : undefined;
    // a portal's "Verify email": the creators' dashboard is no place for this session
    const responder = first(type) === 'responder';
    const basePath = deployBasePath();

    try {
        const userStatus = await fetch(`${environments.INTERNAL_DOCKER_API_ENDPOINT_HOST}/auth/status`, {
            method: 'GET',
            headers: {
                cookie: cookieHeader
            },
            cache: 'no-store'
        });

        if (userStatus.ok) {
            if (host === environments.DASHBOARD_DOMAIN) {
                // The server says which workspaces this user may open and
                // whether the page the sign-in started from is one of them.
                const selection = await getWorkspaceSelection(target);
                // an AI app's consent page (MCP OAuth sign-in) names no workspace: back there, unless the session
                // can open no workspace at all (a respondent-scoped one), which the consent page would send here again
                if (target && isConsentPath(target) && selection && selection.workspaces.length > 0) return redirect(target);
                return redirect(selection ? postSignInDestination(selection) : SELECT_WORKSPACE_PATH);
            }
            if (target) redirect(target);
            // The form host has no page of its own for someone signed in: the
            // dashboard's sign-in page sends a creator to their workspace.
            // Elsewhere (a custom domain), and for a respondent, the sign-in
            // form stays, as it always has.
            const dashboard = host === environments.FORM_DOMAIN && !responder ? dashboardSignInUrl(environments.HTTP_SCHEME, environments.DASHBOARD_DOMAIN, undefined, basePath) : null;
            if (dashboard) redirect(dashboard);
        }
    } catch (e) {
        // redirect() and notFound() work by throwing: never take them for a failed check
        unstable_rethrow(e);
        console.error('Error during server-side auth check:', e);
    }

    // Once signed in, the code form goes here instead of reloading this page, whose
    // server may not see the session (lib/sign-in-destination).
    const next = afterSignInUrl({
        host,
        dashboardDomain: environments.DASHBOARD_DOMAIN,
        formDomain: environments.FORM_DOMAIN,
        httpScheme: environments.HTTP_SCHEME,
        basePath,
        responder,
        redirectTo: target
    });
    return <LoginView afterSignInUrl={next ?? undefined} />;
}
