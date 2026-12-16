import { Metadata } from 'next';
import { redirect } from 'next/navigation';

import ConsentView from '@app/components/oauth-consent/consent-view';
import { consentPath, consentRequestId } from '@app/lib/mcp-oauth';
import { getUser } from '@app/lib/server/api';

export const metadata: Metadata = {
    title: 'Connect an app',
    robots: 'noindex, nofollow'
};

/**
 * The consent page of the MCP server's OAuth sign-in (docs/mcp-oauth-design.md, "Consent"): the backend's
 * `/authorize` sends the browser here with `?request=<id>`. Never framed (src/proxy.ts sends
 * `frame-ancestors 'none'` for this path). Signed out: the sign-in page, which brings the person back.
 */
export default async function OAuthAuthorizePage({ searchParams }: { searchParams: Promise<{ request?: string | string[] }> }) {
    const { request } = await searchParams;
    const requestId = consentRequestId(request);
    const user = await getUser();
    if (!user) {
        redirect(requestId ? `/login?${new URLSearchParams({ redirect_to: consentPath(requestId) }).toString()}` : '/login');
    }
    return <ConsentView requestId={requestId} />;
}
