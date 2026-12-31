import React from 'react';

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { Provider as ReduxProvider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@app/shared/hocs/i18n-provider';
import { store } from '@app/store/store';
import { webhooksApi } from '@app/store/workspaces/webhooks-api';

import DestinationsSection from './destinations-section';
import { WebhooksSettings } from './webhooks-section';

// The webhooks screens on the real store and the real requests, with only `fetch` stubbed: what a mocked hook cannot show.
// Which answers stay in the store, and what a form does while its request, or a repeated read, is under way.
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

const crm = { id: 'd1', name: 'CRM', host: 'crm.example.com', forms: [], secretSetAt: '2026-12-01T09:00:00Z' };
const hook = { id: 'w1', host: 'hooks.example.org', enabled: true, fields: [], hasSecret: true, secretSetAt: '2026-12-01T09:00:00Z' };
const DESTINATIONS = '/webhooks/destinations';
const HOOKS = '/forms/f1/webhooks';
const SECRET = 'whsec_made_for_this_test_0001';
const OWN = 'my-own-signing-secret-0001';

type Answer = { status?: number; body?: unknown };
const UNREADABLE: Answer = { status: 409, body: { code: 'url_unreadable' } };
/** "METHOD path" (after the workspace) -> what the server answers; a promise holds the answer back. */
let answers: Record<string, () => Answer | Promise<Answer>>;
const seen: { key: string; body: any }[] = [];
const asked = (key: string) => seen.filter((request) => request.key === key);

/** An answer that is under way until it is given. */
const held = () => {
    let give!: (answer: Answer) => void;
    const answer = new Promise<Answer>((resolve) => (give = resolve));
    return { answer, give: (given: Answer) => act(async () => give(given)) };
};

beforeEach(() => {
    seen.length = 0;
    answers = {
        [`GET ${DESTINATIONS}`]: () => ({ body: [crm] }),
        [`GET ${HOOKS}`]: () => ({ body: [hook] }),
        [`GET ${HOOKS}/variables`]: () => ({ body: [{ source: 'name', label: 'Full name', type: 'short_text', supported: true }] })
    };
    vi.stubGlobal(
        'fetch',
        vi.fn(async (request: Request) => {
            const key = `${request.method} ${new URL(request.url).pathname.split('/workspaces/ws1')[1]}`;
            const text = await request.clone().text();
            seen.push({ key, body: text ? JSON.parse(text) : undefined });
            const { status = 200, body = { items: [], total: 0 } } = (await answers[key]?.()) ?? {};
            return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
        })
    );
});
afterEach(() => {
    act(() => void store.dispatch(webhooksApi.util.resetApiState()));
});

const show = (page: React.ReactElement) => render(<ReduxProvider store={store}>{page}</ReduxProvider>);
const button = (name: string) => screen.findByRole('button', { name });
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const backInTheWindow = () => act(async () => void window.dispatchEvent(new Event('focus')));

describe('a secret that was generated', () => {
    const pages = [
        ['a destination', <DestinationsSection key="d" />, `POST ${DESTINATIONS}/d1/rotate-secret`, 'Rotate the secret of CRM', 'dialog'],
        ["a form's webhook", <WebhooksSettings key="w" workspaceId="ws1" formId="f1" headless />, `POST ${HOOKS}/w1/rotate-secret`, 'Rotate the secret of the webhook for hooks.example.org', 'alertdialog']
    ] as const;

    // the first one of a visit is the one that stayed behind
    it.each(pages)('is in its notice and nowhere in the store (%s)', async (_of, page, request, rotate, dialog) => {
        answers[request] = () => ({ body: { ...crm, ...hook, secret: SECRET } });
        show(page);
        fireEvent.click(await button(rotate));
        fireEvent.click(within(screen.getByRole(dialog)).getByRole('button', { name: 'Rotate secret' }));
        expect(await screen.findByLabelText('Signing secret')).toHaveValue(SECRET);
        expect(JSON.stringify(store.getState())).not.toContain(SECRET);
    });
});

describe('an answer that takes a while', () => {
    const escape = () => fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });

    it('ends in the question it belongs to, which stays open until then', async () => {
        const deleting = held();
        answers[`DELETE ${DESTINATIONS}/d1`] = () => deleting.answer;
        show(<DestinationsSection />);
        fireEvent.click(await button('Delete CRM'));
        const dialog = screen.getByRole('dialog', { name: 'Delete CRM?' });
        fireEvent.click(within(dialog).getByRole('button', { name: 'Delete' }));
        await waitFor(() => expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled());
        escape();
        within(dialog)
            .getAllByRole('button', { name: 'Close' })
            .forEach((cross) => fireEvent.click(cross));
        expect(screen.getByRole('dialog', { name: 'Delete CRM?' })).toBeInTheDocument();
        await deleting.give({ status: 500 });
        expect(await within(dialog).findByRole('alert')).toHaveTextContent('That did not work. Try again.');
        escape();
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    });

    it('ends in the form that was saved', async () => {
        const saving = held();
        answers[`POST ${DESTINATIONS}`] = () => saving.answer;
        show(<DestinationsSection />);
        fireEvent.click(await button('Add destination'));
        type('Name', 'ERP');
        type('Address to send to', 'https://erp.example.com/in');
        fireEvent.click(screen.getByRole('button', { name: 'Save' }));
        await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toBeDisabled());
        escape();
        expect(screen.getByLabelText('Name')).toHaveValue('ERP');
        await saving.give({ status: 409, body: { code: 'name_taken' } });
        expect(await screen.findByText('Another destination already has this name.')).toBeInTheDocument();
        expect(screen.getByLabelText('Name')).toHaveValue('ERP');
    });

    it('ends in the form of the webhook that was saved: another one is not opened until then', async () => {
        const saving = held();
        answers[`GET ${HOOKS}`] = () => ({ body: [hook, { ...hook, id: 'w2', host: 'other.example.org' }] });
        answers[`GET ${HOOKS}/w1/detail`] = () => ({ body: { ...hook, url: 'https://hooks.example.org/in' } });
        answers[`PATCH ${HOOKS}/w1`] = () => saving.answer;
        show(<WebhooksSettings workspaceId="ws1" formId="f1" headless />);
        fireEvent.click(await button('Edit the webhook for hooks.example.org'));
        await screen.findByTestId('webhook-editor');
        type('Address to send to', 'https://new.example.org/in');
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(asked(`PATCH ${HOOKS}/w1`)).toHaveLength(1));
        const others = [screen.getByTestId('webhook-add'), screen.getByRole('button', { name: 'Edit the webhook for other.example.org' })];
        others.forEach((other) => expect(other).toBeDisabled());
        await saving.give({ status: 422, body: { code: 'unreachable' } });
        expect(await screen.findByText(/That address does not resolve/)).toBeInTheDocument();
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://new.example.org/in');
        others.forEach((other) => expect(other).toBeEnabled());
    });
});

