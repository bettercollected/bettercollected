import { cookies, headers } from 'next/headers';
import { redirect, unstable_rethrow } from 'next/navigation';

import environments from '@app/configs/environments';
import { isConsentPath } from '@app/lib/mcp-oauth';
import { getWorkspaceSelection } from '@app/lib/server/api';
import { dashboardSignInUrl, deployBasePath } from '@app/lib/sign-in-destination';
import { SELECT_WORKSPACE_PATH, postSignInDestination } from '@app/lib/workspace-selection';
import { SERVER_PATH_ORIGIN, isSameSitePath } from '@app/utils/same-site-path';

import LoginView from '../_components/login-view';

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ redirect_to?: string | string[]; type?: string; workspace_id?: string }> }) {
    const headerList = await headers();
    const host = headerList.get('x-forwarded-host') || headerList.get('host') || '';

    const cookieStore = await cookies();
    const authCookie = cookieStore.get('Authorization');
    const refreshCookie = cookieStore.get('RefreshToken');
    const cookieHeader = `${authCookie ? `Authorization=${authCookie.value};` : ''}${refreshCookie ? `RefreshToken=${refreshCookie.value};` : ''}`;

    // where the sign-in started: a path of this app only, never an address elsewhere
    const { redirect_to } = await searchParams;
    const requested = Array.isArray(redirect_to) ? redirect_to[0] : redirect_to;
    const target = isSameSitePath(requested, SERVER_PATH_ORIGIN) ? requested : undefined;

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
            // dashboard's sign-in page sends them to their workspace. Elsewhere
            // (a custom domain) the sign-in form stays, as it always has.
            const dashboard = host === environments.FORM_DOMAIN ? dashboardSignInUrl(environments.HTTP_SCHEME, environments.DASHBOARD_DOMAIN, undefined, deployBasePath()) : null;
            if (dashboard) redirect(dashboard);
        }
    } catch (e) {
        // redirect() and notFound() work by throwing: never take them for a failed check
        unstable_rethrow(e);
        console.error('Error during server-side auth check:', e);
    }

    return <LoginView onSignInPage />;
}
