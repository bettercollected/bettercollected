import React from 'react';

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import i18n from 'i18next';
import { Provider as ReduxProvider } from 'react-redux';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import '@app/shared/hocs/i18n-provider';
import { store } from '@app/store/store';
import type { WebhookDestination } from '@app/store/workspaces/webhooks-api';
import { axeViolations } from '@app/test/axe';

import DestinationsSection from './destinations-section';

const listState: { data: WebhookDestination[] | undefined; isLoading: boolean; isError: boolean; refetch: () => void } = { data: [], isLoading: false, isError: false, refetch: vi.fn() };
const detailState: { data: any; isLoading: boolean; isError: boolean; error?: any } = { data: undefined, isLoading: false, isError: false };
const detailCalls: any[] = [];
const createMock = vi.fn();
const updateMock = vi.fn();
const rotateMock = vi.fn();
const stopMock = vi.fn();
const deleteMock = vi.fn();
const resetMock = vi.fn();
vi.mock('@app/store/workspaces/webhooks-api', async (importOriginal) => {
    const actual: any = await importOriginal();
    return {
        ...actual,
        useGetWebhookDestinationsQuery: () => listState,
        useGetWebhookDestinationQuery: (arg: any) => {
            detailCalls.push(arg);
            return detailState;
        },
        useCreateWebhookDestinationMutation: () => [createMock, { isLoading: false }],
        useUpdateWebhookDestinationMutation: () => [updateMock, { isLoading: false }],
        useRotateWebhookDestinationSecretMutation: () => [rotateMock, { isLoading: false }],
        useStopOldWebhookDestinationSecretsMutation: () => [stopMock, { isLoading: false }],
        useDeleteWebhookDestinationMutation: () => [deleteMock, { isLoading: false }]
    };
});
const toastMock = vi.fn();
vi.mock('@app/shadcn/components/ui/use-toast', () => ({ useToast: () => ({ toast: toastMock }) }));
vi.mock('@app/store/workspaces/slice', async (importOriginal) => {
    const actual: any = await importOriginal();
    return { ...actual, selectWorkspace: () => ({ id: 'ws1', workspaceName: 'acme' }) };
});

const crm = (over: Partial<WebhookDestination> = {}): WebhookDestination => ({ id: 'd1', name: 'CRM', host: 'crm.example.com', forms: [], secretSetAt: '2026-12-01T09:00:00Z', ...over });
const INTAKE = { formId: 'f1', title: 'Intake' };
const ORDER = { formId: 'f2', title: '' };
const OWN = 'my-own-signing-secret-0001';
// what a mutation's trigger returns: the answer, and a way to take it out of the query cache
const answer = (value: any) => Object.assign(Promise.resolve(value), { reset: resetMock });
const ok = (data: any) => answer({ data });
const fail = (status: number, data?: any) => answer({ error: { status, data } });

const show = () => render(<DestinationsSection />, { wrapper: ({ children }) => <ReduxProvider store={store}>{children}</ReduxProvider> });
const type = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
const card = () => screen.getByTestId('webhook-destination-d1');

beforeEach(() => {
    listState.data = [crm()];
    listState.isLoading = false;
    listState.isError = false;
    detailState.data = { ...crm(), url: 'https://crm.example.com/in?key=tok-1' };
    detailState.isLoading = false;
    detailState.isError = false;
    detailState.error = undefined;
    detailCalls.length = 0;
    [createMock, updateMock, rotateMock, stopMock, deleteMock, resetMock, toastMock].forEach((m) => m.mockReset());
});
afterEach(async () => {
    await i18n.changeLanguage('en');
});

