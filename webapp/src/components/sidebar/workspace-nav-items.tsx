import React from 'react';

import MembersIcon from '@Components/icons/members';
import { Blocks, Code2, ListChecks, LockKeyhole, Palette, ScrollText, SendToBack, ShieldCheck, ShieldHalf, Sparkles, Webhook } from 'lucide-react';

import { members } from '@app/constants/locales/members';
import { Can, dashboardUrl, defaultAiTabUrl, workspaceSectionLabels, workspaceSectionUrls } from '@app/lib/workspace-sections';
import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import { INavbarItem } from '@app/models/props/navbar';

interface WorkspaceNavOptions {
    workspaceName?: string;
    t: (key: string) => string;
    can: Can;
    ssoEnabled: boolean;
    /** Sending submissions to a case system is on for this server. */
    registrationEnabled?: boolean;
    /** Webhooks are on for this server (the page of the workspace's webhook destinations). */
    webhooksEnabled?: boolean;
    /** Options from workspace lists are on for this server (the lists page). */
    optionSourcesEnabled?: boolean;
    /** The library of reusable sections is on for this server (the sections page). */
    reusableSectionsEnabled?: boolean;
    /** Embedding forms in other sites is on for this server. */
    embedEnabled?: boolean;
    /** The automatic spam check is on for this server (its CAPTCHA_ENABLED): the Spam protection page. */
    captchaEnabled?: boolean;
    /** The Activity page is on for this server (its AUDIT_LOG_UI_ENABLED); who sees it is audit.read. */
    auditLogUiEnabled?: boolean;
}

/**
 * The sidebar's Workspace group: Members, Themes, Single sign-on, Case system
 * (only while this server sends to case systems), Webhooks (only while it has webhooks on), Embedding (only while this
 * server has embedding on), Spam protection (only while it has the spam check on), AI. The
 * drawer hides an item from members without its permission (the API refuses
 * them anyway); AI has no permission, every member has Memory and Settings.
 */
export function workspaceNavItems({ workspaceName, t, can, ssoEnabled, registrationEnabled = false, webhooksEnabled = false, optionSourcesEnabled = false, reusableSectionsEnabled = false, embedEnabled = false, captchaEnabled = false, auditLogUiEnabled = false }: WorkspaceNavOptions): Array<INavbarItem> {
    const base = dashboardUrl(workspaceName);
    const urls = workspaceSectionUrls(workspaceName);
    const iconClass = 'h-5 w-5 stroke-2';

    return [
        {
            key: 'members',
            name: t(members.default),
            url: `${base}/members`,
            permission: WorkspacePermission.MEMBERS_MANAGE,
            icon: <MembersIcon />
        },
        {
            key: 'themes',
            name: t(workspaceSectionLabels.themes),
            url: `${base}/themes`,
            permission: WorkspacePermission.WORKSPACE_MANAGE,
            icon: <Palette className={iconClass} />
        },
        // Single sign-on with its Domains tab. Without SSO on this instance
        // the section is only the verified domains, and is named for them.
        ssoEnabled
            ? {
                  key: 'sso',
                  name: t(workspaceSectionLabels.sso),
                  url: urls.sso,
                  permission: WorkspacePermission.SECURITY_MANAGE,
                  icon: <LockKeyhole className={iconClass} />
              }
            : {
                  key: 'domains',
                  name: t(workspaceSectionLabels.domains),
                  url: urls.domains,
                  activePath: urls.sso,
                  permission: WorkspacePermission.SECURITY_MANAGE,
                  icon: <ShieldCheck className={iconClass} />
              },
        ...(registrationEnabled
            ? [
                  {
                      key: 'case-system',
                      name: t(workspaceSectionLabels.caseSystem),
                      url: urls.caseSystem,
                      permission: WorkspacePermission.WORKSPACE_MANAGE,
                      icon: <SendToBack className={iconClass} />
                  }
              ]
            : []),
        // Webhook destinations (an address and a signing secret forms can share): only while this server has webhooks on.
        ...(webhooksEnabled
            ? [
                  {
                      key: 'webhooks',
                      name: t(workspaceSectionLabels.webhooks),
                      url: urls.webhooks,
                      permission: WorkspacePermission.WORKSPACE_MANAGE,
                      icon: <Webhook className={iconClass} />
                  }
              ]
            : []),
        // Lists (reference data for choice questions): only while this server takes
        // options from lists; whoever reads forms may open it, editing needs form.edit.
        ...(optionSourcesEnabled
            ? [
                  {
                      key: 'lists',
                      name: t(workspaceSectionLabels.lists),
                      url: urls.lists,
                      permission: WorkspacePermission.FORM_READ,
                      icon: <ListChecks className={iconClass} />
                  }
              ]
            : []),
        // Reusable sections (groups of questions saved once and copied into forms): only while this
        // server has the library; whoever reads forms may open it, changing it needs form.edit.
        ...(reusableSectionsEnabled
            ? [
                  {
                      key: 'sections',
                      name: t(workspaceSectionLabels.sections),
                      url: urls.sections,
                      permission: WorkspacePermission.FORM_READ,
                      icon: <Blocks className={iconClass} />
                  }
              ]
            : []),
        ...(embedEnabled
            ? [
                  {
                      key: 'embedding',
                      name: t(workspaceSectionLabels.embedding),
                      url: urls.embedding,
                      permission: WorkspacePermission.WORKSPACE_MANAGE,
                      icon: <Code2 className={iconClass} />
                  }
              ]
            : []),
        // Spam protection (the workspace default of the automatic spam check): only while this server has it on.
        ...(captchaEnabled
            ? [
                  {
                      key: 'spam-protection',
                      name: t(workspaceSectionLabels.spamCheck),
                      url: urls.spamCheck,
                      permission: WorkspacePermission.WORKSPACE_MANAGE,
                      icon: <ShieldHalf className={iconClass} />
                  }
              ]
            : []),
        // Activity (who changed what): only while this server has the page on; the sidebar offers it to audit.read
        // (Owner, Admin, Privacy officer).
        ...(auditLogUiEnabled
            ? [
                  {
                      key: 'activity',
                      name: t('AUDIT_LOG.NAV'),
                      url: `${base}/activity`,
                      permission: WorkspacePermission.AUDIT_READ,
                      icon: <ScrollText className={iconClass} />
                  }
              ]
            : []),
        {
            // Opens the first tab this member may use: Profile for those who
            // manage AI, Memory for everyone else.
            key: 'ai',
            name: t(workspaceSectionLabels.ai),
            url: defaultAiTabUrl(workspaceName, can),
            activePath: urls.ai,
            icon: <Sparkles className={iconClass} />
        }
    ];
}
