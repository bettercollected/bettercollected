import { dashboardOrigin } from '@app/lib/google-oauth-popup';
import { safeNextPath } from '@app/utils/mfa';
import { SERVER_PATH_ORIGIN, isSameSitePath } from '@app/utils/same-site-path';

/**
 * Where the sign-in page sends someone once they signed in. The sign-in page's
 * server decides (login/page.tsx) and hands the address to the code form,
 * which goes there instead of reloading.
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
 *   page the sign-in started from (`redirect_to`, a path of this site only).
 *   Without one it reloads: the dashboard is the creators', and a session
 *   scoped to respondents opens no workspace there;
 * - anyone else on the form host to the dashboard's sign-in page, which sends
 *   a signed-in person to their workspace (or to `redirect_to`, when they may
 *   open it).
 *
 * The dashboard host, and any case not named above, reloads as before (null).
 *
 * Both addresses keep the deploy base path. `redirect_to` is a path of the app
 * without it, like every sign-in target (proxy.ts): the server's `redirect()`
 * adds it, a browser navigation does not.
 */

export interface SignInPage {
    /** the host the sign-in page was asked for (`X-Forwarded-Host`, else `Host`, as in proxy.ts) */
    host: string;
    /** the app's configured addresses (environments) */
    dashboardDomain?: string | null;
    formDomain?: string | null;
    httpScheme?: string | null;
    /** the deploy base path, `deployBasePath()`: "" or "/prefix" */
    basePath?: string;
    /** `?type=responder` */
    responder: boolean;
    /** `?redirect_to=` as given; only a path of this site is ever followed */
    redirectTo?: string | null;
}

/** The address the sign-in page goes to once someone signed in, or null to reload it. */
export function afterSignInUrl(page: SignInPage): string | null {
    const { host, dashboardDomain, formDomain, httpScheme, basePath = '', responder, redirectTo } = page;
    if (!host || host === dashboardDomain) return null;
    const target = isSameSitePath(redirectTo, SERVER_PATH_ORIGIN) ? redirectTo : undefined;
    if (responder) {
        // with the base path in front, still a path of this site (never "//host/..."), also once its
        // percent-encoding is read ("/%2F%2Fhost"), as the second sign-in step checks its `next` (utils/mfa)
        return target ? (safeNextPath(`${basePath}${target}`, SERVER_PATH_ORIGIN) ?? null) : null;
    }
    if (host === formDomain) return dashboardSignInUrl(httpScheme, dashboardDomain, target, basePath);
    return null;
}

/**
 * The dashboard's sign-in page as an absolute address (`basePath`: the deploy
 * base path, as in proxy.ts), with `redirect_to` when given; null without a
 * usable dashboard address.
 */
export function dashboardSignInUrl(scheme?: string | null, domain?: string | null, redirectTo?: string | null, basePath = ''): string | null {
    const origin = dashboardOrigin(scheme, domain);
    if (!origin) return null;
    let url: URL;
    try {
        url = new URL(`${origin}${basePath}/login`);
    } catch {
        return null;
    }
    // a base path never moves the address off the dashboard ("@other.host", "app")
    if (url.origin !== origin) return null;
    if (redirectTo) url.searchParams.set('redirect_to', redirectTo);
    return url.toString();
}

/** next.config.js's basePath (BASE_DEPLOY_PATH): "" or "/prefix". Server side only, as in proxy.ts. */
export function deployBasePath(): string {
    const base = (process.env.BASE_DEPLOY_PATH || '').trim().replace(/\/+$/, '');
    return base && base.startsWith('/') ? base : '';
}