describe('the list', () => {
    it('shows the name, the host and since when a secret is set, never the address or a secret', () => {
        // even an answer that wrongly carried them must not reach the page
        listState.data = [{ ...crm(), url: 'https://crm.example.com/LEAK-1', secret: 'LEAK-2' } as any];
        const { container } = show();
        expect(within(card()).getByRole('heading', { name: 'CRM' })).toBeInTheDocument();
        expect(card()).toHaveTextContent('crm.example.com');
        expect(card()).toHaveTextContent(/Set on .+2026\. It is never shown\./);
        expect(card()).toHaveTextContent('No form yet');
        expect(container.innerHTML).not.toContain('LEAK-');
        expect(detailCalls).toEqual([]);
    });

    it('names the forms that use one and links to their webhooks', () => {
        listState.data = [crm({ forms: [INTAKE, ORDER] })];
        show();
        expect(within(card()).getByRole('link', { name: 'Intake' })).toHaveAttribute('href', '/acme/dashboard/forms/f1/settings/automations?panel=webhooks');
        expect(within(card()).getByRole('link', { name: 'Untitled form' })).toHaveAttribute('href', '/acme/dashboard/forms/f2/settings/automations?panel=webhooks');
    });

    it('shows names as text', () => {
        listState.data = [crm({ name: '<img src=x onerror=alert(1)>', forms: [{ formId: 'f1', title: '<b>Intake</b>' }] })];
        const { container } = show();
        expect(container.querySelector('img, b')).toBeNull();
        expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
    });

    it('says when there is none, and offers to try again when it could not be read', () => {
        listState.data = [];
        const { unmount } = show();
        expect(screen.getByText('No destinations yet')).toBeInTheDocument();
        unmount();
        listState.data = undefined;
        listState.isError = true;
        show();
        expect(screen.getByRole('alert')).toHaveTextContent('The destinations could not be loaded.');
        press('Try again');
        expect(listState.refetch).toHaveBeenCalled();
    });
});

describe('adding one', () => {
    const add = (secret = '') => {
        press('Add destination');
        type('Name', ' CRM ');
        type('Address to send to', ' https://crm.example.com/in ');
        if (secret) type('Signing secret (optional)', secret);
        press('Save');
    };

    it('shows the secret that was made for it once', async () => {
        createMock.mockReturnValue(ok({ ...crm(), secret: 'whsec_generated' }));
        show();
        add();
        await waitFor(() => expect(createMock).toHaveBeenCalledWith({ workspaceId: 'ws1', body: { name: 'CRM', url: 'https://crm.example.com/in' } }));
        const notice = await screen.findByTestId('webhook-secret-once');
        expect(within(notice).getByLabelText('Signing secret')).toHaveValue('whsec_generated');
        expect(within(notice).getByRole('heading', { name: 'Signing secret for CRM' })).toHaveFocus();
        expect(resetMock).toHaveBeenCalled();
        fireEvent.click(within(notice).getByRole('button', { name: 'I have saved the secret' }));
        expect(document.body.innerHTML).not.toContain('whsec_generated');
    });

    it('sends a secret of your own once and shows none', async () => {
        createMock.mockReturnValue(ok(crm()));
        show();
        add(OWN);
        await waitFor(() => expect(createMock.mock.calls[0][0].body.secret).toBe(OWN));
        await waitFor(() => expect(toastMock).toHaveBeenCalledWith({ description: 'CRM was saved.' }));
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
        expect(document.body.innerHTML).not.toContain(OWN);
        // the next one starts empty
        press('Add destination');
        expect(screen.getByLabelText('Name')).toHaveValue('');
        expect(screen.getByLabelText('Signing secret (optional)')).toHaveValue('');
    });

    it('checks what was typed before it asks the server', () => {
        show();
        press('Add destination');
        type('Address to send to', 'http://crm.example.com');
        type('Signing secret (optional)', 'too-short');
        press('Save');
        expect(screen.getByText(/Enter a name of 1 to 100 characters/)).toBeInTheDocument();
        expect(screen.getByText('Use a https:// address. Plain http is not accepted.')).toBeInTheDocument();
        expect(screen.getByText(/Use 24 to 256 letters/)).toBeInTheDocument();
        expect(screen.getByLabelText('Name')).toHaveFocus();
        type('Name', 'CRM');
        expect(screen.queryByText(/Enter a name of 1 to 100 characters/)).not.toBeInTheDocument();
        expect(createMock).not.toHaveBeenCalled();
    });

    it.each([
        ['name_taken', 409, 'Name', 'Another destination already has this name.'],
        ['not_allowed', 422, 'Address to send to', 'That address points to a private network'],
        ['invalid_secret', 422, 'Signing secret (optional)', 'Use 24 to 256 letters']
    ])('puts a refusal (%s) next to its field and keeps what was typed', async (code, status, label, text) => {
        createMock.mockReturnValue(fail(status, { code }));
        show();
        add(OWN);
        expect(await screen.findByText(new RegExp(text))).toBeInTheDocument();
        expect(screen.getByLabelText(label)).toHaveAttribute('aria-invalid', 'true');
        expect(screen.getByLabelText(label)).toHaveFocus();
        expect(screen.getByLabelText('Name')).toHaveValue(' CRM ');
    });

    it.each([
        ['too_many_destinations', 422, 'A workspace can have at most 50 destinations.'],
        ['webhooks_off', 422, 'Webhooks are turned off on this server.'],
        [undefined, 429, 'Too many addresses were checked.']
    ])('says any other refusal (%s) as a whole', async (code, status, text) => {
        createMock.mockReturnValue(fail(status, code ? { code } : undefined));
        show();
        add();
        expect(await screen.findByRole('alert')).toHaveTextContent(text);
    });
});

