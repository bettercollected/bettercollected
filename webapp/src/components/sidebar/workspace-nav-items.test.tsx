// The sidebar's Workspace group: order per role, the SSO flag, and which item
// is active (and titles the page) on every tab of a section.
import React from 'react';

import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { isNavItemActive, navItemForPath, visibleNavItems } from '@app/lib/nav-items';
import { WorkspacePermission as P } from '@app/models/enums/workspace-permission';

import NavigationList from './navigation-list';
import { workspaceNavItems } from './workspace-nav-items';

let pathname = '/acme/dashboard';
const push = vi.fn();
vi.mock('next/navigation', () => ({ usePathname: () => pathname, useRouter: () => ({ push, prefetch: vi.fn() }) }));

const LABELS: Record<string, string> = {
    'MEMBERS.DEFAULT': 'Members',
    'WORKSPACE_SECTIONS.THEMES': 'Themes',
    'WORKSPACE_SECTIONS.SSO': 'Single sign-on',
    'WORKSPACE_SECTIONS.DOMAINS': 'Domains',
    'WORKSPACE_SECTIONS.CASE_SYSTEM': 'Case system',
    'WORKSPACE_SECTIONS.WEBHOOKS': 'Webhooks',
    'WORKSPACE_SECTIONS.LISTS': 'Lists',
    'WORKSPACE_SECTIONS.SECTIONS': 'Reusable sections',
    'WORKSPACE_SECTIONS.EMBEDDING': 'Embedding',
    'WORKSPACE_SECTIONS.SPAM_CHECK': 'Spam protection',
    'WORKSPACE_SECTIONS.AI': 'AI'
};
const t = (key: string) => LABELS[key] ?? key;

const holding =
    (...permissions: Array<string>) =>
    (permission: string) =>
        permissions.includes(permission);
const OWNER = holding(...Object.values(P));
const MEMBER = holding(P.FORM_READ, P.FORM_EDIT, P.FORM_CREATE, P.RESPONSE_READ);

const visible = (can: (p: string) => boolean, ssoEnabled = true, registrationEnabled = false) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled, registrationEnabled }), can);
const names = (items: Array<{ name: React.ReactNode }>) => items.map((item) => item.name);

