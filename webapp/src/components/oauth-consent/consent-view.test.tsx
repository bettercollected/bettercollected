// The consent page of the MCP server's OAuth sign-in: who asks, the workspaces (with why one can't be chosen), the
// permissions and their acknowledgements, the decision sent and where the browser goes, the "continue as before"
// screen, and the states that end the page.
import React from 'react';

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import '@app/shared/hocs/i18n-provider';
import type { ConsentRequest } from '@app/store/workspaces/mcp-oauth-api';

import ConsentView from './consent-view';

const navigate = vi.hoisted(() => vi.fn());
vi.mock('@app/utils/browser-navigation', () => ({ navigateTo: navigate, reloadPage: vi.fn() }));

const query: { data?: ConsentRequest; error?: unknown; isLoading: boolean } = { isLoading: false };
const queryArgs = vi.fn();
const refetch = vi.fn();
const decide = vi.fn();
vi.mock('@app/store/workspaces/mcp-oauth-api', async (original) => ({
    ...((await original()) as object),
    useGetConsentRequestQuery: (arg: string, options: unknown) => {
        queryArgs(arg, options);
        return { ...query, refetch };
    },
    useDecideConsentMutation: () => [(body: unknown) => Promise.resolve(decide(body)), { isLoading: false }]
}));

const REDIRECT = 'https://chatgpt.com/connector_platform_oauth_redirect?code=c&state=s&iss=x';

function request(overrides: Partial<ConsentRequest> = {}): ConsentRequest {
    return {
        request_id: 'req_1',
        csrf_token: 'csrf-1',
        expires_at: '2026-12-16T12:10:00Z',
        client: { client_id: 'https://chatgpt.com/oauth/client.json', name: 'ChatGPT', redirect_host: 'chatgpt.com', verified: true },
        requested_scopes: ['forms:read', 'offline_access', 'responses:read'],
        acknowledge_scopes: ['deletion_requests:read', 'responses:read'],
        workspaces: [
            { id: 'w1', title: 'Acme', handle: 'acme', may_connect: true, reason: null, scopes: ['forms:read', 'responses:read', 'offline_access'], connected_scopes: null },
            { id: 'w2', title: 'Beta', handle: 'beta', may_connect: false, reason: 'admins_only', scopes: [], connected_scopes: null },
            { id: 'w3', title: 'Gamma', handle: 'gamma', may_connect: false, reason: 'mfa_required', scopes: [], connected_scopes: null },
            { id: 'w4', title: 'Delta', handle: 'delta', may_connect: false, reason: 'sso_required', scopes: [], connected_scopes: null }
        ],
        reusable: null,
        ...overrides
    };
}

const approve = () => screen.getByRole('button', { name: 'Approve' });
const box = (name: RegExp | string) => screen.getByRole('checkbox', { name });

beforeEach(() => {
    navigate.mockReset();
    queryArgs.mockReset();
    refetch.mockReset();
    decide.mockReset();
    decide.mockReturnValue({ data: { redirect: REDIRECT } });
    query.data = request();
    query.error = undefined;
    query.isLoading = false;
});

