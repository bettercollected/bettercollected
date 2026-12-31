import { useAppSelector } from '@app/store/hooks';
import { selectWorkspace } from '@app/store/workspaces/slice';
import { useGetWebhooksStatusQuery } from '@app/store/workspaces/webhooks-api';

/**
 * Whether this server has webhooks on (`GET /workspaces/{id}/webhooks/status`).
 * Every webhook screen is hidden while it is false, and while the answer has
 * not arrived. `failed`: it could not be asked, so nothing is known.
 */
export function useWebhooksEnabled() {
    const workspace = useAppSelector(selectWorkspace);
    const { data, isLoading, isError, refetch } = useGetWebhooksStatusQuery(workspace?.id as string, { skip: !workspace?.id });
    return { enabled: data?.enabled === true, isLoading, failed: !!isError && !data, refetch };
}
