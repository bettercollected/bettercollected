'use client';

import React from 'react';

import { useTranslation } from 'react-i18next';

import { useHasConnectedApps } from '@app/components/connected-apps/connected-apps';
import RouteTabBar from '@app/components/ui/route-tab-bar';
import { useWorkspacePermissions } from '@app/lib/hooks/use-workspace-permissions';
import { aiTabs, workspaceSectionLabels } from '@app/lib/workspace-sections';
import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import { PageSurface } from '@app/components/ui/page-surface';

/**
 * The AI section: Profile, Memory, MCP and Settings, each its own route.
 * Only the tabs this member may use are rendered; a member who is not an admin sees MCP while they have AI apps
 * connected in this workspace (to see and revoke them).
 */
export default function AISectionLayout({ workspaceName, children }: { workspaceName: string; children: React.ReactNode }) {
    const { t } = useTranslation();
    const { can, ready } = useWorkspacePermissions();
    const mcpForMembers = useHasConnectedApps(ready && !can(WorkspacePermission.SECURITY_MANAGE));
    const tabs = aiTabs(workspaceName, can, { mcpForMembers }).map((tab) => ({ ...tab, label: t(tab.labelKey) }));

    return (
        <div className="flex min-w-0 flex-col">
            {/* Wait for the permissions, so admin tabs don't pop in after the rest. */}
            {!ready ? <div aria-hidden="true" className="mb-[38px] h-[45px] border-b border-app-edge-strong" /> : <RouteTabBar ariaLabel={t(workspaceSectionLabels.aiSections)} tabs={tabs} />}
            <PageSurface narrow>{children}</PageSurface>
        </div>
    );
}
