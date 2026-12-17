import { dashboardOrigin } from '@app/lib/google-oauth-popup';
import { isSameSitePath } from '@app/utils/same-site-path';

/**
 * Where the sign-in page sends someone once they signed in.
 *
 * Reloading the sign-in page lets its server side send a signed-in person on,
 * but only where that server sees the session cookie. The cookie belongs to the
 * API's host: without a cookie domain (`API_DOMAIN`), as on the hosted service,
 * the form host's server never sees it, so the reload showed the form host's
 * sign-in page again to someone who had just signed in. Elsewhere than on the
 * dashboard host the browser therefore goes on by itself, to a page whose
 * server does see the session:
 *
 * - a respondent (`?type=responder`, a portal's "Verify email") back to the
 *   page the sign-in started from (`redirect_to`, a path of this site only);
 * - anyone else on the form host to the dashboard's sign-in page, which sends
 *   a signed-in person to their workspace (or to `redirect_to`, when they may
 *   open it).
 *
 * The dashboard host, and any case not named above, reloads as before.
 */

export interface SignInPage {
    /** `location.host` and `location.origin` of the sign-in page */
    host: string;
    origin: string;
    /** the running app's public config (`window.PUBLIC_CONFIG`) */
    dashboardDomain?: string | null;
    formDomain?: string | null;
    httpScheme?: string | null;
    /** `?type=responder` */
    responder: boolean;
    /** `?redirect_to=` as given; only a path of this site is ever followed */
    redirectTo?: string | null;
}

export type AfterSignIn = { navigate: string } | { reload: true };

export function afterSignIn(page: SignInPage): AfterSignIn {
    const { host, origin, dashboardDomain, formDomain, httpScheme, responder, redirectTo } = page;
    if (!host || host === dashboardDomain) return { reload: true };
    const target = isSameSitePath(redirectTo, origin) ? redirectTo : undefined;
    if (responder && target) return { navigate: target };
    if (host === formDomain) {
        const dashboard = dashboardSignInUrl(httpScheme, dashboardDomain, target);
        if (dashboard) return { navigate: dashboard };
    }
    return { reload: true };
}

/**
 * The dashboard's sign-in page as an absolute address (`basePath`: the deploy
 * base path, as in proxy.ts), with `redirect_to` when given; null without a
 * usable dashboard address.
 */
export function dashboardSignInUrl(scheme?: string | null, domain?: string | null, redirectTo?: string | null, basePath = ''): string | null {
    const origin = dashboardOrigin(scheme, domain);
    if (!origin) return null;
    const url = new URL(`${origin}${basePath}/login`);
    if (redirectTo) url.searchParams.set('redirect_to', redirectTo);
    return url.toString();
}

/** next.config.js's basePath (BASE_DEPLOY_PATH): "" or "/prefix". Server side only, as in proxy.ts. */
export function deployBasePath(): string {
    const base = (process.env.BASE_DEPLOY_PATH || '').trim().replace(/\/+$/, '');
    return base && base.startsWith('/') ? base : '';
}
