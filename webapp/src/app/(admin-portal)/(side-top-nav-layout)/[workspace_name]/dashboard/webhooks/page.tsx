'use client';

import React, { useState } from 'react';

import { useTranslation } from 'react-i18next';

import { PageSurface } from '@app/components/ui/page-surface';
import DestinationsSection from '@app/components/webhooks/destinations-section';
import { useWebhooksEnabled } from '@app/components/webhooks/use-webhooks-enabled';
import { useWorkspacePermissions } from '@app/lib/hooks/use-workspace-permissions';
import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import { selectAuth } from '@app/store/auth/slice';
import { useAppDispatch, useAppSelector } from '@app/store/hooks';
import { WORKSPACE_PERMISSIONS_TAG, workspacesApi } from '@app/store/workspaces/api';
import { selectWorkspace } from '@app/store/workspaces/slice';

/**
 * Workspace page "Webhooks": the destinations its forms can share. Owners and
 * admins only (workspace.manage), and only while this server has webhooks on;
 * the sidebar item is hidden under the same two conditions.
 */
export default function WebhookDestinationsPage() {
    const workspace = useAppSelector(selectWorkspace);
    const auth = useAppSelector(selectAuth);
    // another person, or another workspace, starts afresh: nothing that was open or typed is theirs
    return (
        <PageSurface narrow>
            <Destinations key={`${workspace?.id} ${auth?.id}`} />
        </PageSurface>
    );
}

function Destinations() {
    const { t } = useTranslation('builder');
    const dispatch = useAppDispatch();
    const { can, ready, answered } = useWorkspacePermissions();
    const { enabled, isLoading, failed, refetch } = useWebhooksEnabled();
    // The permissions are read again whenever the window gets the focus. A failure of that proves nothing: the last
    // answer counts, or an open dialog would go with what was typed in it, and a new secret with nobody having seen it
    const [admin, setAdmin] = useState<boolean>();
    const mayManage = can(WorkspacePermission.WORKSPACE_MANAGE);
    if (answered && admin !== mayManage) setAdmin(mayManage);
    const tryAgain = () => {
        if (!answered) dispatch(workspacesApi.util.invalidateTags([WORKSPACE_PERMISSIONS_TAG]));
        if (failed) refetch();
    };

    const message = (text: string) => <p className="text-sm text-black-700">{text}</p>;
    if (isLoading || (!ready && admin === undefined)) return <p className="text-sm text-black-600">{t('WEBHOOKS.LOADING')}</p>;
    if (admin === false) return message(t('WEBHOOKS.DESTINATIONS.ONLY_ADMINS'));
    if (admin === undefined || failed)
        return (
            <p role="alert" className="text-sm text-bad">
                {t('WEBHOOKS.DESTINATIONS.LOAD_ERROR')}{' '}
                <button type="button" className="font-medium underline" onClick={tryAgain}>
                    {t('WEBHOOKS.DESTINATIONS.TRY_AGAIN')}
                </button>
            </p>
        );
    if (!enabled) return message(t('WEBHOOKS.ERROR.webhooks_off'));
    return <DestinationsSection />;
}
