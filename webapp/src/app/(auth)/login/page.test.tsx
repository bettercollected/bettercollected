// @vitest-environment node
import type { ReactElement } from 'react';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { fakeApi, nextOutcome } from '@app/test/next-outcome';

const host = vi.hoisted(() => ({ value: 'forms.example.test' }));
vi.mock('next/headers', () => ({
    cookies: async () => ({ get: (name: string) => (name === 'Authorization' ? { name, value: 'token' } : undefined) }),
    headers: async () => new Headers({ host: host.value })
}));
const env = vi.hoisted((): Record<string, string | undefined> => ({ INTERNAL_DOCKER_API_ENDPOINT_HOST: 'http://api.internal/api/v1', DASHBOARD_DOMAIN: 'admin.example.test' }));
vi.mock('@app/configs/environments', () => ({ default: env }));
vi.mock('../_components/login-view', () => ({ default: () => 'login-view' }));

const { default: LoginPage } = await import('./page');

const open = (params: Record<string, string | string[]> = {}) => nextOutcome(() => LoginPage({ searchParams: Promise.resolve(params) }));
const signIn = (redirect_to?: string) => open(redirect_to === undefined ? {} : { redirect_to });
// where the sign-in form goes once someone signs in (the prop the page hands LoginView)
const afterSignIn = (outcome: { value?: unknown }) => (outcome.value as ReactElement<{ afterSignInUrl?: string }>).props.afterSignInUrl;

describe('the sign-in page, signed in', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
    });

    describe('on a form host', () => {
        it.each(['https://evil.example/', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)', '/\t/evil.example'])('never follows %j', async (target) => {
            host.value = 'forms.example.test';
            vi.stubGlobal('fetch', fakeApi([['/auth/status', 200, { id: 'u1' }]]).fetch);
            vi.spyOn(console, 'error').mockImplementation(() => undefined);
            const outcome = await signIn(target);
            expect(outcome.redirect).toBeUndefined();
        });

        it('follows a path of the app', async () => {
            host.value = 'forms.example.test';
            vi.stubGlobal('fetch', fakeApi([['/auth/status', 200, { id: 'u1' }]]).fetch);
            expect(await signIn('/acme/forms/f1?lang=nl')).toEqual({ redirect: '/acme/forms/f1?lang=nl' });
        });
    });

    describe('on the dashboard host', () => {
        it('goes where the server allowed, asking only about a same-site target', async () => {
            host.value = 'admin.example.test';
            const api = fakeApi([
                ['/auth/status', 200, { id: 'u1' }],
                ['/workspaces/mine/selection', 200, { workspaces: [], isCreator: true, canCreateWorkspace: false, next: '/acme/dashboard/forms', notice: null }]
            ]);
            vi.stubGlobal('fetch', api.fetch);
            expect(await signIn('/acme/dashboard/forms')).toEqual({ redirect: '/acme/dashboard/forms' });
            expect(api.asked.some((url) => url.includes('next=%2Facme%2Fdashboard%2Fforms'))).toBe(true);
        });

        it('drops an external target before asking the server', async () => {
            host.value = 'admin.example.test';
            const api = fakeApi([
                ['/auth/status', 200, { id: 'u1' }],
                ['/workspaces/mine/selection', 200, { workspaces: [], isCreator: true, canCreateWorkspace: false, next: null, notice: null }]
            ]);
            vi.stubGlobal('fetch', api.fetch);
            expect(await signIn('https://evil.example/')).toEqual({ redirect: '/workspace/select' });
            expect(api.asked.some((url) => url.includes('evil'))).toBe(false);
        });

        const workspace = { id: 'w1', title: 'Acme', workspaceName: 'acme', isOwner: true, disabled: false, ssoRequired: false };

        it("goes back to an AI app's consent page, which names no workspace", async () => {
            host.value = 'admin.example.test';
            vi.stubGlobal(
                'fetch',
                fakeApi([
                    ['/auth/status', 200, { id: 'u1' }],
                    ['/workspaces/mine/selection', 200, { workspaces: [workspace], isCreator: true, canCreateWorkspace: false, next: null, notice: null }]
                ]).fetch
            );
            expect(await signIn('/oauth/authorize?request=req_1')).toEqual({ redirect: '/oauth/authorize?request=req_1' });
        });

        it('does not go back there for a session that can open no workspace (a respondent-scoped one), nor to a look-alike', async () => {
            host.value = 'admin.example.test';
            vi.stubGlobal(
                'fetch',
                fakeApi([
                    ['/auth/status', 200, { id: 'u1' }],
                    ['/workspaces/mine/selection', 200, { workspaces: [], isCreator: false, canCreateWorkspace: false, next: null, notice: null }]
                ]).fetch
            );
            expect(await signIn('/oauth/authorize?request=req_1')).toEqual({ redirect: '/workspace/select' });
            vi.stubGlobal(
                'fetch',
                fakeApi([
                    ['/auth/status', 200, { id: 'u1' }],
                    ['/workspaces/mine/selection', 200, { workspaces: [workspace], isCreator: true, canCreateWorkspace: false, next: null, notice: null }]
                ]).fetch
            );
            expect(await signIn('/oauth/authorize?request=req_1&next=/x')).toEqual({ redirect: '/acme/dashboard/forms' });
            expect(await signIn('/oauth/authorizex?request=req_1')).toEqual({ redirect: '/acme/dashboard/forms' });
        });
    });

    it('shows the sign-in form to someone signed out', async () => {
        host.value = 'admin.example.test';
        vi.stubGlobal('fetch', fakeApi([['/auth/status', 401, {}]]).fetch);
        expect((await signIn('/acme/dashboard')).value).toBeTruthy();
    });
});

