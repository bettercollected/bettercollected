// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';

const { GET } = await import('./route');

describe('OpenAI apps domain verification', () => {
    afterEach(() => vi.unstubAllEnvs());

    it('serves the token as plain text, exactly, and uncached', async () => {
        vi.stubEnv('OPENAI_APPS_CHALLENGE', 'abc123_DEF-456');

        const response = await GET();

        expect(response.status).toBe(200);
        expect(await response.text()).toBe('abc123_DEF-456');
        expect(response.headers.get('content-type')).toBe('text/plain; charset=utf-8');
        expect(response.headers.get('cache-control')).toBe('no-store');
        expect(response.headers.get('x-content-type-options')).toBe('nosniff');
    });

    it('drops the whitespace an env file leaves around the token', async () => {
        vi.stubEnv('OPENAI_APPS_CHALLENGE', '  abc123\n');

        expect(await (await GET()).text()).toBe('abc123');
    });

    it('is missing while unset, as on a self-hosted instance', async () => {
        vi.stubEnv('OPENAI_APPS_CHALLENGE', '');

        const response = await GET();

        expect(response.status).toBe(404);
        expect(await response.text()).toBe('Not Found');
    });

    it.each(['<script>alert(1)</script>', 'two\nlines', 'a b', 'x'.repeat(513)])('never serves a value that is not a token: %j', async (value) => {
        vi.stubEnv('OPENAI_APPS_CHALLENGE', value);

        expect((await GET()).status).toBe(404);
    });
});
