/**
 * The MCP server's OAuth discovery documents at the well-known addresses that
 * clients derive from its URL (docs/mcp-oauth-design.md, "Where the metadata is
 * served"). Only /api/v1/* reaches the backend, so next.config.js rewrites
 *
 *   /.well-known/oauth-protected-resource/api/v1/mcp      (RFC 9728 §3.1)
 *   /.well-known/oauth-authorization-server/api/v1/oauth  (RFC 8414 §3.1)
 *   /.well-known/openid-configuration/api/v1/oauth        (tried by some clients)
 *
 * here, and this relays the backend's document. Nothing of the request is
 * passed on (no cookie, no header): the documents are public and the same for
 * everyone. While OAuth sign-in is off the backend answers 404, and so does this.
 */
import { NextResponse } from 'next/server';

import environments from '@app/configs/environments';

export const dynamic = 'force-dynamic';

const BACKEND_PATHS: Record<string, string> = {
    // the resource without the trailing slash: Next.js sends …/mcp/ to …/mcp
    'protected-resource': '/.well-known/oauth-protected-resource?form=bare',
    'authorization-server': '/oauth/.well-known/oauth-authorization-server'
};

const TIMEOUT_MS = 5000;

export async function GET(_request: Request, { params }: { params: Promise<{ document: string }> }) {
    const { document } = await params;
    const path = Object.hasOwn(BACKEND_PATHS, document) ? BACKEND_PATHS[document] : null;
    const backend = environments.INTERNAL_DOCKER_API_ENDPOINT_HOST;
    if (!path || !backend) return NextResponse.json({ error: 'not_found' }, { status: 404 });
    try {
        const response = await fetch(`${backend.replace(/\/$/, '')}${path}`, {
            cache: 'no-store',
            redirect: 'error',
            signal: AbortSignal.timeout(TIMEOUT_MS)
        });
        if (response.status === 404) return NextResponse.json({ error: 'not_found' }, { status: 404 });
        if (!response.ok) return NextResponse.json({ error: 'unavailable' }, { status: 502 });
        return NextResponse.json(await response.json(), { headers: { 'Cache-Control': 'public, max-age=300' } });
    } catch (error) {
        console.error('OAuth metadata relay failed:', error instanceof Error ? error.name : 'unknown error');
        return NextResponse.json({ error: 'unavailable' }, { status: 502 });
    }
}
