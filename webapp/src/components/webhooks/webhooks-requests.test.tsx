import React from 'react';

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { Provider as ReduxProvider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@app/shared/hocs/i18n-provider';
import { store } from '@app/store/store';
import { webhooksApi } from '@app/store/workspaces/webhooks-api';

import { WebhooksSettings } from './webhooks-section';

// The webhooks screens on the real store and the real requests, with only `fetch` stubbed: what a mocked hook cannot show.
// Which answers stay in the store.
vi.stubGlobal(
    'ResizeObserver',
    class {
        observe() {}
        unobserve() {}
        disconnect() {}
    }
);
vi.mock('@app/shadcn/components/ui/use-toast', () => ({ useToast: () => ({ toast: vi.fn() }) }));
vi.mock('@app/store/workspaces/slice', async (importOriginal) => {
    const actual: any = await importOriginal();
    return { ...actual, selectWorkspace: () => ({ id: 'ws1', workspaceName: 'acme' }) };
});

const hook = { id: 'w1', host: 'hooks.example.org', enabled: true, fields: [], hasSecret: true, secretSetAt: '2026-12-01T09:00:00Z' };
const HOOKS = '/forms/f1/webhooks';
const SECRET = 'whsec_made_for_this_test_0001';

type Answer = { status?: number; body?: unknown };
/** "METHOD path" (after the workspace) -> what the server answers. */
let answers: Record<string, () => Answer>;

beforeEach(() => {
    answers = {
        [`GET ${HOOKS}`]: () => ({ body: [hook] }),
        [`GET ${HOOKS}/variables`]: () => ({ body: [{ source: 'name', label: 'Full name', type: 'short_text', supported: true }] })
    };
    vi.stubGlobal(
        'fetch',
        vi.fn(async (request: Request) => {
            const key = `${request.method} ${new URL(request.url).pathname.split('/workspaces/ws1')[1]}`;
            const { status = 200, body = { items: [], total: 0 } } = answers[key]?.() ?? {};
            return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
        })
    );
});
afterEach(() => {
    act(() => void store.dispatch(webhooksApi.util.resetApiState()));
});

const show = (page: React.ReactElement) => render(<ReduxProvider store={store}>{page}</ReduxProvider>);
const button = (name: string) => screen.findByRole('button', { name });

describe('a secret that was generated', () => {
    // the first one of a visit is the one that stayed behind
    it('is in its notice and nowhere in the store', async () => {
        answers[`POST ${HOOKS}/w1/rotate-secret`] = () => ({ body: { ...hook, secret: SECRET } });
        show(<WebhooksSettings workspaceId="ws1" formId="f1" headless />);
        fireEvent.click(await button('Rotate the secret of the webhook for hooks.example.org'));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Rotate secret' }));
        expect(await screen.findByLabelText('Signing secret')).toHaveValue(SECRET);
        expect(JSON.stringify(store.getState())).not.toContain(SECRET);
    });
});