describe('the consent page', () => {
    it('asks once for the request, never again on focus or reconnect', () => {
        render(<ConsentView requestId="req_1" />);
        expect(queryArgs).toHaveBeenCalledWith('req_1', expect.objectContaining({ skip: false, refetchOnFocus: false, refetchOnReconnect: false }));
    });

    it('shows the client, where it sends the browser back to, and that its name is verified', () => {
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByRole('heading', { name: 'Connect ChatGPT?' })).toBeInTheDocument();
        expect(screen.getByText('Verified: chatgpt.com')).toBeInTheDocument();
        expect(screen.getByText('Afterwards you go back to chatgpt.com.')).toBeInTheDocument();
        expect(screen.queryByText('Registered by the app itself')).toBeNull();
    });

    it('marks an app that named itself', () => {
        query.data = request({ client: { client_id: 'bcc_123', name: 'Totally ChatGPT', redirect_host: 'localhost', verified: false } });
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByText('Registered by the app itself')).toBeInTheDocument();
        expect(screen.queryByText(/^Verified/)).toBeNull();
        expect(screen.getByText(/Go on only if you started this from localhost/)).toBeInTheDocument();
    });

    it('lists every workspace, the ones that cannot be chosen disabled with the reason, and offers the existing second-factor flow', () => {
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByRole('radio', { name: /Acme/ })).toBeEnabled();
        expect(screen.getByRole('radio', { name: /Beta/ })).toBeDisabled();
        expect(screen.getByText('Only admins can connect AI apps here.')).toBeInTheDocument();
        expect(screen.getByRole('radio', { name: /Gamma/ })).toBeDisabled();
        // the second factor promotes this session, so its page brings the person back to this request
        expect(screen.getByRole('link', { name: 'Enter your code' })).toHaveAttribute('href', `/gamma/security/verify?next=${encodeURIComponent('/oauth/authorize?request=req_1')}`);
        expect(screen.getByText(/sign in with single sign-on first. Do that, then start again from the app/)).toBeInTheDocument();
        expect(screen.getByRole('link', { name: 'Sign in with single sign-on' })).toHaveAttribute('href', '/workspace/select?notice=sso_required');
    });

    it('picks the only workspace that can be chosen and ticks every requested permission, in plain words', () => {
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByRole('radio', { name: /Acme/ })).toBeChecked();
        expect(box(/Read forms/)).toBeChecked();
        expect(box(/Read responses/)).toBeChecked();
        expect(box(/Stay connected \(refresh\)/)).toBeChecked();
    });

    it('picks nothing when there is a real choice', () => {
        const data = request();
        data.workspaces[1] = { ...data.workspaces[1], may_connect: true, reason: null, scopes: ['forms:read'] };
        query.data = data;
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByText('Choose a workspace to see what you can allow.')).toBeInTheDocument();
        expect(approve()).toBeDisabled();
        fireEvent.click(screen.getByRole('radio', { name: /Beta/ }));
        expect(box(/Read forms/)).toBeChecked();
        expect(screen.queryByRole('checkbox', { name: /Read responses/ })).toBeNull();
        expect(approve()).toBeEnabled();
    });

    it('holds Approve until reading every answer is acknowledged, and sends the acknowledgement', async () => {
        render(<ConsentView requestId="req_1" />);
        expect(approve()).toBeDisabled();
        fireEvent.click(box('ChatGPT will be able to read every answer in this workspace.'));
        expect(approve()).toBeEnabled();
        fireEvent.click(approve());
        await waitFor(() => expect(decide).toHaveBeenCalled());
        expect(decide).toHaveBeenCalledWith({
            requestId: 'req_1',
            csrfToken: 'csrf-1',
            approve: true,
            workspaceId: 'w1',
            scopes: ['forms:read', 'responses:read', 'offline_access'],
            acknowledged: ['responses:read']
        });
        await waitFor(() => expect(navigate).toHaveBeenCalledWith(REDIRECT));
    });

    it('asks to acknowledge the deletion requests too, and drops an acknowledgement for a permission unticked', async () => {
        const data = request({ requested_scopes: ['deletion_requests:read', 'forms:read', 'responses:read'] });
        data.workspaces[0] = { ...data.workspaces[0], scopes: ['forms:read', 'responses:read', 'deletion_requests:read'] };
        query.data = data;
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(box('ChatGPT will be able to read every answer in this workspace.'));
        expect(approve()).toBeDisabled();
        fireEvent.click(box(/the deletion requests, which include respondents' contact details/));
        expect(approve()).toBeEnabled();
        // unticking a permission takes its acknowledgement away
        fireEvent.click(box(/^Read responses/));
        expect(screen.queryByRole('checkbox', { name: /read every answer/ })).toBeNull();
        fireEvent.click(approve());
        await waitFor(() => expect(decide).toHaveBeenCalled());
        expect(decide.mock.calls[0][0]).toMatchObject({ scopes: ['forms:read', 'deletion_requests:read'], acknowledged: ['deletion_requests:read'] });
    });

    it('needs a permission besides staying connected', () => {
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(box(/^Read forms/));
        fireEvent.click(box(/^Read responses/));
        expect(box(/Stay connected/)).toBeChecked();
        expect(approve()).toBeDisabled();
    });

    it('denies with an empty choice and goes where the server says', async () => {
        decide.mockReturnValue({ data: { redirect: 'https://chatgpt.com/cb?error=access_denied&state=s' } });
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Deny' }));
        await waitFor(() => expect(decide).toHaveBeenCalledWith({ requestId: 'req_1', csrfToken: 'csrf-1', approve: false, scopes: [], acknowledged: [] }));
        await waitFor(() => expect(navigate).toHaveBeenCalledWith('https://chatgpt.com/cb?error=access_denied&state=s'));
    });

    it('never follows an address that is not http(s)', async () => {
        decide.mockReturnValue({ data: { redirect: 'javascript:alert(1)' } });
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Deny' }));
        expect(await screen.findByText('Something went wrong. Try again.')).toBeInTheDocument();
        expect(navigate).not.toHaveBeenCalled();
    });

    it('shows a refusal it can correct beside the form, and asks again for a stale token', async () => {
        decide.mockReturnValue({ error: { status: 403, data: { code: 'csrf_invalid', message: 'x' } } });
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Deny' }));
        expect(await screen.findByText('This page was out of date and has been refreshed. Try again.')).toBeInTheDocument();
        expect(refetch).toHaveBeenCalled();
        decide.mockReturnValue({ error: { status: 429, data: { code: 'too_many_requests' } } });
        fireEvent.click(screen.getByRole('button', { name: 'Deny' }));
        expect(await screen.findByText('Too many attempts. Wait a minute and try again.')).toBeInTheDocument();
    });

    it.each([
        ['request_expired', 410, 'This request has expired'],
        ['request_other_session', 403, 'Opened in another browser'],
        ['workspace_rule_changed', 409, "The workspace's rules changed"]
    ])('ends the page when the decision is refused with %s', async (code, status, title) => {
        decide.mockReturnValue({ error: { status, data: { code } } });
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Deny' }));
        expect(await screen.findByRole('heading', { name: title })).toBeInTheDocument();
        expect(screen.getByText('Start again from the app.')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
    });
});

describe('continue as before', () => {
    beforeEach(() => {
        const data = request({ reusable: { workspace_id: 'w1', scopes: ['forms:read', 'offline_access', 'responses:read'] } });
        data.workspaces[0] = { ...data.workspaces[0], connected_scopes: ['forms:read', 'offline_access', 'responses:read'] };
        query.data = data;
    });

    it('shows the client, the workspace and the permissions, and sends nothing by itself', () => {
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByRole('heading', { name: 'Continue with ChatGPT?' })).toBeInTheDocument();
        expect(screen.getByText('ChatGPT is already connected to Acme and asks for the same access as before:')).toBeInTheDocument();
        expect(screen.getByText('Read forms')).toBeInTheDocument();
        expect(screen.getByText('Read responses')).toBeInTheDocument();
        expect(screen.getByText('ChatGPT will be able to read every answer in this workspace.')).toBeInTheDocument();
        expect(decide).not.toHaveBeenCalled();
    });

    it('approves with those values on Continue', async () => {
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
        await waitFor(() => expect(decide).toHaveBeenCalledWith({ requestId: 'req_1', csrfToken: 'csrf-1', approve: true, workspaceId: 'w1', scopes: ['forms:read', 'responses:read', 'offline_access'], acknowledged: ['responses:read'] }));
        await waitFor(() => expect(navigate).toHaveBeenCalledWith(REDIRECT));
    });

    it('opens the full form on "Choose differently"', () => {
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Choose differently' }));
        expect(approve()).toBeInTheDocument();
        expect(screen.getByText('Already connected')).toBeInTheDocument();
        // the acknowledgement is asked again on the form
        expect(approve()).toBeDisabled();
    });
});

