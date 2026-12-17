// @vitest-environment node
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

const signIn = (redirect_to?: string) => nextOutcome(() => LoginPage({ searchParams: Promise.resolve(redirect_to === undefined ? {} : { redirect_to }) }));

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
        vi.restoreAllMocks();
    });

    it('sends someone signed in to the dashboard sign-in, not back to this form', async () => {
        signedIn();
        expect(await signIn()).toEqual({ redirect: DASHBOARD_LOGIN });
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