describe('changing one', () => {
    it('reads the address only now, and sends only what changed', async () => {
        updateMock.mockReturnValue(ok(crm({ name: 'CRM 2' })));
        show();
        press('Edit CRM');
        expect(detailCalls[0]).toEqual({ workspaceId: 'ws1', destinationId: 'd1' });
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://crm.example.com/in?key=tok-1');
        expect(screen.getByTestId('webhook-secret-stored')).toHaveTextContent('It is never shown.');
        type('Name', 'CRM 2');
        press('Save');
        await waitFor(() => expect(updateMock).toHaveBeenCalledWith({ workspaceId: 'ws1', destinationId: 'd1', body: { name: 'CRM 2' } }));
        await waitFor(() => expect(toastMock).toHaveBeenCalledWith({ description: 'CRM 2 was saved.' }));
    });

    it('closes without a call when nothing changed', async () => {
        show();
        press('Edit CRM');
        press('Save');
        await waitFor(() => expect(screen.queryByTestId('webhook-destination-form')).not.toBeInTheDocument());
        expect(updateMock).not.toHaveBeenCalled();
    });

    it('does not undo what a colleague changed while it was open', async () => {
        updateMock.mockReturnValue(ok(crm({ name: 'CRM 2' })));
        const { rerender } = show();
        press('Edit CRM');
        type('Name', 'CRM 2');
        // the window got the focus back, so the page read everything again
        listState.data = [crm({ name: 'Their name', host: 'theirs.example.org' })];
        detailState.data = { ...listState.data[0], url: 'https://theirs.example.org/in' };
        rerender(<DestinationsSection />);
        press('Save');
        await waitFor(() => expect(updateMock.mock.calls[0][0].body).toEqual({ name: 'CRM 2' }));
    });

    it('names the forms a new address moves, and says what happens to waiting deliveries when the host is another', () => {
        listState.data = [crm({ forms: [INTAKE, ORDER] })];
        detailState.data = { ...listState.data[0], url: 'https://crm.example.com/in' };
        show();
        press('Edit CRM');
        expect(screen.queryByTestId('webhook-destination-moves')).not.toBeInTheDocument();
        type('Address to send to', 'https://crm.example.com/v2');
        const note = screen.getByTestId('webhook-destination-moves');
        expect(note).toHaveTextContent('2 forms use the new address as soon as you save: Intake, Untitled form.');
        expect(note).not.toHaveTextContent('cancelled');
        type('Address to send to', 'https://new.example.org/in');
        expect(note).toHaveTextContent('A privacy panel that names crm.example.com then names new.example.org. Deliveries still waiting for crm.example.com are cancelled.');
        expect(screen.getByRole('button', { name: 'Save' })).toHaveAccessibleDescription(/2 forms use the new address/);
        // the same host, as the server reads it
        type('Address to send to', 'https://crm.example.com./v2');
        expect(note).not.toHaveTextContent('cancelled');
        // half an address is not one yet
        type('Address to send to', 'https://new');
        expect(screen.queryByTestId('webhook-destination-moves')).not.toBeInTheDocument();
    });

    it('does not promise that the present secret still counts at another host', () => {
        show();
        press('Edit CRM');
        press('Enter another secret');
        const field = screen.getByLabelText('Signing secret (optional)');
        expect(field).toHaveAccessibleDescription(/The present secret keeps working for 24 hours/);
        type('Address to send to', 'https://crm.example.com/v2');
        expect(field).toHaveAccessibleDescription(/The present secret keeps working for 24 hours/);
        type('Address to send to', 'https://new.example.org/in');
        expect(field).toHaveAccessibleDescription(/Only this secret counts at the new address/);
        expect(field).not.toHaveAccessibleDescription(/24 hours/);
    });

    it('says nothing of the kind while no form uses it', () => {
        show();
        press('Edit CRM');
        type('Address to send to', 'https://new.example.org/in');
        expect(screen.queryByTestId('webhook-destination-moves')).not.toBeInTheDocument();
    });

    it('replaces the secret by one of your own on request', async () => {
        updateMock.mockReturnValue(ok(crm()));
        show();
        press('Edit CRM');
        press('Enter another secret');
        type('Signing secret (optional)', OWN);
        press('Save');
        await waitFor(() => expect(updateMock.mock.calls[0][0].body).toEqual({ secret: OWN }));
    });

    it('repairs one whose address cannot be read', async () => {
        detailState.data = undefined;
        detailState.isError = true;
        detailState.error = { status: 409, data: { code: 'url_unreadable' } };
        updateMock.mockReturnValue(ok(crm()));
        show();
        press('Edit CRM');
        expect(screen.getByRole('alert')).toHaveTextContent('The address of this destination could not be read. Enter it again.');
        expect(screen.getByLabelText('Address to send to')).toHaveValue('');
        type('Address to send to', 'https://crm.example.com/in');
        press('Save');
        await waitFor(() => expect(updateMock.mock.calls[0][0].body).toEqual({ url: 'https://crm.example.com/in' }));
    });

    it('is not offered for one that a colleague deleted, but keeps what was typed before that', () => {
        const { rerender } = show();
        const gone = { status: 404 };
        press('Edit CRM');
        type('Address to send to', 'https://crm.example.com/typed');
        detailState.error = gone;
        rerender(<DestinationsSection />);
        expect(screen.getByRole('alert').textContent).toBe('This destination no longer exists.');
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://crm.example.com/typed');
        press('Cancel');
        detailState.data = undefined;
        press('Edit CRM');
        expect(screen.getByRole('alert').textContent).toBe('This destination no longer exists.');
        expect(screen.queryByTestId('webhook-destination-form')).not.toBeInTheDocument();
    });

    it('says nothing of a failure to read it once more', () => {
        const { rerender } = show();
        press('Edit CRM');
        detailState.error = { status: 'FETCH_ERROR' };
        rerender(<DestinationsSection />);
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(screen.getByLabelText('Address to send to')).toHaveValue('https://crm.example.com/in?key=tok-1');
    });
});