describe('the sign-in page on the form host (FORM_DOMAIN)', () => {
    const DASHBOARD_LOGIN = 'https://admin.example.test/login';
    const signedIn = () => vi.stubGlobal('fetch', fakeApi([['/auth/status', 200, { id: 'u1' }]]).fetch);

    beforeEach(() => {
        host.value = 'forms.example.test';
        env.FORM_DOMAIN = 'forms.example.test';
        env.HTTP_SCHEME = 'https://';
    });
    afterEach(() => {
        delete env.FORM_DOMAIN;
        delete env.HTTP_SCHEME;
        vi.unstubAllGlobals();
        vi.unstubAllEnvs();
        vi.restoreAllMocks();
    });

    it('sends someone signed in to the dashboard sign-in, not back to this form', async () => {
        signedIn();
        expect(await signIn()).toEqual({ redirect: DASHBOARD_LOGIN });
    });

    it('keeps the deploy base path in that address', async () => {
        vi.stubEnv('BASE_DEPLOY_PATH', '/forms');
        signedIn();
        expect(await signIn()).toEqual({ redirect: 'https://admin.example.test/forms/login' });
    });

    it('keeps the sign-in form for a signed-in respondent without the page they came from, never the dashboard', async () => {
        signedIn();
        const outcome = await open({ type: 'responder', workspace_id: 'w1' });
        expect(outcome.redirect).toBeUndefined();
        expect(outcome.value).toBeTruthy();
    });

    it.each(['https://evil.example/', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)', '/\t/evil.example'])('never follows %j: the dashboard sign-in instead', async (target) => {
        signedIn();
        expect(await signIn(target)).toEqual({ redirect: DASHBOARD_LOGIN });
    });

    it('still follows a path of the app', async () => {
        signedIn();
        expect(await signIn('/acme/forms/f1')).toEqual({ redirect: '/acme/forms/f1' });
    });

    it('shows the sign-in form to someone signed out', async () => {
        vi.stubGlobal('fetch', fakeApi([['/auth/status', 401, {}]]).fetch);
        expect((await signIn()).value).toBeTruthy();
    });

    it('keeps the sign-in form on a custom domain, as before: neither a redirect nor a 404', async () => {
        host.value = 'forms.acme.example';
        signedIn();
        const outcome = await signIn();
        expect(outcome.redirect).toBeUndefined();
        expect(outcome.notFound).toBeUndefined();
        expect(outcome.value).toBeTruthy();
    });
});

describe('where the sign-in form goes once someone signs in (lib/sign-in-destination)', () => {
    const DASHBOARD_LOGIN = 'https://admin.example.test/login';

    beforeEach(() => {
        host.value = 'forms.example.test';
        env.FORM_DOMAIN = 'forms.example.test';
        env.HTTP_SCHEME = 'https://';
        vi.stubGlobal('fetch', fakeApi([['/auth/status', 401, {}]]).fetch);
    });
    afterEach(() => {
        delete env.FORM_DOMAIN;
        delete env.HTTP_SCHEME;
        vi.unstubAllGlobals();
        vi.unstubAllEnvs();
    });

    it('sends a creator on the form host to the dashboard sign-in, with the page they came from', async () => {
        expect(afterSignIn(await open())).toBe(DASHBOARD_LOGIN);
        expect(afterSignIn(await open({ redirect_to: '/acme/dashboard/forms' }))).toBe(`${DASHBOARD_LOGIN}?redirect_to=%2Facme%2Fdashboard%2Fforms`);
    });

    it('sends a respondent back to the page they came from, and reloads without one', async () => {
        expect(afterSignIn(await open({ type: 'responder', workspace_id: 'w1', redirect_to: '/acme/forms/f1' }))).toBe('/acme/forms/f1');
        expect(afterSignIn(await open({ type: 'responder', workspace_id: 'w1' }))).toBeUndefined();
        expect(afterSignIn(await open({ type: 'responder', workspace_id: 'w1', redirect_to: '' }))).toBeUndefined();
    });

    it('keeps the deploy base path in both addresses', async () => {
        vi.stubEnv('BASE_DEPLOY_PATH', '/forms');
        expect(afterSignIn(await open())).toBe('https://admin.example.test/forms/login');
        expect(afterSignIn(await open({ type: 'responder', redirect_to: '/acme/forms/f1' }))).toBe('/forms/acme/forms/f1');
    });

    it.each(['https://evil.example/', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)', '/\t/evil.example'])('never follows %j', async (target) => {
        expect(afterSignIn(await open({ redirect_to: target }))).toBe(DASHBOARD_LOGIN);
        expect(afterSignIn(await open({ type: 'responder', redirect_to: target }))).toBeUndefined();
    });

    it('reads only the first of a repeated parameter', async () => {
        expect(afterSignIn(await open({ type: ['responder', 'creator'], redirect_to: ['/acme/forms/f1', 'https://evil.example/'] }))).toBe('/acme/forms/f1');
        expect(afterSignIn(await open({ type: 'responder', redirect_to: ['https://evil.example/', '/acme/forms/f1'] }))).toBeUndefined();
    });

    it('reloads on the dashboard host, whose server sees the session', async () => {
        host.value = 'admin.example.test';
        expect(afterSignIn(await open({ redirect_to: '/acme/dashboard' }))).toBeUndefined();
        expect(afterSignIn(await open({ type: 'responder', redirect_to: '/acme/forms/f1' }))).toBeUndefined();
    });

    it('reloads on a custom domain, except for a respondent with the page they came from', async () => {
        host.value = 'forms.acme.example';
        expect(afterSignIn(await open())).toBeUndefined();
        expect(afterSignIn(await open({ type: 'responder', redirect_to: '/forms/f1' }))).toBe('/forms/f1');
    });
});
