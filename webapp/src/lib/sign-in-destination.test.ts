import { afterEach, describe, expect, it, vi } from 'vitest';

import { SignInPage, afterSignInUrl, dashboardSignInUrl, deployBasePath } from './sign-in-destination';

const FORM = 'forms.example.test';
const DASHBOARD = 'admin.example.test';
const DASHBOARD_LOGIN = 'https://admin.example.test/login';
const HOSTILE = ['https://evil.example/', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)', '/\t/evil.example'];

const on = (host: string, rest: Partial<SignInPage> = {}): SignInPage => ({
    host,
    dashboardDomain: DASHBOARD,
    formDomain: FORM,
    httpScheme: 'https://',
    basePath: '',
    responder: false,
    redirectTo: null,
    ...rest
});

describe('where the sign-in page goes once someone signed in', () => {
    it('reloads on the dashboard host, whose server sees the session', () => {
        expect(afterSignInUrl(on(DASHBOARD, { redirectTo: '/acme/dashboard' }))).toBeNull();
        expect(afterSignInUrl(on(DASHBOARD, { responder: true, redirectTo: '/acme/forms/f1' }))).toBeNull();
    });

    describe('on the form host, whose server may not see the session', () => {
        it('sends a creator to the dashboard sign-in, which sends them on', () => {
            expect(afterSignInUrl(on(FORM))).toBe(DASHBOARD_LOGIN);
        });

        it('passes the page the sign-in started from on to the dashboard', () => {
            expect(afterSignInUrl(on(FORM, { redirectTo: '/acme/dashboard/forms' }))).toBe(`${DASHBOARD_LOGIN}?redirect_to=%2Facme%2Fdashboard%2Fforms`);
        });

        it('sends a respondent back to the portal page they came from', () => {
            expect(afterSignInUrl(on(FORM, { responder: true, redirectTo: '/acme/forms/f1?lang=nl' }))).toBe('/acme/forms/f1?lang=nl');
        });

        it.each([null, undefined, ''])('reloads for a respondent without that page (%j), never sending them to the dashboard', (redirectTo) => {
            expect(afterSignInUrl(on(FORM, { responder: true, redirectTo }))).toBeNull();
        });

        it.each(['/%2F%2Fevil.example', '/%2F/evil.example', '/%5Cevil.example'])('never sends a respondent to %j, which reads as another host once decoded', (redirectTo) => {
            expect(afterSignInUrl(on(FORM, { responder: true, redirectTo }))).toBeNull();
        });

        it('keeps an encoded respondent path that stays on this site', () => {
            expect(afterSignInUrl(on(FORM, { responder: true, redirectTo: '/caf%C3%A9/forms/f1' }))).toBe('/caf%C3%A9/forms/f1');
        });

        it.each(HOSTILE)('never follows %j', (redirectTo) => {
            // a creator still goes to the dashboard sign-in, without the target; a respondent reloads
            expect(afterSignInUrl(on(FORM, { redirectTo }))).toBe(DASHBOARD_LOGIN);
            expect(afterSignInUrl(on(FORM, { responder: true, redirectTo }))).toBeNull();
        });

        it('reloads, as before, without a usable dashboard address', () => {
            expect(afterSignInUrl(on(FORM, { dashboardDomain: null }))).toBeNull();
            expect(afterSignInUrl(on(FORM, { httpScheme: 'javascript:' }))).toBeNull();
        });
    });

    describe('under a deploy base path (BASE_DEPLOY_PATH=/forms)', () => {
        it('sends a creator to the dashboard sign-in under it, with the target as an app path', () => {
            expect(afterSignInUrl(on(FORM, { basePath: '/forms' }))).toBe('https://admin.example.test/forms/login');
            expect(afterSignInUrl(on(FORM, { basePath: '/forms', redirectTo: '/acme/dashboard' }))).toBe('https://admin.example.test/forms/login?redirect_to=%2Facme%2Fdashboard');
        });

        it('sends a respondent back to the page they came from under it: redirect_to has no base path', () => {
            expect(afterSignInUrl(on(FORM, { basePath: '/forms', responder: true, redirectTo: '/acme/forms/f1' }))).toBe('/forms/acme/forms/f1');
            expect(afterSignInUrl(on('forms.acme.example', { basePath: '/forms', responder: true, redirectTo: '/forms/f1' }))).toBe('/forms/forms/f1');
        });

        it('never makes an address on another host out of it', () => {
            // deployBasePath() never gives "/", but "/" in front of "/evil.example" would be "//evil.example"
            expect(afterSignInUrl(on(FORM, { basePath: '/', responder: true, redirectTo: '/evil.example/x' }))).toBeNull();
        });
    });

    describe('on a custom domain', () => {
        it('sends a respondent back to the page they came from', () => {
            expect(afterSignInUrl(on('forms.acme.example', { responder: true, redirectTo: '/forms/f1' }))).toBe('/forms/f1');
        });

        it('reloads otherwise, as before', () => {
            expect(afterSignInUrl(on('forms.acme.example'))).toBeNull();
            expect(afterSignInUrl(on('forms.acme.example', { responder: true }))).toBeNull();
            expect(afterSignInUrl(on('forms.acme.example', { responder: true, redirectTo: 'https://evil.example/' }))).toBeNull();
        });
    });

    it('reloads on one host serving both the dashboard and the forms', () => {
        expect(afterSignInUrl(on(DASHBOARD, { formDomain: DASHBOARD }))).toBeNull();
    });

    it('reloads without a host', () => {
        expect(afterSignInUrl(on(''))).toBeNull();
    });
});

describe('the dashboard sign-in address', () => {
    it('keeps the deploy base path and encodes the target', () => {
        expect(dashboardSignInUrl('https://', DASHBOARD, '/acme/dashboard?tab=1', '/app')).toBe('https://admin.example.test/app/login?redirect_to=%2Facme%2Fdashboard%3Ftab%3D1');
    });

    it('is null for an address that is not http(s)', () => {
        expect(dashboardSignInUrl('javascript:', DASHBOARD)).toBeNull();
        expect(dashboardSignInUrl('https://', '')).toBeNull();
    });

    it('is null for a base path that would leave the dashboard', () => {
        expect(dashboardSignInUrl('https://', DASHBOARD, undefined, '@evil.example')).toBeNull();
        expect(dashboardSignInUrl('https://', DASHBOARD, undefined, 'app')).toBeNull();
        expect(dashboardSignInUrl('https://', DASHBOARD, undefined, ':99999')).toBeNull();
    });
});

describe('the deploy base path', () => {
    afterEach(() => vi.unstubAllEnvs());

    it.each([
        [undefined, ''],
        ['', ''],
        ['/', ''],
        ['/forms', '/forms'],
        [' /forms/ ', '/forms'],
        ['forms', '']
    ])('reads BASE_DEPLOY_PATH=%j as %j', (value, expected) => {
        vi.stubEnv('BASE_DEPLOY_PATH', value as string);
        expect(deployBasePath()).toBe(expected);
    });
});
