import { describe, expect, it } from 'vitest';

import { SignInPage, afterSignIn, dashboardSignInUrl } from './sign-in-destination';

const FORM = 'forms.example.test';
const DASHBOARD = 'admin.example.test';
const DASHBOARD_LOGIN = 'https://admin.example.test/login';

const on = (host: string, rest: Partial<SignInPage> = {}): SignInPage => ({
    host,
    origin: `https://${host}`,
    dashboardDomain: DASHBOARD,
    formDomain: FORM,
    httpScheme: 'https://',
    responder: false,
    redirectTo: null,
    ...rest
});

describe('where the sign-in page goes once someone signed in', () => {
    it('reloads on the dashboard host, whose server sees the session', () => {
        expect(afterSignIn(on(DASHBOARD, { redirectTo: '/acme/dashboard' }))).toEqual({ reload: true });
    });

    describe('on the form host, whose server may not see the session', () => {
        it('sends a creator to the dashboard sign-in, which sends them on', () => {
            expect(afterSignIn(on(FORM))).toEqual({ navigate: DASHBOARD_LOGIN });
        });

        it('passes the page the sign-in started from on to the dashboard', () => {
            expect(afterSignIn(on(FORM, { redirectTo: '/acme/dashboard/forms' }))).toEqual({ navigate: `${DASHBOARD_LOGIN}?redirect_to=%2Facme%2Fdashboard%2Fforms` });
        });

        it('sends a respondent back to the portal page they came from', () => {
            expect(afterSignIn(on(FORM, { responder: true, redirectTo: '/acme/forms/f1?lang=nl' }))).toEqual({ navigate: '/acme/forms/f1?lang=nl' });
        });

        it('sends a respondent without that page to the dashboard sign-in rather than back to this one', () => {
            expect(afterSignIn(on(FORM, { responder: true, redirectTo: '' }))).toEqual({ navigate: DASHBOARD_LOGIN });
        });

        it.each(['https://evil.example/', '//evil.example/x', '/\\evil.example', 'javascript:alert(1)', '/\t/evil.example'])('never follows %j', (redirectTo) => {
            for (const responder of [true, false]) {
                const next = afterSignIn(on(FORM, { responder, redirectTo }));
                expect(next).toEqual({ navigate: DASHBOARD_LOGIN });
            }
        });

        it('reloads, as before, without a usable dashboard address', () => {
            expect(afterSignIn(on(FORM, { dashboardDomain: null }))).toEqual({ reload: true });
            expect(afterSignIn(on(FORM, { httpScheme: 'javascript:' }))).toEqual({ reload: true });
        });
    });

    describe('on a custom domain', () => {
        it('sends a respondent back to the page they came from', () => {
            expect(afterSignIn(on('forms.acme.example', { responder: true, redirectTo: '/forms/f1' }))).toEqual({ navigate: '/forms/f1' });
        });

        it('reloads otherwise, as before', () => {
            expect(afterSignIn(on('forms.acme.example'))).toEqual({ reload: true });
            expect(afterSignIn(on('forms.acme.example', { responder: true, redirectTo: 'https://evil.example/' }))).toEqual({ reload: true });
        });
    });

    it('reloads on one host serving both the dashboard and the forms', () => {
        expect(afterSignIn(on(DASHBOARD, { formDomain: DASHBOARD }))).toEqual({ reload: true });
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
});
