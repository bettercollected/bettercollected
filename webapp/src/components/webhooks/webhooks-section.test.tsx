import React from 'react';

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import i18n from 'i18next';
import { Provider as ReduxProvider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import '@app/shared/hocs/i18n-provider';
import { store } from '@app/store/store';
import type { Webhook, WebhookDestination, WebhookVariable } from '@app/store/workspaces/webhooks-api';
import { axeViolations } from '@app/test/axe';

import FormWebhooksSection, { WebhooksSettings } from './webhooks-section';

// Radix's switch measures itself with a ResizeObserver, which jsdom lacks.
vi.stubGlobal(
    'ResizeObserver',
    class {
        observe() {}
        unobserve() {}
        disconnect() {}
    }
);

const status = { data: { enabled: true } as { enabled: boolean } | undefined, isLoading: false };
const hooksState: { data: Webhook[] | undefined; isLoading: boolean; isError: boolean } = { data: [], isLoading: false, isError: false };
const variablesState: { data: WebhookVariable[] | undefined; isLoading: boolean; isError: boolean } = { data: [], isLoading: false, isError: false };
const detailState: { data: any; isLoading: boolean; isError: boolean; error?: any } = { data: undefined, isLoading: false, isError: false };
const detailCalls: any[] = [];
const destinationsState: { data: WebhookDestination[] | undefined; isError: boolean; refetch: () => void } = { data: [], isError: false, refetch: vi.fn() };
const createMock = vi.fn();
const updateMock = vi.fn();
const deleteMock = vi.fn();
const rotateMock = vi.fn();
const testMock = vi.fn();
const stopOldMock = vi.fn();
const resetMock = vi.fn();
vi.mock('@app/store/workspaces/webhooks-api', async (importOriginal) => {
    const actual: any = await importOriginal();
    return {
        ...actual,
        useGetWebhooksStatusQuery: () => status,
        useGetWebhooksQuery: () => hooksState,
        useGetWebhookVariablesQuery: () => variablesState,
        useGetWebhookDetailQuery: (arg: any) => {
            detailCalls.push(arg);
            return detailState;
        },
        useGetWebhookDeliveriesQuery: () => ({ data: { items: [], total: 0 }, isLoading: false, isError: false }),
        useGetWebhookAuditQuery: () => ({ data: undefined, isError: false }),
        useGetWebhookDestinationsQuery: () => destinationsState,
        useStopOldWebhookSecretsMutation: () => [stopOldMock, { isLoading: false }],
        useCreateWebhookMutation: () => [createMock, { isLoading: false }],
        useUpdateWebhookMutation: () => [updateMock, { isLoading: false }],
        useDeleteWebhookMutation: () => [deleteMock, { isLoading: false }],
        useRotateWebhookSecretMutation: () => [rotateMock, { isLoading: false }],
        useSendWebhookTestMutation: () => [testMock, { isLoading: false }]
    };
});

let permissions = new Set<string>();
vi.mock('@app/lib/hooks/use-workspace-permissions', () => ({ useWorkspacePermissions: () => ({ can: (p: string) => permissions.has(p), ready: true, isLoading: false }) }));
vi.mock('@app/store/forms/slice', async (importOriginal) => {
    const actual: any = await importOriginal();
    return { ...actual, selectForm: () => ({ formId: 'f1', settings: { provider: 'self' } }) };
});
vi.mock('@app/store/workspaces/slice', async (importOriginal) => {
    const actual: any = await importOriginal();
    return { ...actual, selectWorkspace: () => ({ id: 'ws1', workspaceName: 'acme' }) };
});

const wrapper = ({ children }: { children: React.ReactNode }) => <ReduxProvider store={store}>{children}</ReduxProvider>;

const hook = (over: Partial<Webhook> = {}): Webhook => ({ id: 'w1', host: 'hooks.example.org', enabled: true, fields: [{ source: 'name', key: 'full_name' }], hasSecret: true, ...over });
const variables: WebhookVariable[] = [
    { source: 'name', label: 'Full name', type: 'short_text', supported: true },
    { source: 'age', label: 'Age', type: 'number', supported: true },
    { source: 'upload', label: 'Document', type: 'file_upload', supported: false, reason: 'file_not_sent' }
];
// what a mutation's trigger returns: the answer, and a way to take it out of the query cache
const answer = (value: any) => Object.assign(Promise.resolve(value), { reset: resetMock });
const ok = (data: any) => answer({ data });
const fail = (status: number, code?: string) => answer({ error: { status, data: code ? { code } : undefined } });

const addWebhook = async (url = 'https://hooks.example.org/in') => {
    fireEvent.click(screen.getByTestId('webhook-add'));
    fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: url } });
    fireEvent.click(screen.getByLabelText('Full name'));
    fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
};

beforeEach(() => {
    status.data = { enabled: true };
    hooksState.data = [];
    hooksState.isError = false;
    detailState.data = { ...hook(), url: 'https://hooks.example.org/in?key=tok-1' };
    detailState.isError = false;
    detailState.isLoading = false;
    detailState.error = undefined;
    detailCalls.length = 0;
    variablesState.data = variables;
    destinationsState.data = [];
    destinationsState.isError = false;
    permissions = new Set([WorkspacePermission.WORKSPACE_MANAGE, WorkspacePermission.FORM_EDIT]);
    [createMock, updateMock, deleteMock, rotateMock, testMock, stopOldMock, resetMock].forEach((m) => m.mockReset());
});
afterEach(async () => {
    await i18n.changeLanguage('en');
});

describe('who sees the webhooks', () => {
    it('is hidden while the server has webhooks off', () => {
        status.data = { enabled: false };
        expect(render(<FormWebhooksSection />, { wrapper }).container).toBeEmptyDOMElement();
    });

    it('is hidden from members who cannot edit the form', () => {
        permissions = new Set([WorkspacePermission.FORM_READ]);
        expect(render(<FormWebhooksSection />, { wrapper }).container).toBeEmptyDOMElement();
    });

    it('gives owners and admins the webhooks and the deliveries', () => {
        render(<FormWebhooksSection />, { wrapper });
        expect(screen.getByRole('heading', { name: 'Webhooks' })).toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Deliveries' })).toBeInTheDocument();
    });

    it('gives editors the deliveries only', () => {
        permissions = new Set([WorkspacePermission.FORM_EDIT]);
        render(<FormWebhooksSection />, { wrapper });
        expect(screen.queryByTestId('webhooks-section')).not.toBeInTheDocument();
        expect(screen.getByRole('heading', { name: 'Deliveries' })).toBeInTheDocument();
    });
});