describe('its secret', () => {
    it('is rotated after asking, and the new one is shown once', async () => {
        rotateMock.mockReturnValue(ok({ ...crm(), secret: 'whsec_newnew' }));
        show();
        press('Rotate the secret of CRM');
        const dialog = screen.getByRole('dialog');
        expect(dialog).toHaveTextContent('The old secret keeps working for 24 hours');
        expect(rotateMock).not.toHaveBeenCalled();
        fireEvent.click(within(dialog).getByRole('button', { name: 'Rotate secret' }));
        await waitFor(() => expect(rotateMock).toHaveBeenCalledWith({ workspaceId: 'ws1', destinationId: 'd1' }));
        expect(within(await screen.findByTestId('webhook-secret-once')).getByLabelText('Signing secret')).toHaveValue('whsec_newnew');
        expect(screen.getByText('New signing secret for CRM')).toBeInTheDocument();
        expect(resetMock).toHaveBeenCalled();
    });

    it('stays on the page until it is saved, also when that of another one follows', async () => {
        listState.data = [crm(), crm({ id: 'd2', name: 'ERP' })];
        const rotate = async (name: string, value: string) => {
            rotateMock.mockReturnValue(ok({ ...listState.data!.find((d) => d.name === name)!, secret: value }));
            press(`Rotate the secret of ${name}`);
            fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rotate secret' }));
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        };
        show();
        await rotate('CRM', 'whsec_one');
        await rotate('ERP', 'whsec_two');
        const secrets = () => screen.queryAllByLabelText('Signing secret').map((field) => (field as HTMLInputElement).value);
        expect(secrets()).toEqual(['whsec_two', 'whsec_one']);
        // one that is replaced again is of no use any more
        await rotate('CRM', 'whsec_three');
        expect(secrets()).toEqual(['whsec_three', 'whsec_two']);
        fireEvent.click(within(screen.getByRole('region', { name: 'New signing secret for ERP' })).getByRole('button', { name: 'I have saved the secret' }));
        expect(secrets()).toEqual(['whsec_three']);
    });

    it('is taken away when it is not the one in use any more, or when the destination is deleted', async () => {
        const at = (time: string) => crm({ updatedAt: `2026-12-31T${time}Z`, secretSetAt: `2026-12-31T${time}Z` });
        const { rerender } = show();
        const rotate = async (time: string) => {
            rotateMock.mockReturnValue(ok({ ...at(time), secret: `whsec_${time}` }));
            press('Rotate the secret of CRM');
            fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Rotate secret' }));
            await screen.findByTestId('webhook-secret-once');
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        };
        await rotate('10:00:00');
        listState.data = [at('10:00:00')];
        rerender(<DestinationsSection />);
        expect(screen.getByLabelText('Signing secret')).toHaveValue('whsec_10:00:00');
        // a colleague entered another one
        listState.data = [at('10:05:00')];
        rerender(<DestinationsSection />);
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
        await rotate('10:10:00');
        deleteMock.mockReturnValue(ok(null));
        press('Delete CRM');
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
        await waitFor(() => expect(toastMock).toHaveBeenCalledWith({ description: 'CRM was deleted.' }));
        expect(screen.queryByTestId('webhook-secret-once')).not.toBeInTheDocument();
    });

    it('says until when the old one works, and stops it after asking', async () => {
        const { unmount } = show();
        expect(screen.queryByRole('button', { name: /Stop the old secret/ })).not.toBeInTheDocument();
        unmount();
        listState.data = [crm({ previousSecretUntil: '2026-12-31T10:15:00Z' })];
        stopMock.mockReturnValue(ok(crm()));
        show();
        expect(card()).toHaveTextContent(/The old secret still works until .*2026.*\./);
        press('Stop the old secret of CRM');
        const dialog = screen.getByRole('dialog');
        expect(dialog).toHaveTextContent('Do this once your system uses the new secret');
        fireEvent.click(within(dialog).getByRole('button', { name: 'Stop the old secret' }));
        await waitFor(() => expect(stopMock).toHaveBeenCalledWith({ workspaceId: 'ws1', destinationId: 'd1' }));
        await waitFor(() => expect(toastMock).toHaveBeenCalledWith({ description: 'The old secret of CRM no longer works.' }));
    });
});

