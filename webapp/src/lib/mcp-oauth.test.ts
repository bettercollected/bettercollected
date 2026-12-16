// The consent page's address and the checks on where a decision may send the browser; a client by its host; the
// AI apps rule.
import { describe, expect, it } from 'vitest';

import { clientHost, consentPath, consentRequestId, isConsentPath, isFollowableRedirect, orderScopes, ruleRevokes, scopeLabelKey } from './mcp-oauth';

describe('the consent page address', () => {
    it('takes a request id of URL-safe characters only', () => {
        expect(consentRequestId('6ae4ea8517e776a22c1a5b01')).toBe('6ae4ea8517e776a22c1a5b01');
        expect(consentRequestId(['req_1', 'req_2'])).toBe('req_1');
        for (const bad of [undefined, '', 'a/b', '../x', 'a b', 'x'.repeat(65), 'req?x=1', 42]) expect(consentRequestId(bad), String(bad)).toBeNull();
    });

    it('is the page of one request and nothing else', () => {
        expect(consentPath('req_1')).toBe('/oauth/authorize?request=req_1');
        expect(isConsentPath('/oauth/authorize?request=req_1')).toBe(true);
        for (const bad of [
            '/oauth/authorize',
            '/oauth/authorize?request=',
            '/oauth/authorize?request=req_1&next=/x',
            '/oauth/authorize?request=a/b',
            '/oauth/authorizex?request=req_1',
            '/oauth/authorize?request=req_1#x',
            '//evil.example/oauth/authorize?request=req_1',
            undefined
        ]) {
            expect(isConsentPath(bad), String(bad)).toBe(false);
        }
    });
});

describe('where a decision may send the browser', () => {
    it('follows https and loopback http only', () => {
        expect(isFollowableRedirect('https://chatgpt.com/connector_platform_oauth_redirect?code=c')).toBe(true);
        expect(isFollowableRedirect('http://127.0.0.1:53682/callback?code=c')).toBe(true);
        for (const bad of ['javascript:alert(1)', 'data:text/html,x', '/relative', '', null, 'vbscript:x']) expect(isFollowableRedirect(bad), String(bad)).toBe(false);
    });
});

describe('a client by its host', () => {
    it('is the host of an https client id, never a registered id or a loopback name', () => {
        expect(clientHost('https://chatgpt.com/oauth/client.json')).toBe('chatgpt.com');
        expect(clientHost('https://Claude.AI/oauth/claude-code-client-metadata')).toBe('claude.ai');
        for (const bad of ['bcc_abc', 'http://chatgpt.com/x', 'https://localhost/x', 'https://', null, undefined]) expect(clientHost(bad), String(bad)).toBeNull();
    });
});

describe('scopes', () => {
    it('are shown in a fixed order, unknown ones last and without words', () => {
        expect(orderScopes(['offline_access', 'x:y', 'responses:read', 'forms:read'])).toEqual(['forms:read', 'responses:read', 'offline_access', 'x:y']);
        expect(scopeLabelKey('offline_access')).toBe('STAFF.OAUTH_SCOPES.OFFLINE');
        expect(scopeLabelKey('x:y')).toBeNull();
    });
});

describe('the AI apps rule', () => {
    it('revokes when it becomes stricter only', () => {
        expect(ruleRevokes('members', 'admins')).toBe(true);
        expect(ruleRevokes('admins', 'off')).toBe(true);
        expect(ruleRevokes('members', 'off')).toBe(true);
        expect(ruleRevokes('admins', 'members')).toBe(false);
        expect(ruleRevokes('off', 'admins')).toBe(false);
        expect(ruleRevokes('off', 'members')).toBe(false);
        expect(ruleRevokes('admins', 'admins')).toBe(false);
    });
});
