import { configureStore } from '@reduxjs/toolkit';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { workspacesApi } from '@app/store/workspaces/api';
import { webhooksApi } from '@app/store/workspaces/webhooks-api';

// The real slice against a stubbed fetch: the calls of the workspace's webhook destinations, and that a change to one
// refreshes the forms' webhooks (which show its name and host), and the other way around (it lists the forms that use it).
const calls: Array<{ url: string; method: string; body: any }> = [];
const tail = (url: string) => {
    const path = new URL(url, 'http://localhost').pathname;
    return path.split('/api/v1')[1] ?? path;
};

beforeEach(() => {
    calls.length = 0;
    vi.stubGlobal(
        'fetch',
        vi.fn(async (request: Request) => {
            const text = await request.clone().text();
            calls.push({ url: tail(request.url), method: request.method, body: text ? JSON.parse(text) : undefined });
            if (request.method === 'DELETE') return new Response(null, { status: 204 });
            return new Response(JSON.stringify(request.method === 'GET' && !request.url.includes('destinations/') ? [] : { id: 'd1' }), { status: 200, headers: { 'content-type': 'application/json' } });
        })
    );
});
afterEach(() => vi.unstubAllGlobals());

const makeStore = () => configureStore({ reducer: { [workspacesApi.reducerPath]: workspacesApi.reducer }, middleware: (getDefault) => getDefault().concat(workspacesApi.middleware) });
const { endpoints } = webhooksApi;
const shared = { workspaceId: 'w1', destinationId: 'd1' };
const hook = { workspaceId: 'w1', formId: 'f1', webhookId: 'h1' };

describe('webhook destinations', () => {
    it('are read and changed under their workspace, with a secret only in a body', async () => {
        const store = makeStore();
        const body = { name: 'CRM', url: 'https://crm.example.com/in', secret: 'my-own-signing-secret-0001' };
        await store.dispatch(endpoints.getWebhookDestinations.initiate('w1'));
        await store.dispatch(endpoints.getWebhookDestination.initiate(shared));
        await store.dispatch(endpoints.createWebhookDestination.initiate({ workspaceId: 'w1', body }));
        await store.dispatch(endpoints.updateWebhookDestination.initiate({ ...shared, body: { name: 'CRM 2' } }));
        await store.dispatch(endpoints.rotateWebhookDestinationSecret.initiate(shared));
        await store.dispatch(endpoints.stopOldWebhookDestinationSecrets.initiate(shared));
        await store.dispatch(endpoints.deleteWebhookDestination.initiate(shared));
        await store.dispatch(endpoints.stopOldWebhookSecrets.initiate(hook));
        const base = '/workspaces/w1/webhooks/destinations';
        const seen = calls.filter((call, index) => call.method !== 'GET' || index < 2);
        expect(seen.map((call) => `${call.method} ${call.url}`)).toEqual([
            `GET ${base}`,
            `GET ${base}/d1`,
            `POST ${base}`,
            `PATCH ${base}/d1`,
            `POST ${base}/d1/rotate-secret`,
            `POST ${base}/d1/stop-old-secrets`,
            `DELETE ${base}/d1`,
            'POST /workspaces/w1/forms/f1/webhooks/h1/stop-old-secrets'
        ]);
        expect(seen[2].body).toEqual(body);
        expect(seen[3].body).toEqual({ name: 'CRM 2' });
        expect(calls.every((call) => !call.url.includes('secret-0001'))).toBe(true);
    });

    it('keeps an id one path segment, whatever the page holds', async () => {
        await makeStore().dispatch(endpoints.getWebhookDestination.initiate({ workspaceId: 'w1', destinationId: '../../x' }));
        expect(calls[0].url).toBe('/workspaces/w1/webhooks/destinations/..%2F..%2Fx');
    });

    it.each([
        ['a new address', () => endpoints.updateWebhookDestination.initiate({ ...shared, body: { url: 'https://new.example.com/in' } })],
        ['a rotated secret', () => endpoints.rotateWebhookDestinationSecret.initiate(shared)],
        ['a webhook that starts to use one', () => endpoints.updateWebhook.initiate({ ...hook, body: { destinationId: 'd1' } })],
        ['a deleted webhook', () => endpoints.deleteWebhook.initiate(hook)]
    ])('refresh with the webhooks of the forms after %s', async (_name, change) => {
        const store = makeStore();
        await store.dispatch(endpoints.getWebhooks.initiate({ workspaceId: 'w1', formId: 'f1' }));
        await store.dispatch(endpoints.getWebhookDestinations.initiate('w1'));
        calls.length = 0;
        await store.dispatch(change() as any);
        await vi.waitFor(() =>
            expect(
                calls
                    .filter((call) => call.method === 'GET')
                    .map((call) => call.url)
                    .sort()
            ).toEqual(['/workspaces/w1/forms/f1/webhooks', '/workspaces/w1/webhooks/destinations'])
        );
    });
});