describe('the states that end the page', () => {
    it.each([
        [{ status: 410, data: { code: 'request_expired' } }, 'This request has expired'],
        [{ status: 410, data: { code: 'client_unavailable' } }, 'This app cannot be checked'],
        [{ status: 403, data: { code: 'request_other_session' } }, 'Opened in another browser'],
        [{ status: 404, data: { code: 'not_found' } }, 'Connecting AI apps is not available'],
        [{ status: 500, data: {} }, 'Something went wrong']
    ])('says what happened for %j', (error, title) => {
        query.data = undefined;
        query.error = error;
        render(<ConsentView requestId="req_1" />);
        expect(screen.getByRole('heading', { name: title })).toBeInTheDocument();
        expect(navigate).not.toHaveBeenCalled();
    });

    it('offers to try again after an unexpected failure', () => {
        query.data = undefined;
        query.error = { status: 'FETCH_ERROR', error: 'offline' };
        render(<ConsentView requestId="req_1" />);
        fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
        expect(refetch).toHaveBeenCalled();
    });

    it('says a link without a request is incomplete, without asking the server', () => {
        render(<ConsentView requestId={null} />);
        expect(screen.getByRole('heading', { name: 'This link is incomplete' })).toBeInTheDocument();
        expect(queryArgs).toHaveBeenCalledWith('', expect.objectContaining({ skip: true }));
    });

    it.each([[{ status: 401, data: 'You are not logged in' }], [{ status: 403, data: { code: 'respondent_session' } }]])('sends a signed-out or respondent-only session to sign in, coming back here (%j)', async (error) => {
        query.data = undefined;
        query.error = error;
        render(<ConsentView requestId="req_1" />);
        await waitFor(() => expect(navigate).toHaveBeenCalledWith(`/login?redirect_to=${encodeURIComponent('/oauth/authorize?request=req_1')}`));
    });
});
