import type { LogicCondition, LogicalOperator } from '@app/models/types/form-builder-shared';
import { workspacesApi } from '@app/store/workspaces/api';

/**
 * When an action (a webhook or an email action) runs: the form's logic
 * conditions, evaluated by the server on the submitted answers. No condition,
 * or null: every submission.
 */
export interface ActionCondition {
    operator: LogicalOperator | 'AND' | 'OR';
    conditions: LogicCondition[];
}

// Sending a form's submissions to an https address of the workspace's own
// (docs/webhooks.md). Every call is `/workspaces/{id}/forms/{form}/webhooks...`.
// A generated signing secret comes back once, from the call that generated it;
// no other response carries one, only `hasSecret`. One a person entered is never
// sent back.

export interface WebhookField {
    source: string;
    key: string;
}

/**
 * How a webhook's body looks. `envelope` is the signed body every webhook made
 * here has. The other three belong to built-in actions that moved into webhooks:
 * `legacy_list` (the plain list of questions and answers, now signed too),
 * `slack` and `discord` (their own messages). They send every question, and a
 * person can only move `legacy_list` to `envelope`.
 */
export type WebhookFormat = 'envelope' | 'legacy_list' | 'slack' | 'discord';

/** What the list shows: the host, never the address (it can hold a token). */
export interface Webhook {
    id: string;
    host: string;
    /** The workspace's destination its address and secret come from; none: it has its own. */
    destination?: { id: string; name: string } | null;
    enabled: boolean;
    fields: WebhookField[];
    /** Missing on a server older than 4.4: the signed envelope. */
    format?: WebhookFormat;
    /** An envelope webhook that sends every question the form has. */
    allQuestions?: boolean;
    /** An envelope webhook whose deliveries also name the workspace, the form and the questions. Missing on an older server: off. */
    sendContext?: boolean;
    condition?: ActionCondition | null;
    hasSecret: boolean;
    secretSetAt?: string | null;
    /** Until when a secret this webhook itself had before still counts (a destination's own are on the workspace's page). */
    previousSecretUntil?: string | null;
    createdAt?: string | null;
    updatedAt?: string | null;
}

/** The owner-facing view of one webhook: the only read that carries the address, to edit it. None for one that uses a destination. */
export interface WebhookDetail extends Webhook {
    url?: string | null;
}

/** An answer that generated a secret: the only place it is. */
export interface WebhookWithSecret extends Webhook {
    secret: string;
}

/** The answer to a create or a change: with a secret only when the server generated one. */
export type SavedWebhook = Webhook & { secret?: string };

export interface WebhookInput {
    /** An address of its own, or `destinationId`: one of the two. */
    url?: string;
    destinationId?: string;
    /** The signing secret to use with an address of its own. Left out: one is generated, or the present one stays. */
    secret?: string;
    fields?: Array<{ source: string; key?: string | null }>;
    enabled?: boolean;
    /** null removes the condition; leaving it out keeps it */
    condition?: ActionCondition | null;
    /** The only change a person can make: from `legacy_list` to the signed `envelope`. */
    format?: 'envelope';
    /** The signed envelope only; a new webhook has it on unless this says otherwise. */
    sendContext?: boolean;
}

export interface WebhookVariable {
    source: string;
    label: string;
    type: string;
    supported: boolean;
    /** Why a question is greyed out: `file_not_sent`, `type_not_supported`, ... */
    reason?: string | null;
}

export type DeliveryStatus = 'pending' | 'in_progress' | 'retrying' | 'delivered' | 'failed' | 'cancelled';

/** Ids, codes and timings only: a delivery never carries answer content. */
export interface WebhookDelivery {
    id: string;
    actionType: string;
    webhookId: string;
    host?: string | null;
    event: 'submission' | 'test' | string;
    responseId?: string | null;
    status: DeliveryStatus;
    attempts: number;
    lastErrorCode?: string | null;
    lastHttpStatus?: number | null;
    lastDurationMs?: number | null;
    /** The receiver refused the secret in use and accepted one it replaced. */
    previousSecretUsed?: boolean;
    firstAttemptAt?: string | null;
    lastAttemptAt?: string | null;
    nextAttemptAt?: string | null;
    finishedAt?: string | null;
    createdAt?: string | null;
}

export interface WebhookDeliveryPage {
    items: WebhookDelivery[];
    total: number;
}

export interface WebhookAuditEntry {
    id: string;
    webhookId: string;
    event: string;
    actorId?: string | null;
    changed: string[];
    host?: string | null;
    createdAt?: string | null;
}

