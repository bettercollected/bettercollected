// @vitest-environment node
import { createRequire } from 'node:module';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@app/configs/environments', () => ({ default: { INTERNAL_DOCKER_API_ENDPOINT_HOST: 'http://backend:8000/api/v1/' } }));

const { GET } = await import('./route');

const call = (document: string) => GET(new Request(`http://localhost/api/oauth-metadata/${document}`), { params: Promise.resolve({ document }) });

describe('OAuth metadata relay', () => {
    const fetchMock = vi.fn();
    beforeEach(() => {
        fetchMock.mockReset();
        vi.stubGlobal('fetch', fetchMock);
    });
    afterEach(() => vi.unstubAllGlobals());

    it('relays the protected resource metadata for the address without the slash', async () => {
        fetchMock.mockResolvedValue(Response.json({ resource: 'https://h/api/v1/mcp' }));

        const response = await call('protected-resource');

        expect(response.status).toBe(200);
        expect(await response.json()).toEqual({ resource: 'https://h/api/v1/mcp' });
        expect(fetchMock.mock.calls[0][0]).toBe('http://backend:8000/api/v1/.well-known/oauth-protected-resource?form=bare');
        expect(response.headers.get('cache-control')).toBe('public, max-age=300');
    });

    it('relays the authorization server metadata, passing nothing of the request on', async () => {
        fetchMock.mockResolvedValue(Response.json({ issuer: 'https://h/api/v1/oauth' }));

        await call('authorization-server');

        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('http://backend:8000/api/v1/oauth/.well-known/oauth-authorization-server');
        expect(init.headers).toBeUndefined();
        expect(init.redirect).toBe('error');
    });

    it('answers 404 for another document, and while the backend says 404 (sign-in off)', async () => {
        expect((await call('constructor')).status).toBe(404);
        expect(fetchMock).not.toHaveBeenCalled();
        fetchMock.mockResolvedValue(new Response('{}', { status: 404 }));
        expect((await call('authorization-server')).status).toBe(404);
    });

    it('answers 502 when the backend cannot be reached', async () => {
        fetchMock.mockRejectedValue(new TypeError('fetch failed'));
        expect((await call('protected-resource')).status).toBe(502);
    });

    it('is reached from the well-known addresses', async () => {
        const config = createRequire(__filename)('../../../../../next.config.js');
        const rewrites = await config.rewrites();
        expect(rewrites).toEqual(
            expect.arrayContaining([
                { source: '/.well-known/oauth-protected-resource/api/v1/mcp', destination: '/api/oauth-metadata/protected-resource' },
                { source: '/.well-known/oauth-authorization-server/api/v1/oauth', destination: '/api/oauth-metadata/authorization-server' },
                { source: '/.well-known/openid-configuration/api/v1/oauth', destination: '/api/oauth-metadata/authorization-server' }
            ])
        );
    });
});
