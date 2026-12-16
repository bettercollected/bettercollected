// "Connected AI apps" on the MCP page: hidden while the server has OAuth sign-in off, a member's own connections
// in this workspace, an admin's view of every connection and of who may connect, and revoking after a confirmation.
import React from 'react';

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import '@app/shared/hocs/i18n-provider';
import type { OAuthGrant } from '@app/store/workspaces/mcp-oauth-api';

import ConnectedApps, { useHasConnectedApps } from './connected-apps';

const granted: { permissions: string[] } = { permissions: [] };
vi.mock('@app/lib/hooks/use-workspace-permissions', () => ({ useWorkspacePermissions: () => ({ can: (p: string) => granted.permissions.includes(p) }) }));
vi.mock('@app/store/hooks', () => ({ useAppSelector: () => ({ id: 'w1', workspaceName: 'acme' }) }));
const toasted = vi.fn();
vi.mock('@app/shadcn/components/ui/use-toast', () => ({ useToast: () => ({ toast: toasted }) }));

type Answer = { data?: unknown; error?: unknown };
const answers: { mine: Answer; all: Answer; rule: Answer; members: Answer } = { mine: {}, all: {}, rule: {}, members: {} };
const asked = { all: vi.fn(), rule: vi.fn(), members: vi.fn() };
const revokeMine = vi.fn();
const revokeInWorkspace = vi.fn();
const setRule = vi.fn();
vi.mock('@app/store/workspaces/mcp-oauth-api', async (original) => ({
    ...((await original()) as object),
    useGetMyOAuthGrantsQuery: (_: unknown, options: { skip?: boolean }) => (options?.skip ? {} : answers.mine),
    useGetWorkspaceOAuthGrantsQuery: (arg: string, options: { skip?: boolean }) => {
        asked.all(arg, options);
        return options?.skip ? {} : answers.all;
    },
    useGetAiAppsRuleQuery: (arg: string, options: { skip?: boolean }) => {
        asked.rule(arg, options);
        return options?.skip ? {} : answers.rule;
    },
    useRevokeMyOAuthGrantMutation: () => [(id: string) => Promise.resolve(revokeMine(id) ?? { data: null })],
    useRevokeWorkspaceOAuthGrantMutation: () => [(arg: unknown) => Promise.resolve(revokeInWorkspace(arg) ?? { data: null })],
    useSetAiAppsRuleMutation: () => [(arg: unknown) => Promise.resolve(setRule(arg) ?? { data: arg }), { isLoading: false }]
}));
vi.mock('@app/store/workspaces/members-n-invitations-api', () => ({
    useGetWorkspaceMembersQuery: (arg: unknown, options: { skip?: boolean }) => {
        asked.members(arg, options);
        return options?.skip ? {} : answers.members;
    }
}));

const OFF = { error: { status: 404, data: { code: 'not_found' } } };

const grant = (id: string, overrides: Partial<OAuthGrant> = {}): OAuthGrant => ({
    id,
    client_id: 'https://chatgpt.com/oauth/client.json',
    client_name: 'ChatGPT',
    workspace_id: 'w1',
    scopes: ['offline_access', 'forms:read'],
    connected_at: '2026-12-01T10:00:00Z',
    last_used_at: null,
    expires_at: '2027-01-01T10:00:00Z',
    ...overrides
});

const confirm = vi.fn();

beforeEach(() => {
    granted.permissions = [];
    answers.mine = { data: [] };
    answers.all = { data: [] };
    answers.rule = { data: { ai_apps: 'admins' } };
    answers.members = { data: [] };
    Object.values(asked).forEach((fn) => fn.mockReset());
    [revokeMine, revokeInWorkspace, setRule, toasted].forEach((fn) => fn.mockReset());
    confirm.mockReset();
    confirm.mockReturnValue(true);
    vi.stubGlobal('confirm', confirm);
});
afterEach(() => vi.unstubAllGlobals());