describe('the Workspace group', () => {
    beforeEach(() => {
        pathname = '/acme/dashboard';
        push.mockClear();
    });

    it('shows an owner Members, Themes, Single sign-on and AI, in that order', () => {
        expect(names(visible(OWNER))).toEqual(['Members', 'Themes', 'Single sign-on', 'AI']);
    });

    it('shows Embedding to admins only while this server has embedding on, before AI', () => {
        const withEmbedding = (can: (p: string) => boolean) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled: true, embedEnabled: true }), can);
        expect(names(withEmbedding(OWNER))).toEqual(['Members', 'Themes', 'Single sign-on', 'Embedding', 'AI']);
        expect(names(withEmbedding(MEMBER))).toEqual(['AI']);
        expect(names(visible(OWNER))).not.toContain('Embedding');
        expect(withEmbedding(OWNER).find((item) => item.name === 'Embedding')?.url).toBe('/acme/dashboard/embedding');
    });

    it('shows Spam protection to admins only while this server has the spam check on, before AI', () => {
        const withSpamCheck = (can: (p: string) => boolean) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled: true, captchaEnabled: true }), can);
        expect(names(withSpamCheck(OWNER))).toEqual(['Members', 'Themes', 'Single sign-on', 'Spam protection', 'AI']);
        expect(names(withSpamCheck(MEMBER))).toEqual(['AI']);
        expect(names(visible(OWNER))).not.toContain('Spam protection');
        expect(withSpamCheck(OWNER).find((item) => item.name === 'Spam protection')?.url).toBe('/acme/dashboard/spam-protection');
    });

    it('shows a member without manage permissions only AI, opening on Memory', () => {
        const items = visible(MEMBER);
        expect(names(items)).toEqual(['AI']);
        expect(items[0].url).toBe('/acme/dashboard/ai/memory');
    });

    it('opens AI on Profile for someone who manages AI', () => {
        const ai = visible(OWNER).find((item) => item.key === 'ai');
        expect(ai?.url).toBe('/acme/dashboard/ai/profile');
    });

    it('keeps each item behind the permission it had', () => {
        expect(names(visible(holding(P.SECURITY_MANAGE)))).toEqual(['Single sign-on', 'AI']);
        expect(names(visible(holding(P.MEMBERS_MANAGE)))).toEqual(['Members', 'AI']);
        expect(names(visible(holding(P.WORKSPACE_MANAGE)))).toEqual(['Themes', 'AI']);
    });

    it('opens Single sign-on on its own tab when SSO is on', () => {
        const sso = visible(OWNER, true)[2];
        expect(sso).toMatchObject({ key: 'sso', name: 'Single sign-on', url: '/acme/dashboard/sso' });
    });

    it('names the third item Domains and opens the verified domains when SSO is off', () => {
        const items = visible(OWNER, false);
        expect(names(items)).toEqual(['Members', 'Themes', 'Domains', 'AI']);
        expect(items[2]).toMatchObject({ key: 'domains', url: '/acme/dashboard/sso/domains' });
        expect(names(items)).not.toContain('Single sign-on');
    });

    it.each([
        ['/acme/dashboard/ai/profile', 'AI'],
        ['/acme/dashboard/ai/memory', 'AI'],
        ['/acme/dashboard/ai/mcp', 'AI'],
        ['/acme/dashboard/ai/settings', 'AI'],
        ['/acme/dashboard/sso', 'Single sign-on'],
        ['/acme/dashboard/sso/domains', 'Single sign-on'],
        ['/acme/dashboard/members/pending-requests', 'Members'],
        ['/acme/dashboard/themes', 'Themes']
    ])('titles %s with %s and keeps that item active', (path, name) => {
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true });
        const site = { key: 'site', name: 'Site', url: '/acme/dashboard', exactMatch: true };
        expect(navItemForPath(path, [site, ...items])?.name).toBe(name);
        expect(items.filter((item) => isNavItemActive(path, item)).map((item) => item.name)).toEqual([name]);
        expect(isNavItemActive(path, site)).toBe(false);
    });

    it('adds Case system for admins only while this server sends to case systems', () => {
        expect(names(visible(OWNER, true, false))).not.toContain('Case system');
        expect(names(visible(OWNER, true, true))).toEqual(['Members', 'Themes', 'Single sign-on', 'Case system', 'AI']);
        // behind workspace.manage, like the API
        expect(names(visible(MEMBER, true, true))).toEqual(['AI']);
        expect(names(visible(holding(P.SECURITY_MANAGE), true, true))).toEqual(['Single sign-on', 'AI']);
        const item = visible(OWNER, true, true).find((i) => i.key === 'case-system');
        expect(item).toMatchObject({ url: '/acme/dashboard/case-system', permission: P.WORKSPACE_MANAGE });
    });

    it('adds Webhooks for admins only while this server has webhooks on', () => {
        const listed = (can: (p: string) => boolean, webhooksEnabled: boolean) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled: true, registrationEnabled: true, webhooksEnabled }), can);
        expect(names(listed(OWNER, false))).not.toContain('Webhooks');
        expect(names(listed(OWNER, true))).toEqual(['Members', 'Themes', 'Single sign-on', 'Case system', 'Webhooks', 'AI']);
        // behind workspace.manage, like the API
        expect(names(listed(MEMBER, true))).toEqual(['AI']);
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true, webhooksEnabled: true });
        expect(items.find((i) => i.key === 'webhooks')).toMatchObject({ url: '/acme/dashboard/webhooks', permission: P.WORKSPACE_MANAGE });
        expect(navItemForPath('/acme/dashboard/webhooks', items)?.name).toBe('Webhooks');
    });

    it('adds Lists for everyone who reads forms, only while this server takes options from lists', () => {
        const listed = (can: (p: string) => boolean, optionSourcesEnabled: boolean) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled: true, optionSourcesEnabled }), can);
        expect(names(listed(OWNER, false))).not.toContain('Lists');
        expect(names(listed(OWNER, true))).toEqual(['Members', 'Themes', 'Single sign-on', 'Lists', 'AI']);
        // reading forms is enough to open it; editing the lists needs form.edit, which the page checks
        expect(names(listed(holding(P.FORM_READ), true))).toEqual(['Lists', 'AI']);
        expect(names(listed(MEMBER, true))).toEqual(['Lists', 'AI']);
        expect(names(listed(holding(P.RESPONSE_READ), true))).toEqual(['AI']);
        expect(listed(OWNER, true).find((i) => i.key === 'lists')).toMatchObject({ url: '/acme/dashboard/lists', permission: P.FORM_READ });
    });

    it('titles the Lists page and keeps its item active', () => {
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true, optionSourcesEnabled: true });
        expect(navItemForPath('/acme/dashboard/lists', items)?.name).toBe('Lists');
        expect(items.filter((item) => isNavItemActive('/acme/dashboard/lists', item)).map((item) => item.name)).toEqual(['Lists']);
    });

    it('adds Reusable sections for everyone who reads forms, only while this server has the library', () => {
        const listed = (can: (p: string) => boolean, reusableSectionsEnabled: boolean) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled: true, reusableSectionsEnabled }), can);
        expect(names(listed(OWNER, false))).not.toContain('Reusable sections');
        expect(names(listed(OWNER, true))).toEqual(['Members', 'Themes', 'Single sign-on', 'Reusable sections', 'AI']);
        expect(names(listed(holding(P.FORM_READ), true))).toEqual(['Reusable sections', 'AI']);
        expect(names(listed(holding(P.RESPONSE_READ), true))).toEqual(['AI']);
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true, reusableSectionsEnabled: true });
        expect(items.find((i) => i.key === 'sections')).toMatchObject({ url: '/acme/dashboard/sections', permission: P.FORM_READ });
        expect(navItemForPath('/acme/dashboard/sections', items)?.name).toBe('Reusable sections');
    });

    it('adds Activity before AI for audit.read, only while this server has the page on', () => {
        const listed = (can: (p: string) => boolean, auditLogUiEnabled: boolean) => visibleNavItems(workspaceNavItems({ workspaceName: 'acme', t, can, ssoEnabled: true, auditLogUiEnabled }), can);
        const PRIVACY_OFFICER = holding(P.AUDIT_READ, P.FORM_READ, P.PRIVACY_MANAGE);
        expect(names(listed(OWNER, false))).not.toContain('AUDIT_LOG.NAV');
        expect(names(listed(OWNER, true))).toEqual(['Members', 'Themes', 'Single sign-on', 'AUDIT_LOG.NAV', 'AI']);
        // the Privacy officer holds audit.read and nothing that manages the workspace
        expect(names(listed(PRIVACY_OFFICER, true))).toEqual(['AUDIT_LOG.NAV', 'AI']);
        expect(names(listed(PRIVACY_OFFICER, false))).toEqual(['AI']);
        // an Editor holds no audit.read
        expect(names(listed(MEMBER, true))).toEqual(['AI']);
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true, auditLogUiEnabled: true });
        expect(items.find((i) => i.key === 'activity')).toMatchObject({ url: '/acme/dashboard/activity', permission: P.AUDIT_READ });
        expect(navItemForPath('/acme/dashboard/activity', items)?.name).toBe('AUDIT_LOG.NAV');
    });

    it('titles the Case system page and keeps its item active', () => {
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true, registrationEnabled: true });
        expect(navItemForPath('/acme/dashboard/case-system', items)?.name).toBe('Case system');
        expect(items.filter((item) => isNavItemActive('/acme/dashboard/case-system', item)).map((item) => item.name)).toEqual(['Case system']);
    });

    it('titles the Domains page "Domains" when SSO is off', () => {
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: false });
        expect(navItemForPath('/acme/dashboard/sso/domains', items)?.name).toBe('Domains');
    });

    it('does not light up AI on a route that merely starts with the same letters', () => {
        const items = workspaceNavItems({ workspaceName: 'acme', t, can: OWNER, ssoEnabled: true });
        expect(items.filter((item) => isNavItemActive('/acme/dashboard/ai-settings', item))).toEqual([]);
    });

    it('renders the items in order and highlights AI on its Memory tab', () => {
        pathname = '/acme/dashboard/ai/memory';
        render(<NavigationList navigationList={visible(OWNER)} />);
        // the rows are links now (the old test read the classes off the list item)
        const rows = screen.getAllByRole('link');
        expect(rows.map((row) => row.textContent)).toEqual(['Members', 'Themes', 'Single sign-on', 'AI']);
        expect(rows[3]).toHaveClass('bg-brand-tint', 'font-medium');
        expect(rows[3]).toHaveAttribute('aria-current', 'page');
        expect(rows.slice(0, 3).some((row) => row.classList.contains('bg-brand-tint'))).toBe(false);
        expect(rows.slice(0, 3).some((row) => row.hasAttribute('aria-current'))).toBe(false);
    });
});