describe('a form that repairs an address the server cannot read', () => {
    const forms = [
        ['a destination', <DestinationsSection key="d" />, 'Edit CRM', 'Save', `GET ${DESTINATIONS}/d1`, `PATCH ${DESTINATIONS}/d1`, 'The address of this destination could not be read.', crm],
        [
            "a form's webhook",
            <WebhooksSettings key="w" workspaceId="ws1" formId="f1" headless />,
            'Edit the webhook for hooks.example.org',
            'Save changes',
            `GET ${HOOKS}/w1/detail`,
            `PATCH ${HOOKS}/w1`,
            'The address of this webhook could not be read.',
            hook
        ]
    ] as const;

    it.each(forms)('keeps what was typed, and shows the refusal, while the read is repeated (%s)', async (_of, page, edit, save, read, change, unreadable, item) => {
        answers[read] = () => UNREADABLE;
        answers[change] = () => ({ status: 422, body: { code: 'unreachable' } });
        show(page);
        fireEvent.click(await button(edit));
        expect(screen.getByText('Loading webhooks…')).toBeInTheDocument();
        expect(await screen.findByText(new RegExp(unreadable))).toBeInTheDocument();
        type('Address to send to', 'https://new.example.org/in');
        fireEvent.click(screen.getByRole('button', { name: 'Enter another secret' }));
        type('Signing secret (optional)', OWN);
        const nothingIsLost = () => {
            expect(screen.queryByText('Loading webhooks…')).not.toBeInTheDocument();
            expect(screen.getByLabelText('Address to send to')).toHaveValue('https://new.example.org/in');
            expect(screen.getByLabelText('Signing secret (optional)')).toHaveValue(OWN);
            expect(screen.getByText(new RegExp(unreadable))).toBeInTheDocument();
        };

        // a refused save makes the page read again
        let again = held();
        answers[read] = () => again.answer;
        fireEvent.click(screen.getByRole('button', { name: save }));
        expect(await screen.findByText(/That address does not resolve/)).toBeInTheDocument();
        await waitFor(() => expect(asked(read)).toHaveLength(2));
        nothingIsLost();
        await again.give(UNREADABLE);
        nothingIsLost();
        expect(screen.getByLabelText('Address to send to')).toHaveAttribute('aria-invalid', 'true');

        // and so does coming back from the window the address was copied from
        again = held();
        await backInTheWindow();
        await waitFor(() => expect(asked(read)).toHaveLength(3));
        nothingIsLost();
        // read after all: what was typed is still what counts
        await again.give({ body: { ...item, url: 'https://old.example.org/in' } });
        await waitFor(() => expect(screen.queryByText(new RegExp(unreadable))).not.toBeInTheDocument());
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://new.example.org/in');
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveValue(OWN);
    });

    it.each(forms)('takes over an address that can be read after all, and does not send it as a change (%s)', async (_of, page, edit, save, read, change, unreadable, item) => {
        answers[read] = () => UNREADABLE;
        answers[change] = () => ({ body: item });
        show(page);
        fireEvent.click(await button(edit));
        await screen.findByText(new RegExp(unreadable));
        answers[read] = () => ({ body: { ...item, url: 'https://old.example.org/in' } });
        await backInTheWindow();
        await waitFor(() => expect(screen.getByLabelText('Address to send to')).toHaveValue('https://old.example.org/in'));
        fireEvent.click(screen.getByRole('button', { name: 'Enter another secret' }));
        type('Signing secret (optional)', OWN);
        fireEvent.click(screen.getByRole('button', { name: save }));
        await waitFor(() => expect(asked(change)).toHaveLength(1));
        expect(asked(change)[0].body.secret).toBe(OWN);
        expect('url' in asked(change)[0].body).toBe(false);
    });
});

it('a form for a webhook stays open when the list behind it cannot be read again', async () => {
    show(<WebhooksSettings workspaceId="ws1" formId="f1" headless />);
    fireEvent.click(await screen.findByTestId('webhook-add'));
    type('Address to send to', 'https://new.example.org/in');
    answers[`GET ${HOOKS}`] = () => ({ status: 500 });
    await backInTheWindow();
    expect(await screen.findByRole('alert')).toHaveTextContent('The webhooks could not be loaded.');
    expect(screen.getByLabelText('Address to send to')).toHaveValue('https://new.example.org/in');
});