describe('connected AI apps', () => {
    it('shows nothing while the server has OAuth sign-in off, for a member and for an admin', () => {
        answers.mine = OFF;
        const { container, unmount } = render(<ConnectedApps />);
        expect(container).toBeEmptyDOMElement();
        unmount();
        granted.permissions = [WorkspacePermission.SECURITY_MANAGE];
        answers.mine = { data: [] };
        answers.rule = OFF;
        answers.all = OFF;
        expect(render(<ConnectedApps />).container).toBeEmptyDOMElement();
    });

    it('shows nothing until the server answered', () => {
        answers.mine = {};
        expect(render(<ConnectedApps />).container).toBeEmptyDOMElement();
    });

    it("lists a member's own connections in this workspace only, and nothing of the admin's view", () => {
        answers.mine = { data: [grant('g1', { workspace_title: 'Acme', last_used_at: '2026-12-10T10:00:00Z' }), grant('g2', { workspace_id: 'w2', client_name: 'Elsewhere' })] };
        render(<ConnectedApps />);
        const mine = screen.getByRole('heading', { name: 'Your connections' }).parentElement!;
        expect(within(mine).getByText('ChatGPT')).toBeInTheDocument();
        expect(within(mine).getByText('Read forms')).toBeInTheDocument();
        expect(within(mine).getByText('Stay connected (refresh)')).toBeInTheDocument();
        expect(within(mine).getByText(/Connected .* · last used/)).toBeInTheDocument();
        expect(screen.queryByText('Elsewhere')).toBeNull();
        expect(screen.queryByText('Who may connect AI apps')).toBeNull();
        expect(screen.queryByText('Connections in this workspace')).toBeNull();
        expect(asked.rule).toHaveBeenCalledWith('w1', expect.objectContaining({ skip: true }));
        expect(asked.all).toHaveBeenCalledWith('w1', expect.objectContaining({ skip: true }));
    });

    it('revokes one of their own connections after a confirmation, and not without one', async () => {
        answers.mine = { data: [grant('g1')] };
        render(<ConnectedApps />);
        confirm.mockReturnValueOnce(false);
        fireEvent.click(screen.getByRole('button', { name: 'Revoke ChatGPT' }));
        expect(confirm).toHaveBeenCalledWith('Revoke ChatGPT? It loses access to this workspace at once.');
        expect(revokeMine).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Revoke ChatGPT' }));
        await waitFor(() => expect(revokeMine).toHaveBeenCalledWith('g1'));
        await waitFor(() => expect(toasted).toHaveBeenCalledWith({ description: 'ChatGPT was disconnected.' }));
    });

    it('says so when a revocation fails', async () => {
        answers.mine = { data: [grant('g1')] };
        revokeMine.mockReturnValue({ error: { status: 500 } });
        render(<ConnectedApps />);
        fireEvent.click(screen.getByRole('button', { name: 'Revoke ChatGPT' }));
        await waitFor(() => expect(toasted).toHaveBeenCalledWith({ description: 'The connection could not be revoked.', variant: 'destructive' }));
    });

    it('names an app by its host when it gave no name', () => {
        answers.mine = { data: [grant('g1', { client_name: null }), grant('g2', { client_name: '', client_id: 'bcc_x' })] };
        render(<ConnectedApps />);
        expect(screen.getByText('chatgpt.com')).toBeInTheDocument();
        expect(screen.getByText('An AI app')).toBeInTheDocument();
        expect(screen.queryByText('bcc_x')).toBeNull();
    });
});

