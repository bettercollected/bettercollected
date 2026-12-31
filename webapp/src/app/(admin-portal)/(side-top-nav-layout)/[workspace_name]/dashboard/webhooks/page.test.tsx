import React from 'react';

import { act, fireEvent, render, screen } from '@testing-library/react';
import { Provider as ReduxProvider } from 'react-redux';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import '@app/shared/hocs/i18n-provider';
import { setAuth } from '@app/store/auth/slice';
import { store } from '@app/store/store';

import WebhookDestinationsPage from './page';

const status = { data: { enabled: true } as { enabled: boolean } | undefined, isLoading: false, isError: false, refetch: vi.fn() };
const listed = vi.fn();
vi.mock('@app/store/workspaces/webhooks-api', async (importOriginal) => {
    const actual: any = await importOriginal();
    return {
        ...actual,
        useGetWebhooksStatusQuery: () => status,
        useGetWebhookDestinationsQuery: (...args: any[]) => {
            listed(...args);
            return { data: [], isLoading: false, isError: false, refetch: vi.fn() };
        }
    };
});
let permissions = new Set<string>();
let ready = true;
let answered = true;
vi.mock('@app/lib/hooks/use-workspace-permissions', () => ({ useWorkspacePermissions: () => ({ can: (p: string) => permissions.has(p), ready, answered, isLoading: !ready }) }));
vi.mock('@app/store/workspaces/slice', async (importOriginal) => {
    const actual: any = await importOriginal();
    return { ...actual, selectWorkspace: () => ({ id: 'ws1', workspaceName: 'acme' }) };
});

const show = () => render(<WebhookDestinationsPage />, { wrapper: ({ children }: { children: React.ReactNode }) => <ReduxProvider store={store}>{children}</ReduxProvider> });
/** A failed request for the permissions grants nothing. */
const failPermissions = () => {
    permissions = new Set();
    ready = true;
    answered = false;
};
const nothingToManage = () => {
    expect(screen.queryByRole('button', { name: 'Add destination' })).toBeNull();
    expect(listed).not.toHaveBeenCalled();
};

beforeEach(() => {
    status.data = { enabled: true };
    status.isLoading = false;
    status.isError = false;
    status.refetch.mockClear();
    permissions = new Set([WorkspacePermission.WORKSPACE_MANAGE]);
    ready = true;
    answered = true;
    listed.mockClear();
});

describe('Webhooks page', () => {
    it('shows the destinations to an admin while the server has webhooks on', () => {
        show();
        expect(screen.getByRole('button', { name: 'Add destination' })).toBeInTheDocument();
    });

    it('says so when the server has webhooks off', () => {
        status.data = { enabled: false };
        show();
        expect(screen.getByText(/Webhooks are turned off on this server/)).toBeInTheDocument();
        nothingToManage();
    });

    it('does not call them turned off when the server could not be asked, and asks again on request', () => {
        status.data = undefined;
        status.isError = true;
        show();
        expect(screen.getByRole('alert')).toHaveTextContent('The destinations could not be loaded.');
        expect(screen.queryByText(/turned off/)).not.toBeInTheDocument();
        nothingToManage();
        fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
        expect(status.refetch).toHaveBeenCalled();
    });

    it('waits for the status and the permissions', () => {
        status.data = undefined;
        status.isLoading = true;
        const { unmount } = show();
        nothingToManage();
        unmount();
        status.data = { enabled: true };
        status.isLoading = false;
        ready = answered = false;
        show();
        nothingToManage();
    });

    it('tells members who are not admins that it is for admins, and asks the server for nothing', () => {
        permissions = new Set([WorkspacePermission.FORM_EDIT]);
        show();
        expect(screen.getByText('Only workspace admins can manage webhook destinations.')).toBeInTheDocument();
        nothingToManage();
    });

    it('does not tell an admin so when the permissions could not be read, and asks for them again on request', () => {
        failPermissions();
        const dispatch = vi.spyOn(store, 'dispatch');
        show();
        expect(screen.queryByText(/Only workspace admins/)).not.toBeInTheDocument();
        expect(screen.getByRole('alert')).toHaveTextContent('The destinations could not be loaded.');
        nothingToManage();
        dispatch.mockClear();
        fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
        expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ payload: ['WORKSPACE_PERMISSIONS_TAG'] }));
        expect(status.refetch).not.toHaveBeenCalled();
        dispatch.mockRestore();
    });

    it('keeps what is open when reading the permissions once more fails, and closes it when they were taken away', () => {
        const { rerender } = show();
        fireEvent.click(screen.getByRole('button', { name: 'Add destination' }));
        fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'CRM' } });
        failPermissions();
        rerender(<WebhookDestinationsPage />);
        expect(screen.getByLabelText('Name')).toHaveValue('CRM');
        // asked once more: no answer yet
        ready = false;
        rerender(<WebhookDestinationsPage />);
        expect(screen.getByLabelText('Name')).toHaveValue('CRM');
        ready = answered = true;
        rerender(<WebhookDestinationsPage />);
        expect(screen.queryByLabelText('Name')).not.toBeInTheDocument();
        expect(screen.getByText('Only workspace admins can manage webhook destinations.')).toBeInTheDocument();
    });

    it('keeps nothing for another person who signs in meanwhile', () => {
        store.dispatch(setAuth({ id: 'u1' }));
        show();
        fireEvent.click(screen.getByRole('button', { name: 'Add destination' }));
        expect(screen.getByLabelText('Name')).toBeInTheDocument();
        ready = answered = false;
        act(() => void store.dispatch(setAuth({ id: 'u2' })));
        expect(screen.queryByLabelText('Name')).not.toBeInTheDocument();
        expect(screen.getByText('Loading webhooks…')).toBeInTheDocument();
    });
});