describe('deleting one', () => {
    it('asks first, and can be cancelled', async () => {
        deleteMock.mockReturnValue(ok(null));
        show();
        press('Delete CRM');
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Cancel' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        expect(deleteMock).not.toHaveBeenCalled();
        press('Delete CRM');
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
        await waitFor(() => expect(deleteMock).toHaveBeenCalledWith({ workspaceId: 'ws1', destinationId: 'd1' }));
        await waitFor(() => expect(toastMock).toHaveBeenCalledWith({ description: 'CRM was deleted.' }));
    });

    it('is not offered while a form uses it: the forms are named instead', () => {
        listState.data = [crm({ forms: [INTAKE] })];
        show();
        press('Delete CRM');
        const dialog = screen.getByRole('dialog', { name: 'CRM is still in use' });
        expect(dialog).toHaveTextContent('A webhook of this form uses it.');
        expect(within(dialog).getByRole('link', { name: 'Intake' })).toHaveAttribute('href', '/acme/dashboard/forms/f1/settings/automations?panel=webhooks');
        expect(within(dialog).queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
        expect(deleteMock).not.toHaveBeenCalled();
    });

    it('names the forms of the refusal when one chose it after the page was loaded', async () => {
        deleteMock.mockReturnValue(fail(409, { code: 'destination_in_use', forms: [INTAKE, ORDER] }));
        show();
        press('Delete CRM');
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
        expect(await screen.findByTestId('webhook-destination-in-use')).toHaveTextContent('IntakeUntitled form');
        expect(screen.getByRole('dialog', { name: 'CRM is still in use' })).toHaveTextContent('Webhooks of these forms use it.');
        expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument();
        // the pressed button went away: the focus is on the one that is left, and the reason is announced
        await waitFor(() => expect(document.activeElement).toHaveTextContent('Close'));
        expect(screen.getByRole('alert')).toHaveTextContent('Webhooks of these forms use it.');
        // asked again later, the refusal is forgotten
        fireEvent.click(within(screen.getByRole('dialog')).getAllByRole('button', { name: 'Close' })[0]);
        await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
        press('Delete CRM');
        expect(screen.getByRole('dialog', { name: 'Delete CRM?' })).toBeInTheDocument();
    });

    it('says why it failed, in words about a destination', async () => {
        deleteMock.mockReturnValue(fail(404));
        show();
        press('Delete CRM');
        fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Delete' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('This destination no longer exists.');
    });
});

describe('closing a dialog', () => {
    const shown = () => screen.queryByRole('dialog');
    // the button that opens it, looked up while the page is not hidden behind the dialog
    const open = (name: string) => {
        const button = screen.getByRole('button', { name });
        fireEvent.click(button);
        expect(shown()).toBeInTheDocument();
        return button;
    };
    const inDialog = (name: string) => within(shown()!).getAllByRole('button', { name }).at(-1)!;

    it.each(['Add destination', 'Edit CRM', 'Rotate the secret of CRM', 'Stop the old secret of CRM', 'Delete CRM'])('gives the focus back to "%s", also with its cross', async (name) => {
        listState.data = [crm({ previousSecretUntil: '2099-01-02T09:00:00Z' })];
        show();
        for (const way of ['Cancel', 'Close']) {
            const button = open(name);
            fireEvent.click(inDialog(way));
            await waitFor(() => expect(shown()).toBeNull());
            await waitFor(() => expect(button).toHaveFocus());
        }
        expect([createMock, updateMock, rotateMock, stopMock, deleteMock].flatMap((m) => m.mock.calls)).toEqual([]);
    });

    it('leaves the focus on a new secret, and moves it to the heading of the list once that is saved', async () => {
        rotateMock.mockReturnValue(ok({ ...crm(), secret: 'whsec_rotated' }));
        show();
        open('Rotate the secret of CRM');
        fireEvent.click(inDialog('Rotate secret'));
        const title = await screen.findByRole('heading', { name: 'New signing secret for CRM' });
        await waitFor(() => expect(shown()).toBeNull());
        // the dialog hands the focus over a moment after it is gone
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(title).toHaveFocus();
        press('I have saved the secret');
        expect(screen.getByRole('heading', { name: 'Webhook destinations' })).toHaveFocus();
    });

    it.each([
        ['Delete CRM', 'Delete', deleteMock],
        ['Stop the old secret of CRM', 'Stop the old secret', stopMock]
    ])('moves it to the heading of the list when "%s" goes away', async (name, confirm, mock) => {
        listState.data = [crm({ previousSecretUntil: '2099-01-02T09:00:00Z' })];
        mock.mockReturnValue(ok({}));
        show();
        open(name);
        fireEvent.click(inDialog(confirm));
        await waitFor(() => expect(shown()).toBeNull());
        await waitFor(() => expect(screen.getByRole('heading', { name: 'Webhook destinations' })).toHaveFocus());
    });

    it('does not lose it when a colleague deleted the destination meanwhile', async () => {
        const { rerender } = show();
        open('Edit CRM');
        listState.data = [];
        rerender(<DestinationsSection />);
        fireEvent.click(inDialog('Cancel'));
        await waitFor(() => expect(screen.getByRole('heading', { name: 'Webhook destinations' })).toHaveFocus());
    });
});

describe('language and accessibility', () => {
    it('speaks Dutch in the same register as the dashboard', async () => {
        await i18n.changeLanguage('nl');
        listState.data = [crm({ forms: [INTAKE], previousSecretUntil: '2026-12-31T10:15:00Z' })];
        show();
        expect(screen.getByRole('heading', { name: 'Webhookbestemmingen' })).toBeInTheDocument();
        expect(card()).toHaveTextContent('Het oude geheim werkt nog tot');
        press('CRM verwijderen');
        expect(screen.getByRole('dialog', { name: 'CRM is nog in gebruik' })).toHaveTextContent('Een webhook van dit formulier gebruikt deze bestemming.');
        expect(document.body.textContent).not.toMatch(/WEBHOOKS\.|\{\{/);
    });

    it('has no violations: the list, the form with errors and a move, a question, a refusal and the secret', async () => {
        listState.data = [crm({ forms: [INTAKE], previousSecretUntil: '2026-12-31T10:15:00Z' }), crm({ id: 'd2', name: 'ERP' })];
        rotateMock.mockReturnValue(ok({ ...crm(), secret: 'whsec_newnew' }));
        for (const [language, edit, moves, save, inUse, close, rotate] of [
            ['en', 'Edit CRM', 'Address to send to', 'Save', 'Delete CRM', 'Close', ['Rotate the secret of ERP', 'Rotate secret']],
            ['nl', 'CRM bewerken', 'Adres om naartoe te versturen', 'Opslaan', 'CRM verwijderen', 'Sluiten', ['Het geheim van ERP vernieuwen', 'Geheim vernieuwen']]
        ] as const) {
            await i18n.changeLanguage(language);
            const { unmount } = show();
            expect(await axeViolations(document.body)).toEqual([]);
            press(edit);
            type(language === 'en' ? 'Name' : 'Naam', '');
            type(moves, 'https://new.example.org/in');
            press(save);
            expect(await axeViolations(document.body)).toEqual([]);
            fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
            press(inUse);
            expect(await axeViolations(document.body)).toEqual([]);
            fireEvent.click(within(screen.getByRole('dialog')).getAllByRole('button', { name: close })[0]);
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
            press(rotate[0]);
            expect(await axeViolations(document.body)).toEqual([]);
            fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: rotate[1] }));
            await screen.findByTestId('webhook-secret-once');
            await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
            expect(await axeViolations(document.body)).toEqual([]);
            unmount();
        }
    });
});