export interface WebhookDeliveriesQuery {
    workspaceId: string;
    formId: string;
    status?: DeliveryStatus[];
    limit?: number;
    offset?: number;
}

// A destination: an address and one signing secret the workspace keeps for its
// forms' webhooks. Every call is `/workspaces/{id}/webhooks/destinations...`.

export interface WebhookDestinationForm {
    formId: string;
    title?: string | null;
}

/** What the list shows: the host, never the address. */
export interface WebhookDestination {
    id: string;
    name: string;
    host: string;
    /** The forms with a webhook that uses it. */
    forms: WebhookDestinationForm[];
    secretSetAt?: string | null;
    /** Until when a secret it had before still counts. */
    previousSecretUntil?: string | null;
    createdAt?: string | null;
    updatedAt?: string | null;
}

/** The only read that carries the address, to edit it. */
export interface WebhookDestinationDetail extends WebhookDestination {
    url: string;
}

/** The answer to a create or a rotation: with a secret only when the server generated one. */
export type SavedWebhookDestination = WebhookDestination & { secret?: string };

export interface WebhookDestinationInput {
    name?: string;
    url?: string;
    secret?: string;
}

type FormKey = { workspaceId: string; formId: string };
type DestinationKey = { workspaceId: string; destinationId: string };

const WEBHOOKS_TAG = 'WEBHOOKS_TAG';
const DELIVERIES_TAG = 'WEBHOOK_DELIVERIES_TAG';
const AUDIT_TAG = 'WEBHOOK_AUDIT_TAG';
const DESTINATIONS_TAG = 'WEBHOOK_DESTINATIONS_TAG';

// A form's webhook shows the host and the name of its destination, and a destination the forms that use it: a change
// to one refreshes the other.
const WEBHOOK_CHANGED = [WEBHOOKS_TAG, AUDIT_TAG, DESTINATIONS_TAG] as const;
const DESTINATION_CHANGED = [DESTINATIONS_TAG, WEBHOOKS_TAG] as const;

const destinationUrl = ({ workspaceId, destinationId }: DestinationKey) => `/workspaces/${workspaceId}/webhooks/destinations/${encodeURIComponent(destinationId)}`;