describe('connected AI apps, for an admin', () => {
    beforeEach(() => {
        granted.permissions = [WorkspacePermission.SECURITY_MANAGE, WorkspacePermission.MEMBERS_MANAGE];
    });

    it('lists the workspace\'s connections with the member by name, else "a member", and revokes as an admin', async () => {
        answers.all = { data: [grant('g1', { user_id: 'u1' }), grant('g2', { user_id: 'u9', client_name: 'Claude', client_id: 'https://claude.ai/oauth/claude-code-client-metadata' })] };
        answers.members = { data: [{ id: 'u1', firstName: 'Sanne', lastName: 'de Vries' }] };
        render(<ConnectedApps />);
        const list = screen.getByRole('heading', { name: 'Connections in this workspace' }).parentElement!;
        expect(within(list).getByText('Connected by Sanne de Vries')).toBeInTheDocument();
        expect(within(list).getByText('Connected by a member')).toBeInTheDocument();
        expect(within(list).getByText('claude.ai')).toBeInTheDocument();
        fireEvent.click(within(list).getByRole('button', { name: 'Revoke Claude' }));
        await waitFor(() => expect(revokeInWorkspace).toHaveBeenCalledWith({ workspaceId: 'w1', grantId: 'g2' }));
        expect(revokeMine).not.toHaveBeenCalled();
    });

    it('says "a member" without asking for the members when this admin may not read them', () => {
        granted.permissions = [WorkspacePermission.SECURITY_MANAGE];
        answers.all = { data: [grant('g1', { user_id: 'u1' })] };
        render(<ConnectedApps />);
        expect(screen.getByText('Connected by a member')).toBeInTheDocument();
        expect(asked.members).toHaveBeenCalledWith({ workspaceId: 'w1' }, expect.objectContaining({ skip: true }));
    });

    it('shows who may connect AI apps and explains that restricting revokes', () => {
        render(<ConnectedApps />);
        expect(screen.getByRole('radio', { name: 'Admins only' })).toBeChecked();
        expect(screen.getByRole('radio', { name: 'All members' })).not.toBeChecked();
        expect(screen.getByRole('radio', { name: 'Off' })).not.toBeChecked();
        expect(screen.getByText('Restricting this revokes the connections it no longer allows.')).toBeInTheDocument();
    });

    it('opens the rule to every member without a confirmation', async () => {
        render(<ConnectedApps />);
        fireEvent.click(screen.getByRole('radio', { name: 'All members' }));
        await waitFor(() => expect(setRule).toHaveBeenCalledWith({ workspaceId: 'w1', aiApps: 'members' }));
        expect(confirm).not.toHaveBeenCalled();
        await waitFor(() => expect(toasted).toHaveBeenCalledWith({ description: 'Setting saved.' }));
    });

    it('asks before a stricter rule, which revokes, and changes nothing when the admin says no', async () => {
        answers.rule = { data: { ai_apps: 'members' } };
        render(<ConnectedApps />);
        confirm.mockReturnValueOnce(false);
        fireEvent.click(screen.getByRole('radio', { name: 'Admins only' }));
        expect(confirm).toHaveBeenCalledWith("This revokes the connections the new setting doesn't allow. Continue?");
        expect(setRule).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('radio', { name: 'Off' }));
        await waitFor(() => expect(setRule).toHaveBeenCalledWith({ workspaceId: 'w1', aiApps: 'off' }));
    });

    it('says so when the rule cannot be saved', async () => {
        setRule.mockReturnValue({ error: { status: 403 } });
        render(<ConnectedApps />);
        fireEvent.click(screen.getByRole('radio', { name: 'All members' }));
        await waitFor(() => expect(toasted).toHaveBeenCalledWith({ description: 'The setting could not be saved.', variant: 'destructive' }));
    });
});

describe('the MCP tab for members', () => {
    function Probe({ ask }: { ask: boolean }) {
        return <p>{String(useHasConnectedApps(ask))}</p>;
    }

    it('is offered only to a member with a connection in this workspace', () => {
        answers.mine = { data: [grant('g1', { workspace_id: 'w2' })] };
        const { rerender } = render(<Probe ask />);
        expect(screen.getByText('false')).toBeInTheDocument();
        answers.mine = { data: [grant('g1')] };
        rerender(<Probe ask />);
        expect(screen.getByText('true')).toBeInTheDocument();
        rerender(<Probe ask={false} />);
        expect(screen.getByText('false')).toBeInTheDocument();
        answers.mine = OFF;
        rerender(<Probe ask />);
        expect(screen.getByText('false')).toBeInTheDocument();
    });
});