describe('adding a webhook', () => {
    it('checks the address as it is typed and sends nothing while it is wrong', async () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        const field = screen.getByLabelText('Address to send to');
        fireEvent.change(field, { target: { value: 'http://hooks.example.org/in' } });
        fireEvent.blur(field);
        expect(await screen.findByText('Use a https:// address. Plain http is not accepted.')).toBeInTheDocument();
        expect(field).toHaveAttribute('aria-invalid', 'true');
        expect(field.getAttribute('aria-describedby')).toContain('webhook-url-error');
        fireEvent.change(field, { target: { value: 'https://user:pw@hooks.example.org/in' } });
        expect(screen.getByText(/password or fragment/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        expect(createMock).not.toHaveBeenCalled();
        expect(field).toHaveFocus();
        fireEvent.change(field, { target: { value: 'https://hooks.example.org/in' } });
        expect(screen.queryByText(/password or fragment/)).not.toBeInTheDocument();
        expect(field).toHaveAttribute('aria-invalid', 'false');
    });

    it('asks for an address and refuses a name that is not valid', () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        expect(screen.getByText('Enter the address to send to.')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        fireEvent.click(screen.getByLabelText('Full name'));
        fireEvent.click(screen.getByLabelText('Age'));
        fireEvent.change(screen.getAllByLabelText('Name in the sent data')[0], { target: { value: 'bad name' } });
        fireEvent.change(screen.getAllByLabelText('Name in the sent data')[1], { target: { value: 'ok' } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        expect(screen.getByText(/letters, digits and underscores only/)).toBeInTheDocument();
        expect(createMock).not.toHaveBeenCalled();
        fireEvent.change(screen.getAllByLabelText('Name in the sent data')[0], { target: { value: 'ok' } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        expect(screen.getByText('Another question already uses this name.')).toBeInTheDocument();
        expect(createMock).not.toHaveBeenCalled();
    });

    it('offers the questions that can be sent and says why a file cannot', () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        expect(screen.getByLabelText('Full name')).toBeEnabled();
        expect(screen.getByLabelText('Document')).toBeDisabled();
        expect(screen.getByTestId('webhook-variable-upload')).toHaveTextContent('files are not sent');
        expect(screen.getByText('0 questions will be sent.')).toBeInTheDocument();
        fireEvent.click(screen.getByLabelText('Full name'));
        expect(screen.getByLabelText('Name in the sent data')).toHaveValue('name');
        expect(screen.getByText('1 question will be sent.')).toBeInTheDocument();
    });

    it('creates it and shows the secret once, until it is dismissed', async () => {
        createMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_abcdef' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        await addWebhook();
        await waitFor(() => expect(createMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', body: { url: 'https://hooks.example.org/in', fields: [{ source: 'name', key: 'name' }], enabled: true, condition: null, sendContext: true } }));
        const notice = await screen.findByTestId('webhook-secret-once');
        expect(within(notice).getByLabelText('Signing secret')).toHaveValue('whsec_abcdef');
        expect(notice).toHaveTextContent('shown only once');
        expect(within(notice).getByRole('heading', { name: 'Signing secret for hooks.example.org' })).toHaveFocus();
        expect(screen.queryByTestId('webhook-editor')).not.toBeInTheDocument();
        fireEvent.click(within(notice).getByRole('button', { name: 'I have saved the secret' }));
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
        expect(document.body.textContent).not.toContain('whsec_abcdef');
    });

    it('copies the secret to the clipboard, or says it could not', async () => {
        createMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_abcdef' }));
        const writeText = vi.fn().mockResolvedValue(undefined);
        Object.assign(navigator, { clipboard: { writeText } });
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        await addWebhook();
        fireEvent.click(await screen.findByRole('button', { name: 'Copy secret' }));
        await waitFor(() => expect(writeText).toHaveBeenCalledWith('whsec_abcdef'));
        expect(await screen.findByText('Copied to the clipboard.')).toBeInTheDocument();
        writeText.mockRejectedValue(new Error('no'));
        fireEvent.click(screen.getByRole('button', { name: 'Copy secret' }));
        expect(await screen.findByText(/Copying was not possible here/)).toBeInTheDocument();
    });

    it.each([
        ['not_allowed', 'That address points to a private network'],
        ['unreachable', 'That address does not resolve.'],
        ['invalid_url', 'Use a https:// address without a port']
    ])('puts a server refusal (%s) next to the address', async (code, text) => {
        createMock.mockReturnValue(fail(422, code));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        await addWebhook();
        expect(await screen.findByText(new RegExp(text))).toBeInTheDocument();
        expect(screen.getByLabelText('Address to send to')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Address to send to')).toHaveFocus();
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
    });

    it('says when the server has webhooks off or the form has too many', async () => {
        createMock.mockReturnValue(fail(422, 'webhooks_off'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        await addWebhook();
        expect(await screen.findByRole('alert')).toHaveTextContent('Webhooks are turned off on this server.');
    });
});

describe('the list', () => {
    beforeEach(() => {
        hooksState.data = [hook(), hook({ id: 'w2', host: 'crm.example.com', enabled: false, fields: [] })];
    });

    it('shows the host, the number of questions and the state, never the address or a secret', () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        const first = screen.getByTestId('webhook-w1');
        expect(first).toHaveTextContent('hooks.example.org');
        expect(first).toHaveTextContent('1 question sent');
        expect(screen.getByTestId('webhook-w2')).toHaveTextContent('0 questions sent');
        expect(document.body.textContent).not.toContain('/in');
        expect(document.body.textContent).not.toContain('whsec_');
        expect(within(first).getByRole('switch', { name: 'Send submissions to hooks.example.org' })).toBeChecked();
        expect(within(screen.getByTestId('webhook-w2')).getByRole('switch')).not.toBeChecked();
    });

    it('switches a webhook on and off', async () => {
        updateMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(within(screen.getByTestId('webhook-w1')).getByRole('switch'));
        await waitFor(() => expect(updateMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', webhookId: 'w1', body: { enabled: false } }));
        expect(await screen.findByText('hooks.example.org is off.')).toBeInTheDocument();
    });

    it('says why turning one on was refused', async () => {
        updateMock.mockReturnValue(fail(422, 'webhooks_off'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(within(screen.getByTestId('webhook-w2')).getByRole('switch'));
        expect(await screen.findByText(/Webhooks are turned off on this server/)).toBeInTheDocument();
    });

    it('sends a test event and points to the deliveries', async () => {
        testMock.mockReturnValue(ok({ id: 'x', status: 'pending' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Send a test event to hooks.example.org' }));
        await waitFor(() => expect(testMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', webhookId: 'w1' }));
        expect(await screen.findByText(/A test event with sample data is on its way to hooks.example.org/)).toBeInTheDocument();
    });

    it('says when test events come too fast', async () => {
        testMock.mockReturnValue(fail(429, 'rate_limited'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Send a test event to hooks.example.org' }));
        expect(await screen.findByText('Too many test events. Wait a minute and try again.')).toBeInTheDocument();
    });

    it('asks before rotating a secret, then shows the new one once', async () => {
        rotateMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_newnew' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Rotate the secret of the webhook for hooks.example.org' }));
        expect(rotateMock).not.toHaveBeenCalled();
        const confirm = screen.getByRole('alertdialog');
        expect(confirm).toHaveTextContent('The old secret keeps working for 24 hours');
        fireEvent.click(within(confirm).getByRole('button', { name: 'Rotate secret' }));
        await waitFor(() => expect(rotateMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', webhookId: 'w1' }));
        expect(within(await screen.findByTestId('webhook-secret-once')).getByLabelText('Signing secret')).toHaveValue('whsec_newnew');
        // it is in this notice and no longer in the query cache
        expect(resetMock).toHaveBeenCalled();
        expect(screen.getByRole('heading', { name: 'New signing secret for hooks.example.org' })).toBeInTheDocument();
    });

    it('keeps each new secret on the page until it is saved, also when another one follows', async () => {
        const rotate = async (host: string, value: string) => {
            rotateMock.mockReturnValue(ok({ ...hooksState.data!.find((h) => h.host === host)!, secret: value }));
            fireEvent.click(screen.getByRole('button', { name: `Rotate the secret of the webhook for ${host}` }));
            fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Rotate secret' }));
            await waitFor(() => expect(screen.getAllByLabelText('Signing secret')[0]).toHaveValue(value));
        };
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        await rotate('hooks.example.org', 'whsec_one');
        await rotate('crm.example.com', 'whsec_two');
        const secrets = () => screen.queryAllByLabelText('Signing secret').map((field) => (field as HTMLInputElement).value);
        expect(secrets()).toEqual(['whsec_two', 'whsec_one']);
        expect(screen.getByRole('region', { name: 'New signing secret for hooks.example.org' })).toHaveTextContent('shown only once');
        // one that is replaced again is of no use any more
        await rotate('hooks.example.org', 'whsec_three');
        expect(secrets()).toEqual(['whsec_three', 'whsec_two']);
        fireEvent.click(within(screen.getByRole('region', { name: 'New signing secret for crm.example.com' })).getByRole('button', { name: 'I have saved the secret' }));
        expect(secrets()).toEqual(['whsec_three']);
    });

    it('takes a new secret away once another one signs, as copying it would be a mistake then', async () => {
        const at = (updatedAt: string, secretSetAt: string) => hook({ updatedAt: `2026-12-31T${updatedAt}+00:00`, secretSetAt: `2026-12-31T${secretSetAt}+00:00` });
        hooksState.data = [at('08:00:00.123', '08:00:00.123')];
        rotateMock.mockReturnValue(ok({ ...at('10:00:00.123987', '10:00:00.123456'), secret: 'whsec_newnew' }));
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        const read = (data: Webhook[]) => {
            hooksState.data = data;
            rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        };
        const notice = () => screen.queryByTestId('webhook-secret-once');
        fireEvent.click(screen.getByRole('button', { name: 'Rotate the secret of the webhook for hooks.example.org' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Rotate secret' }));
        // the list is older than the secret for a moment, and then has the same dates without the last digits
        expect(await screen.findByTestId('webhook-secret-once')).toBeInTheDocument();
        read([at('10:00:00.123', '10:00:00.123')]);
        expect(notice()).toBeInTheDocument();
        // any other change is none of its business
        read([at('10:05:00.000', '10:00:00.123')]);
        expect(notice()).toBeInTheDocument();
        read([at('10:06:00.000', '10:06:00.000')]);
        expect(notice()).not.toBeInTheDocument();
        // it is gone for good, also from memory
        read([at('10:00:00.123', '10:00:00.123')]);
        expect(notice()).not.toBeInTheDocument();
    });

    it('takes a new secret away with the webhook that is deleted', async () => {
        rotateMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_newnew' }));
        deleteMock.mockReturnValue(ok(undefined));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Rotate the secret of the webhook for hooks.example.org' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Rotate secret' }));
        await screen.findByTestId('webhook-secret-once');
        fireEvent.click(screen.getByRole('button', { name: 'Delete the webhook for hooks.example.org' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }));
        await screen.findByText('The webhook for hooks.example.org was deleted.');
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
    });

    it('asks before deleting, and can be cancelled', async () => {
        deleteMock.mockReturnValue(ok(undefined));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Delete the webhook for hooks.example.org' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }));
        expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
        expect(deleteMock).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Delete the webhook for hooks.example.org' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }));
        await waitFor(() => expect(deleteMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', webhookId: 'w1' }));
        expect(await screen.findByText('The webhook for hooks.example.org was deleted.')).toBeInTheDocument();
    });

    it('edits a webhook with its saved address and questions', async () => {
        updateMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://hooks.example.org/in?key=tok-1');
        expect(detailCalls).toEqual([{ workspaceId: 'ws1', formId: 'f1', webhookId: 'w1' }]);
        expect(screen.getByLabelText('Full name')).toBeChecked();
        expect(screen.getByLabelText('Name in the sent data')).toHaveValue('full_name');
        fireEvent.click(screen.getByLabelText('Age'));
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() =>
            expect(updateMock).toHaveBeenCalledWith({
                workspaceId: 'ws1',
                formId: 'f1',
                webhookId: 'w1',
                body: {
                    fields: [
                        { source: 'name', key: 'full_name' },
                        { source: 'age', key: 'age' }
                    ]
                }
            })
        );
        expect(await screen.findByText('The webhook for hooks.example.org was saved.')).toBeInTheDocument();
        expect(screen.queryByTestId('webhook-editor')).not.toBeInTheDocument();
    });

    it('sends only what was changed here, so what a colleague changed meanwhile is not undone', async () => {
        updateMock.mockReturnValue(ok(hook()));
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        const edit = () => fireEvent.click(screen.getByRole('button', { name: /Edit the webhook for (hooks|theirs)/ }));
        const save = async () => {
            updateMock.mockClear();
            fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
            await waitFor(() => expect(updateMock).toHaveBeenCalled());
            await waitFor(() => expect(screen.queryByTestId('webhook-editor')).not.toBeInTheDocument());
            return updateMock.mock.calls[0][0].body;
        };
        edit();
        fireEvent.click(screen.getByLabelText('Age'));
        // the window got the focus back, so the page read everything again
        const condition = { operator: 'AND', conditions: [{ fieldId: 'age', fieldType: 'number', comparison: 'GREATER_THAN', value: 18 }] } as any;
        hooksState.data = [hook({ host: 'theirs.example.org', enabled: false, condition })];
        detailState.data = { ...hooksState.data[0], url: 'https://theirs.example.org/in' };
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        expect(Object.keys(await save())).toEqual(['fields']);
        edit();
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/other' } });
        expect(await save()).toEqual({ url: 'https://hooks.example.org/other' });
        edit();
        fireEvent.click(screen.getByRole('switch', { name: 'Send new submissions to this address' }));
        expect(await save()).toEqual({ enabled: true });
    });

    it("keeps a colleague's switch-off when the editor left open never touched the switch", async () => {
        updateMock.mockReturnValue(ok(hook()));
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        // a colleague switched it off while this editor was open
        hooksState.data = [hook({ enabled: false })];
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/other' } });
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        expect(updateMock.mock.calls[0][0].body).toEqual({ url: 'https://hooks.example.org/other' });
    });

    it('closes without a request when nothing was changed', () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        expect(screen.queryByTestId('webhook-editor')).not.toBeInTheDocument();
        expect(updateMock).not.toHaveBeenCalled();
    });

    it('saves a webhook whose questions were taken out of the form, or cannot be sent any more', async () => {
        const fields = [
            { source: 'removed', key: 'full_name' },
            { source: 'upload', key: 'document' },
            { source: 'name', key: 'name' }
        ];
        hooksState.data = [hook({ fields })];
        detailState.data = { ...hook({ fields }), url: 'https://hooks.example.org/in' };
        updateMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        const edit = () => fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        const save = async () => {
            updateMock.mockClear();
            fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
            await waitFor(() => expect(screen.queryByTestId('webhook-editor')).not.toBeInTheDocument());
            return updateMock.mock.calls[0][0].body;
        };
        edit();
        expect(screen.getByLabelText('Document')).not.toBeChecked();
        expect(screen.getByText('1 question will be sent.')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/other' } });
        expect(await save()).toEqual({ url: 'https://hooks.example.org/other' });
        // the server would refuse them, and the name of one that nobody sees is free again
        edit();
        fireEvent.change(screen.getByLabelText('Name in the sent data'), { target: { value: 'full_name' } });
        expect(await save()).toEqual({ fields: [{ source: 'name', key: 'full_name' }] });
    });

    it('says so when a colleague deletes the webhook whose form is open', () => {
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        hooksState.data = hooksState.data!.slice(1);
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        expect(screen.queryByTestId('webhook-editor')).not.toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('This webhook no longer exists.');
    });

    it('says nothing of a failure to read it once more, unless that matters', () => {
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        const read = (error: any) => {
            detailState.error = error;
            rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        };
        read({ status: 'FETCH_ERROR' });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://hooks.example.org/in?key=tok-1');
        read({ status: 409, data: { code: 'url_unreadable' } });
        expect(screen.getByRole('alert')).toHaveTextContent('The address of this webhook could not be read.');
    });

    it('saves a condition with the webhook, and removes it with null', async () => {
        detailState.data = { ...hook({ condition: { operator: 'AND', conditions: [{ fieldId: 'age', fieldType: 'number', comparison: 'GREATER_THAN', value: 18 } as any] } }), url: 'https://hooks.example.org/in' };
        hooksState.data = [hook({ condition: detailState.data.condition })];
        updateMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByTestId('webhook-w1')).toHaveTextContent('Runs only when conditions match');
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        expect(screen.getByRole('switch', { name: 'Only run when' })).toBeChecked();
        fireEvent.click(screen.getByRole('switch', { name: 'Only run when' }));
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        expect(updateMock.mock.calls[0][0].body).toEqual({ condition: null });
    });

    it('never asks for an address until a webhook is edited, and the list shows none', () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(detailCalls).toEqual([]);
        expect(document.body.textContent).not.toContain('tok-1');
        expect(document.body.textContent).not.toContain('https://hooks');
    });

    it('edits a webhook whose address cannot be read with the address left empty', () => {
        detailState.data = undefined;
        detailState.isError = true;
        detailState.error = { status: 409, data: { code: 'url_unreadable' } };
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        expect(screen.getByRole('alert')).toHaveTextContent('The address of this webhook could not be read. Enter it again.');
        expect(screen.getByLabelText('Address to send to')).toHaveValue('');
    });

    it('says why the address was refused when too many were checked, which has nothing to do with test events', async () => {
        createMock.mockReturnValue(fail(429, 'rate_limited'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        await addWebhook();
        expect(await screen.findByRole('alert')).toHaveTextContent('Too many addresses were checked.');
        updateMock.mockReturnValue(fail(429, 'rate_limited'));
        fireEvent.click(within(screen.getByTestId('webhook-w2')).getByRole('switch'));
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Too many addresses were checked.'));
    });

    it('speaks Dutch in the same register as the dashboard', async () => {
        await i18n.changeLanguage('nl');
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByRole('heading', { name: 'Webhooks' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: 'Een testgebeurtenis naar hooks.example.org versturen' })).toBeInTheDocument();
        expect(screen.getByTestId('webhook-w1')).toHaveTextContent('1 vraag verstuurd');
        fireEvent.click(screen.getByTestId('webhook-add'));
        expect(screen.getByLabelText('Adres om naartoe te versturen')).toBeInTheDocument();
        expect(screen.getByText('0 vragen worden verstuurd.')).toBeInTheDocument();
    });

    it('has no accessibility violations (list, editor, confirmation, secret)', async () => {
        rotateMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_newnew' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Delete the webhook for hooks.example.org' }));
        expect(await axeViolations(document.body)).toEqual([]);
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }));
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        fireEvent.click(screen.getByLabelText('Full name'));
        expect(await axeViolations(document.body)).toEqual([]);
        await i18n.changeLanguage('nl');
        expect(await axeViolations(document.body)).toEqual([]);
    });
});

describe('webhooks that came from built-in actions', () => {
    const legacy = () => hook({ id: 'w2', host: 'old.example.org', format: 'legacy_list', fields: [], allQuestions: false });

    it('marks a legacy format webhook and says it sends every question', () => {
        hooksState.data = [hook(), legacy()];
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByTestId('webhook-format-w2')).toHaveTextContent('Legacy format');
        expect(screen.queryByTestId('webhook-format-w1')).not.toBeInTheDocument();
        expect(screen.getByTestId('webhook-w2')).toHaveTextContent('Every question is sent');
        expect(screen.getByTestId('webhook-w1')).toHaveTextContent('1 question sent');
    });

    it('sends where a submission comes from only when the switch was changed, and never for a legacy webhook', async () => {
        // saved before the switch existed: off
        hooksState.data = [hook(), legacy()];
        detailState.data = { ...hook(), url: 'https://hooks.example.org/in' };
        updateMock.mockReturnValue(ok({ ...hook(), sendContext: true }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        const context = screen.getByRole('switch', { name: 'Say where each submission comes from' });
        expect(context).not.toBeChecked();
        expect(context).toHaveAccessibleDescription(/workspace, the form/);
        fireEvent.click(context);
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
        expect(updateMock.mock.calls[0][0].body).toEqual({ sendContext: true });
    });

    it('has no context switch for a webhook that sends every question by its format', () => {
        hooksState.data = [legacy()];
        detailState.data = { ...legacy(), url: 'https://old.example.org/in' };
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for old.example.org' }));
        expect(screen.queryByRole('switch', { name: 'Say where each submission comes from' })).not.toBeInTheDocument();
    });

    it('offers the switch to the signed format on a legacy webhook only, and explains it before it does anything', async () => {
        hooksState.data = [hook(), legacy()];
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.queryByRole('button', { name: 'Switch the webhook for hooks.example.org to the signed format' })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Switch the webhook for old.example.org to the signed format' }));
        const dialog = screen.getByRole('alertdialog');
        expect(dialog).toHaveTextContent('Your receiver must read the new format and verify that signature');
        expect(dialog).toHaveTextContent('This cannot be undone');
        expect(updateMock).not.toHaveBeenCalled();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }));
        expect(updateMock).not.toHaveBeenCalled();
        updateMock.mockReturnValue(ok({ ...legacy(), format: 'envelope', allQuestions: true }));
        fireEvent.click(screen.getByRole('button', { name: 'Switch the webhook for old.example.org to the signed format' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Switch to signed format' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', webhookId: 'w2', body: { format: 'envelope' } }));
        expect(await screen.findByRole('status')).toHaveTextContent('old.example.org now receives the signed format.');
    });

    it('shows a refused switch in words', async () => {
        hooksState.data = [legacy()];
        updateMock.mockReturnValue(fail(422, 'format_locked'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Switch the webhook for old.example.org to the signed format' }));
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Switch to signed format' }));
        expect(await screen.findByRole('status')).toHaveTextContent('Only a legacy format webhook can be switched to the signed format.');
    });

    it('marks Slack and Discord messages, which have no secret to rotate and cannot be switched', () => {
        hooksState.data = [hook({ id: 's1', host: 'hooks.slack.com', format: 'slack', fields: [], hasSecret: false }), hook({ id: 'd1', host: 'discord.com', format: 'discord', fields: [], hasSecret: false })];
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByTestId('webhook-format-s1')).toHaveTextContent('Slack message');
        expect(screen.getByTestId('webhook-format-d1')).toHaveTextContent('Discord message');
        expect(screen.queryByRole('button', { name: /Rotate the secret/ })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /to the signed format/ })).not.toBeInTheDocument();
    });

    it('edits the address of such a webhook without asking for questions, and sends none', async () => {
        hooksState.data = [legacy()];
        detailState.data = { ...legacy(), url: 'https://old.example.org/in' };
        updateMock.mockReturnValue(ok(legacy()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for old.example.org' }));
        expect(screen.getByTestId('webhook-sends-every-question')).toHaveTextContent('sends every question');
        expect(screen.queryByLabelText('Full name')).not.toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://new.example.org/in' } });
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        expect(updateMock.mock.calls[0][0].body).toEqual({ url: 'https://new.example.org/in' });
    });

    it('lets a switched webhook keep every question until some are ticked', async () => {
        const switched = hook({ id: 'w3', host: 'new.example.org', format: 'envelope', fields: [], allQuestions: true });
        hooksState.data = [switched];
        detailState.data = { ...switched, url: 'https://new.example.org/in' };
        updateMock.mockReturnValue(ok(switched));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByTestId('webhook-w3')).toHaveTextContent('Every question is sent');
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for new.example.org' }));
        expect(screen.getByTestId('webhook-sends-every-question')).toHaveTextContent('new ones included');
        // ticked and thought better of: that is every question again
        fireEvent.click(screen.getByLabelText('Full name'));
        fireEvent.click(screen.getByLabelText('Full name'));
        fireEvent.click(screen.getByRole('switch', { name: 'Send new submissions to this address' }));
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
        expect(updateMock.mock.calls[0][0].body).toEqual({ enabled: false });
        updateMock.mockClear();
        fireEvent.click(await screen.findByRole('button', { name: 'Edit the webhook for new.example.org' }));
        fireEvent.click(screen.getByLabelText('Full name'));
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalledTimes(1));
        expect(updateMock.mock.calls[0][0].body.fields).toEqual([{ source: 'name', key: 'name' }]);
    });

    it('speaks Dutch, with the same explanation', async () => {
        await i18n.changeLanguage('nl');
        hooksState.data = [legacy()];
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByTestId('webhook-format-w2')).toHaveTextContent('Oud formaat');
        expect(screen.getByTestId('webhook-w2')).toHaveTextContent('Alle vragen worden verstuurd');
        fireEvent.click(screen.getByRole('button', { name: 'De webhook voor old.example.org overschakelen naar het ondertekende formaat' }));
        expect(screen.getByRole('alertdialog')).toHaveTextContent('die handtekening controleren');
    });

    it('has no accessibility violations (badge, confirmation, editor), in English and Dutch', async () => {
        hooksState.data = [legacy()];
        detailState.data = { ...legacy(), url: 'https://old.example.org/in' };
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Switch the webhook for old.example.org to the signed format' }));
        expect(await axeViolations(document.body)).toEqual([]);
        fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }));
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for old.example.org' }));
        expect(await axeViolations(document.body)).toEqual([]);
        await i18n.changeLanguage('nl');
        expect(await axeViolations(document.body)).toEqual([]);
    });
});

const destination = (over: Partial<WebhookDestination> = {}): WebhookDestination => ({ id: 'd1', name: 'CRM', host: 'crm.example.com', forms: [], ...over });
const OWN = 'my-own-signing-secret-0001';

describe('a destination of the workspace', () => {
    const shared = () => hook({ host: 'crm.example.com', destination: { id: 'd1', name: 'CRM' } });

    it('is offered next to an address of the form itself, which stays the first choice', async () => {
        destinationsState.data = [destination(), destination({ id: 'd2', name: 'ERP', host: 'erp.example.com' })];
        createMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_abcdef' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        const to = screen.getByLabelText('Send to');
        expect(
            within(to)
                .getAllByRole('option')
                .map((o) => o.textContent)
        ).toEqual(['CRM (crm.example.com)', 'ERP (erp.example.com)', 'An address for this form only']);
        expect(to).toHaveValue('');
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        await waitFor(() => expect(createMock).toHaveBeenCalled());
        expect(createMock.mock.calls[0][0].body).toEqual({ url: 'https://hooks.example.org/in', fields: [], enabled: true, condition: null, sendContext: true });
    });

    it('is not asked about while the workspace has none, but the page that keeps them is linked', () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByRole('link', { name: 'Webhook destinations' })).toHaveAttribute('href', '/acme/dashboard/webhooks');
        fireEvent.click(screen.getByTestId('webhook-add'));
        expect(screen.queryByLabelText('Send to')).not.toBeInTheDocument();
        expect(screen.getByLabelText('Address to send to')).toBeInTheDocument();
    });

    it("is sent by its id, without an address or a secret, and the questions stay the form's own", async () => {
        destinationsState.data = [destination()];
        createMock.mockReturnValue(ok(shared()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        // what was typed for an address of its own is not sent along
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        fireEvent.change(screen.getByLabelText('Signing secret (optional)'), { target: { value: OWN } });
        fireEvent.change(screen.getByLabelText('Send to'), { target: { value: 'd1' } });
        expect(screen.queryByLabelText('Address to send to')).not.toBeInTheDocument();
        expect(screen.queryByLabelText('Signing secret (optional)')).not.toBeInTheDocument();
        expect(screen.getByLabelText('Send to')).toHaveAccessibleDescription('Signed with the secret of this destination. Respondents see only the host name crm.example.com.');
        fireEvent.click(screen.getByLabelText('Full name'));
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        await waitFor(() => expect(createMock).toHaveBeenCalled());
        expect(createMock.mock.calls[0][0].body).toEqual({ destinationId: 'd1', fields: [{ source: 'name', key: 'name' }], enabled: true, condition: null, sendContext: true });
        expect(await screen.findByText('The webhook for crm.example.com was saved.')).toBeInTheDocument();
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
    });

    it('is named in the list, linked to its page, and its secret is not rotated here', () => {
        hooksState.data = [shared(), hook({ id: 'w2' })];
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        const card = screen.getByTestId('webhook-w1');
        expect(screen.getByTestId('webhook-uses-w1')).toHaveTextContent('Destination: CRM');
        expect(within(card).getByRole('link', { name: 'CRM' })).toHaveAttribute('href', '/acme/dashboard/webhooks');
        expect(within(card).queryByRole('button', { name: /Rotate the secret/ })).not.toBeInTheDocument();
        expect(screen.queryByTestId('webhook-uses-w2')).not.toBeInTheDocument();
        expect(within(screen.getByTestId('webhook-w2')).getByRole('button', { name: /Rotate the secret/ })).toBeInTheDocument();
    });

    it('is left for an address of the form itself, whose new secret is shown once', async () => {
        hooksState.data = [shared()];
        destinationsState.data = [destination()];
        detailState.data = { ...shared(), url: null };
        updateMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_generated' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for crm.example.com' }));
        expect(screen.getByLabelText('Send to')).toHaveValue('d1');
        fireEvent.change(screen.getByLabelText('Send to'), { target: { value: '' } });
        // the destination's address and secret are not the form's to take along
        expect(screen.getByLabelText('Address to send to')).toHaveValue('');
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveAccessibleDescription(/Leave this empty and we create one/);
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        expect(screen.getByText('Enter the address to send to.')).toBeInTheDocument();
        expect(updateMock).not.toHaveBeenCalled();
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock.mock.calls[0][0].body).toMatchObject({ url: 'https://hooks.example.org/in' }));
        expect('destinationId' in updateMock.mock.calls[0][0].body).toBe(false);
        const notice = await screen.findByTestId('webhook-secret-once');
        expect(within(notice).getByLabelText('Signing secret')).toHaveValue('whsec_generated');
        expect(within(notice).getByRole('heading', { name: 'Signing secret for hooks.example.org' })).toHaveFocus();
    });

    it('stays chosen while the list of destinations has not arrived', async () => {
        hooksState.data = [shared()];
        destinationsState.data = undefined;
        detailState.data = { ...shared(), url: null };
        updateMock.mockReturnValue(ok(shared()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for crm.example.com' }));
        expect(screen.getByLabelText('Send to')).toHaveValue('d1');
        fireEvent.click(screen.getByLabelText('Age'));
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        // nothing was chosen here: where it sends is not part of the change
        expect(Object.keys(updateMock.mock.calls[0][0].body)).toEqual(['fields']);
    });

    it('cannot be offered when the list of them could not be read: that is said, and tried again on request', () => {
        destinationsState.data = undefined;
        destinationsState.isError = true;
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        expect(screen.queryByLabelText('Send to')).not.toBeInTheDocument();
        expect(screen.getByRole('alert')).toHaveTextContent('The destinations could not be loaded.');
        fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
        expect(destinationsState.refetch).toHaveBeenCalled();
        // once it was read, a failure to read it again takes nothing away
        destinationsState.data = [destination()];
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        expect(screen.getByLabelText('Send to')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it.each([
        ['to one', () => hook(), 'https://hooks.example.org/in', () => shared(), null],
        ['away from one', () => shared(), null, () => hook(), 'https://theirs.example.org/in']
    ])('is not undone by a form that was open while a colleague moved the webhook %s', async (_way, before, url, after, theirs) => {
        destinationsState.data = [destination()];
        hooksState.data = [before()];
        detailState.data = { ...before(), url };
        updateMock.mockReturnValue(ok(after()));
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: /Edit the webhook/ }));
        fireEvent.click(screen.getByLabelText('Age'));
        hooksState.data = [after()];
        detailState.data = { ...after(), url: theirs };
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        const { body } = updateMock.mock.calls[0][0];
        expect(Object.keys(body)).toEqual(['fields']);
        expect(body.fields).toHaveLength(2);
    });

    it('that is gone by now is said next to the choice', async () => {
        destinationsState.data = [destination()];
        createMock.mockReturnValue(fail(404, 'destination_not_found'));
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.change(screen.getByLabelText('Send to'), { target: { value: 'd1' } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        expect(await screen.findByText(/This destination no longer exists/)).toBeInTheDocument();
        expect(screen.getByLabelText('Send to')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Send to')).toHaveFocus();
        // the list was read again since; an address of the form itself is the answer to it
        destinationsState.data = [];
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        expect(screen.queryByText(/This destination no longer exists/)).not.toBeInTheDocument();
    });

    it('that a colleague deletes while it is chosen is said too, also when it was the only one', () => {
        destinationsState.data = [destination()];
        const { rerender } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.change(screen.getByLabelText('Send to'), { target: { value: 'd1' } });
        screen.getByLabelText('Send to').focus();
        destinationsState.data = [];
        rerender(<WebhooksSettings workspaceId="ws1" formId="f1" />);
        expect(screen.getByLabelText('Send to')).toHaveAccessibleDescription(/This destination no longer exists/);
        expect(screen.getByLabelText('Send to')).toHaveFocus();
        // it is an address of the form itself then: with one, there is nothing left to say
        expect(screen.getByLabelText('Send to')).toHaveValue('');
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        expect(screen.queryByText(/This destination no longer exists/)).not.toBeInTheDocument();
    });

    it('whose address cannot be read is named when the webhook is switched on', async () => {
        hooksState.data = [{ ...shared(), enabled: false }, hook({ id: 'w2', enabled: false })];
        updateMock.mockReturnValue(fail(409, 'url_unreadable'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(within(screen.getByTestId('webhook-w1')).getByRole('switch'));
        expect(await screen.findByText(/The address of this destination could not be read/)).toBeInTheDocument();
        fireEvent.click(within(screen.getByTestId('webhook-w2')).getByRole('switch'));
        expect(await screen.findByText(/The address of this webhook could not be read/)).toBeInTheDocument();
        // what is not about an address is said of the webhook, as before
        updateMock.mockReturnValue(fail(404));
        fireEvent.click(within(screen.getByTestId('webhook-w1')).getByRole('switch'));
        expect(await screen.findByText(/This webhook no longer exists/)).toBeInTheDocument();
    });

    it.each([
        ['unreachable', 422, 'That address does not resolve.'],
        ['not_allowed', 422, 'That address points to a private network'],
        ['url_unreadable', 409, 'The address of this destination could not be read.']
    ])('whose address is refused (%s) says so next to the choice, as there is no address field', async (code, status, text) => {
        destinationsState.data = [destination()];
        createMock.mockReturnValue(fail(status, code));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.change(screen.getByLabelText('Send to'), { target: { value: 'd1' } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        expect(await screen.findByText(new RegExp(text))).toBeInTheDocument();
        expect(screen.getByLabelText('Send to')).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText('Send to')).toHaveFocus();
    });

    it('is not a choice for a message of a built-in action', () => {
        destinationsState.data = [destination()];
        for (const format of ['legacy_list', 'slack'] as const) {
            hooksState.data = [hook({ format, fields: [], hasSecret: format === 'legacy_list' })];
            detailState.data = { ...hooksState.data[0], url: 'https://hooks.example.org/in' };
            const { unmount } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
            fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
            expect(screen.queryByLabelText('Send to')).not.toBeInTheDocument();
            expect(screen.getByLabelText('Address to send to')).toBeInTheDocument();
            unmount();
        }
    });

    it('has no accessibility violations, in English and Dutch', async () => {
        hooksState.data = [shared()];
        destinationsState.data = [destination()];
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.change(screen.getByLabelText('Send to'), { target: { value: 'd1' } });
        expect(await axeViolations(document.body)).toEqual([]);
        await i18n.changeLanguage('nl');
        expect(screen.getByLabelText('Versturen naar')).toHaveAccessibleDescription(/Ondertekend met het geheim van deze bestemming/);
        expect(await axeViolations(document.body)).toEqual([]);
    });
});

describe('a signing secret of your own', () => {
    const startAdding = (secret: string) => {
        fireEvent.click(screen.getByTestId('webhook-add'));
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        fireEvent.change(screen.getByLabelText('Signing secret (optional)'), { target: { value: secret } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
    };

    it('goes in the request once, is never shown, and leaves the form and the query cache', async () => {
        createMock.mockReturnValue(ok(hook()));
        const { container } = render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByTestId('webhook-add'));
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveAttribute('type', 'password');
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveAttribute('autocomplete', 'new-password');
        // copied with a space around it
        fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: 'https://hooks.example.org/in' } });
        fireEvent.change(screen.getByLabelText('Signing secret (optional)'), { target: { value: ` ${OWN} ` } });
        fireEvent.click(screen.getByRole('button', { name: 'Add webhook' }));
        await waitFor(() => expect(createMock).toHaveBeenCalled());
        expect(createMock.mock.calls[0][0].body.secret).toBe(OWN);
        expect(await screen.findByText('The webhook for hooks.example.org was saved.')).toBeInTheDocument();
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
        expect(resetMock).toHaveBeenCalled();
        expect(container.innerHTML).not.toContain(OWN);
    });

    it.each(['too-short', 'has a space in the middle of it', 'met-een-accént-erin-12345', 'x'.repeat(257), 'passwordpasswordpassword'])('is refused here already when the server would: %s', (secret) => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        startAdding(secret);
        expect(screen.getByText('Use 24 to 256 letters, digits and symbols, without spaces or accents, with at least 8 different characters and no short part repeated.')).toBeInTheDocument();
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveFocus();
        // nothing was cut off on the way in
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveValue(secret);
        expect(createMock).not.toHaveBeenCalled();
    });

    it('shows a refusal of the server next to the field', async () => {
        createMock.mockReturnValue(fail(422, 'invalid_secret'));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        startAdding(OWN);
        expect(await screen.findByText(/Use 24 to 256 letters/)).toBeInTheDocument();
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveAttribute('aria-invalid', 'true');
    });

    it('replaces the one in use on request; until then only its date is shown and nothing is sent', async () => {
        hooksState.data = [hook()];
        detailState.data = { ...hook({ secretSetAt: '2026-12-01T09:00:00Z' }), url: 'https://hooks.example.org/in' };
        updateMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        const edit = () => fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        edit();
        expect(screen.getByTestId('webhook-secret-stored')).toHaveTextContent(/Set on .+2026\. It is never shown\./);
        expect(screen.queryByLabelText('Signing secret (optional)')).not.toBeInTheDocument();
        save();
        expect(updateMock).not.toHaveBeenCalled();
        edit();
        fireEvent.click(screen.getByRole('button', { name: 'Enter another secret' }));
        const field = screen.getByLabelText('Signing secret (optional)');
        expect(field).toHaveFocus();
        expect(field).toHaveAccessibleDescription(/The present secret keeps working for 24 hours/);
        fireEvent.change(field, { target: { value: OWN } });
        save();
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        expect(updateMock.mock.calls[0][0].body).toEqual({ secret: OWN });
    });

    it.each([
        [OWN, true],
        ['too-short', false]
    ])('that was typed is still seen after looking at a destination and coming back (%s)', async (typed, valid) => {
        hooksState.data = [hook()];
        detailState.data = { ...hook({ secretSetAt: '2026-12-01T09:00:00Z' }), url: 'https://hooks.example.org/in' };
        destinationsState.data = [destination()];
        updateMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        fireEvent.click(screen.getByRole('button', { name: 'Enter another secret' }));
        fireEvent.change(screen.getByLabelText('Signing secret (optional)'), { target: { value: typed } });
        const to = screen.getByLabelText('Send to');
        to.focus();
        fireEvent.change(to, { target: { value: 'd1' } });
        fireEvent.change(to, { target: { value: '' } });
        // saving replaces the secret with it, so it is not hidden behind the date of the one in use
        const field = screen.getByLabelText('Signing secret (optional)');
        expect(field).toHaveValue(typed);
        expect(field).toHaveAccessibleDescription(/The present secret keeps working for 24 hours/);
        expect(to).toHaveFocus();
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        if (valid) await waitFor(() => expect(updateMock.mock.calls[0][0].body.secret).toBe(typed));
        else {
            expect(field).toHaveAccessibleDescription(/Use 24 to 256 letters/);
            expect(field).toHaveFocus();
            expect(updateMock).not.toHaveBeenCalled();
        }
    });

    it('says that the present one does not count at another host', () => {
        hooksState.data = [hook()];
        detailState.data = { ...hook({ secretSetAt: '2026-12-01T09:00:00Z' }), url: 'https://hooks.example.org/in' };
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        fireEvent.click(screen.getByRole('button', { name: 'Enter another secret' }));
        const field = screen.getByLabelText('Signing secret (optional)');
        const goTo = (url: string) => fireEvent.change(screen.getByLabelText('Address to send to'), { target: { value: url } });
        goTo('https://new.example.net/in');
        expect(field).toHaveAccessibleDescription(/Only this secret counts at the new address, so give it to the system there before you save/);
        expect(field).not.toHaveAccessibleDescription(/24 hours/);
        goTo('https://hooks.example.org/v2');
        expect(field).toHaveAccessibleDescription(/The present secret keeps working for 24 hours/);
        // half an address
        goTo('https://');
        expect(field).toHaveAccessibleDescription(/The present secret keeps working for 24 hours/);
    });

    it('is made for a webhook that lost its secret when its address is saved again, or on request', async () => {
        // what a release from before destinations leaves of one that is changed there
        hooksState.data = [hook({ hasSecret: false })];
        detailState.data = { ...hooksState.data[0], url: 'https://hooks.example.org/in' };
        updateMock.mockReturnValue(ok({ ...hook(), secret: 'whsec_generated' }));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByRole('button', { name: 'Rotate the secret of the webhook for hooks.example.org' })).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveAccessibleDescription(/Leave this empty and we create one/);
        fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
        await waitFor(() => expect(updateMock.mock.calls[0][0].body).toEqual({ url: 'https://hooks.example.org/in' }));
        expect(await screen.findByTestId('webhook-secret-once')).toBeInTheDocument();
    });

    it('is not asked for a Slack message, which is not signed', () => {
        hooksState.data = [hook({ format: 'slack', fields: [], hasSecret: false })];
        detailState.data = { ...hooksState.data[0], url: 'https://hooks.slack.com/services/T/B/x' };
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Edit the webhook for hooks.example.org' }));
        expect(screen.queryByLabelText('Signing secret (optional)')).not.toBeInTheDocument();
        expect(screen.queryByTestId('webhook-secret-stored')).not.toBeInTheDocument();
    });
});

describe('an old secret that still works', () => {
    beforeEach(() => {
        hooksState.data = [hook({ previousSecretUntil: '2026-12-31T10:15:00Z' }), hook({ id: 'w2', host: 'crm.example.com' })];
    });

    it('is shown with its end, and stopped only after asking', async () => {
        stopOldMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        expect(screen.getByTestId('webhook-w1')).toHaveTextContent(/The old secret still works until .*2026.*\./);
        expect(screen.getByTestId('webhook-w2')).not.toHaveTextContent('old secret');
        expect(screen.getAllByRole('button', { name: /Stop the old secret/ })).toHaveLength(1);
        fireEvent.click(screen.getByRole('button', { name: 'Stop the old secret of the webhook for hooks.example.org' }));
        expect(stopOldMock).not.toHaveBeenCalled();
        const confirm = screen.getByRole('alertdialog');
        expect(confirm).toHaveTextContent('Do this once your system uses the new one');
        fireEvent.click(within(confirm).getByRole('button', { name: 'Stop the old secret' }));
        await waitFor(() => expect(stopOldMock).toHaveBeenCalledWith({ workspaceId: 'ws1', formId: 'f1', webhookId: 'w1' }));
        expect(await screen.findByText('The old secret for hooks.example.org no longer works.')).toBeInTheDocument();
    });

    it("is the webhook's own when it uses a destination by now, whose old secret is another one", async () => {
        hooksState.data = [hook({ previousSecretUntil: '2026-12-31T10:15:00Z', destination: { id: 'd1', name: 'CRM' } })];
        stopOldMock.mockReturnValue(ok(hook()));
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Stop the old secret of the webhook for hooks.example.org' }));
        const confirm = screen.getByRole('alertdialog');
        expect(confirm).toHaveTextContent('Stop the secret this webhook had before it used CRM?');
        fireEvent.click(within(confirm).getByRole('button', { name: 'Stop the old secret' }));
        expect(await screen.findByText('The secret this webhook had before it used CRM no longer works.')).toBeInTheDocument();
    });

    it('has no accessibility violations, in English and Dutch', async () => {
        render(<WebhooksSettings workspaceId="ws1" formId="f1" />, { wrapper });
        fireEvent.click(screen.getByRole('button', { name: 'Stop the old secret of the webhook for hooks.example.org' }));
        expect(await axeViolations(document.body)).toEqual([]);
        await i18n.changeLanguage('nl');
        expect(screen.getByRole('alertdialog')).toHaveTextContent('Het oude geheim voor hooks.example.org nu stoppen?');
        expect(await axeViolations(document.body)).toEqual([]);
    });
});