export const webhooksApi = workspacesApi.enhanceEndpoints({ addTagTypes: [WEBHOOKS_TAG, DELIVERIES_TAG, AUDIT_TAG, DESTINATIONS_TAG] }).injectEndpoints({
    endpoints: (builder) => ({
        // Any member may ask; false hides every webhook screen.
        getWebhooksStatus: builder.query<{ enabled: boolean }, string>({
            query: (workspaceId) => ({ url: `/workspaces/${workspaceId}/webhooks/status`, method: 'GET' })
        }),
        getWebhooks: builder.query<Webhook[], FormKey>({
            query: ({ workspaceId, formId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks`, method: 'GET' }),
            providesTags: [WEBHOOKS_TAG]
        }),
        getWebhookDetail: builder.query<WebhookDetail, FormKey & { webhookId: string }>({
            query: ({ workspaceId, formId, webhookId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/${webhookId}/detail`, method: 'GET' }),
            providesTags: [WEBHOOKS_TAG]
        }),
        getWebhookVariables: builder.query<WebhookVariable[], FormKey>({
            query: ({ workspaceId, formId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/variables`, method: 'GET' })
        }),
        createWebhook: builder.mutation<SavedWebhook, FormKey & { body: WebhookInput }>({
            query: ({ workspaceId, formId, body }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks`, method: 'POST', body }),
            invalidatesTags: [...WEBHOOK_CHANGED]
        }),
        updateWebhook: builder.mutation<SavedWebhook, FormKey & { webhookId: string; body: WebhookInput }>({
            query: ({ workspaceId, formId, webhookId, body }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/${webhookId}`, method: 'PATCH', body }),
            invalidatesTags: [...WEBHOOK_CHANGED]
        }),
        deleteWebhook: builder.mutation<void, FormKey & { webhookId: string }>({
            query: ({ workspaceId, formId, webhookId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/${webhookId}`, method: 'DELETE' }),
            invalidatesTags: [...WEBHOOK_CHANGED]
        }),
        rotateWebhookSecret: builder.mutation<WebhookWithSecret, FormKey & { webhookId: string }>({
            query: ({ workspaceId, formId, webhookId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/${webhookId}/rotate-secret`, method: 'POST' }),
            invalidatesTags: [...WEBHOOK_CHANGED]
        }),
        // From now on only the secret in use counts.
        stopOldWebhookSecrets: builder.mutation<Webhook, FormKey & { webhookId: string }>({
            query: ({ workspaceId, formId, webhookId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/${webhookId}/stop-old-secrets`, method: 'POST' }),
            invalidatesTags: [...WEBHOOK_CHANGED]
        }),
        // A real, signed delivery of sample data (owners and admins; 429 after 5 a minute).
        sendWebhookTest: builder.mutation<WebhookDelivery, FormKey & { webhookId: string }>({
            query: ({ workspaceId, formId, webhookId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/${webhookId}/test`, method: 'POST' }),
            invalidatesTags: [DELIVERIES_TAG]
        }),
        getWebhookDeliveries: builder.query<WebhookDeliveryPage, WebhookDeliveriesQuery>({
            query: ({ workspaceId, formId, status = [], limit = 20, offset = 0 }) => {
                const params = new URLSearchParams();
                status.forEach((value) => params.append('status', value));
                params.set('limit', String(limit));
                params.set('offset', String(offset));
                return { url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/deliveries?${params.toString()}`, method: 'GET' };
            },
            providesTags: [DELIVERIES_TAG]
        }),
        getWebhookAudit: builder.query<WebhookAuditEntry[], FormKey>({
            query: ({ workspaceId, formId }) => ({ url: `/workspaces/${workspaceId}/forms/${formId}/webhooks/audit`, method: 'GET' }),
            providesTags: [AUDIT_TAG]
        }),
        getWebhookDestinations: builder.query<WebhookDestination[], string>({
            query: (workspaceId) => ({ url: `/workspaces/${workspaceId}/webhooks/destinations`, method: 'GET' }),
            providesTags: [DESTINATIONS_TAG]
        }),
        getWebhookDestination: builder.query<WebhookDestinationDetail, DestinationKey>({
            query: (key) => ({ url: destinationUrl(key), method: 'GET' }),
            providesTags: [DESTINATIONS_TAG]
        }),
        createWebhookDestination: builder.mutation<SavedWebhookDestination, { workspaceId: string; body: WebhookDestinationInput }>({
            query: ({ workspaceId, body }) => ({ url: `/workspaces/${workspaceId}/webhooks/destinations`, method: 'POST', body }),
            invalidatesTags: [...DESTINATION_CHANGED]
        }),
        updateWebhookDestination: builder.mutation<WebhookDestination, DestinationKey & { body: WebhookDestinationInput }>({
            query: ({ body, ...key }) => ({ url: destinationUrl(key), method: 'PATCH', body }),
            invalidatesTags: [...DESTINATION_CHANGED]
        }),
        rotateWebhookDestinationSecret: builder.mutation<SavedWebhookDestination, DestinationKey>({
            query: (key) => ({ url: `${destinationUrl(key)}/rotate-secret`, method: 'POST' }),
            invalidatesTags: [...DESTINATION_CHANGED]
        }),
        stopOldWebhookDestinationSecrets: builder.mutation<WebhookDestination, DestinationKey>({
            query: (key) => ({ url: `${destinationUrl(key)}/stop-old-secrets`, method: 'POST' }),
            invalidatesTags: [...DESTINATION_CHANGED]
        }),
        // 409 `destination_in_use` with `forms` while a form uses it.
        deleteWebhookDestination: builder.mutation<void, DestinationKey>({
            query: (key) => ({ url: destinationUrl(key), method: 'DELETE' }),
            invalidatesTags: [...DESTINATION_CHANGED]
        })
    })
});

export const {
    useGetWebhooksStatusQuery,
    useGetWebhooksQuery,
    useGetWebhookDetailQuery,
    useGetWebhookVariablesQuery,
    useCreateWebhookMutation,
    useUpdateWebhookMutation,
    useDeleteWebhookMutation,
    useRotateWebhookSecretMutation,
    useStopOldWebhookSecretsMutation,
    useSendWebhookTestMutation,
    useGetWebhookDeliveriesQuery,
    useGetWebhookAuditQuery,
    useGetWebhookDestinationsQuery,
    useGetWebhookDestinationQuery,
    useCreateWebhookDestinationMutation,
    useUpdateWebhookDestinationMutation,
    useRotateWebhookDestinationSecretMutation,
    useStopOldWebhookDestinationSecretsMutation,
    useDeleteWebhookDestinationMutation
} = webhooksApi;
