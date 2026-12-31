'use client';

import React, { useState } from 'react';

import { useTranslation } from 'react-i18next';

import SecretOnce from '@app/components/webhooks/secret-once';
import { useNewSecrets } from '@app/components/webhooks/use-new-secrets';
import { useWebhooksEnabled } from '@app/components/webhooks/use-webhooks-enabled';
import WebhookDeliveries from '@app/components/webhooks/webhook-deliveries';
import WebhookEditor from '@app/components/webhooks/webhook-editor';
import { useWorkspacePermissions } from '@app/lib/hooks/use-workspace-permissions';
import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import { Button } from '@app/shadcn/components/ui/button';
import { Switch } from '@app/shadcn/components/ui/switch';
import { selectForm } from '@app/store/forms/slice';
import { useAppSelector } from '@app/store/hooks';
import { selectWorkspace } from '@app/store/workspaces/slice';
import {
    Webhook,
    WebhookVariable,
    WebhookWithSecret,
    useDeleteWebhookMutation,
    useGetWebhookDetailQuery,
    useGetWebhookVariablesQuery,
    useGetWebhooksQuery,
    useRotateWebhookSecretMutation,
    useSendWebhookTestMutation,
    useStopOldWebhookSecretsMutation,
    useUpdateWebhookMutation
} from '@app/store/workspaces/webhooks-api';
import { andForget, errorCodeOf, errorKey, formatDateTime, sendsEveryQuestionByFormat } from '@app/utils/webhooks';

/**
 * The Settings tab's "Webhooks": owners and admins (workspace.manage) send the
 * answers of chosen questions to an https address of their own, while this
 * server has webhooks on, for forms built here. Editors who cannot manage
 * webhooks still see the deliveries. Renders nothing otherwise.
 */
export default function FormWebhooksSection() {
    const { enabled } = useWebhooksEnabled();
    const { can } = useWorkspacePermissions();
    const workspace = useAppSelector(selectWorkspace);
    const form = useAppSelector(selectForm);
    const provider = form?.settings?.provider;
    if (!enabled || !workspace?.id || !form?.formId || (provider && provider !== 'self')) return null;
    if (can(WorkspacePermission.WORKSPACE_MANAGE)) return <WebhooksSettings workspaceId={workspace.id} formId={form.formId} />;
    if (can(WorkspacePermission.FORM_EDIT)) return <WebhookDeliveries workspaceId={workspace.id} formId={form.formId} />;
    return null;
}

type Editing = { kind: 'add' } | { kind: 'edit'; id: string } | null;
type Pending = { kind: keyof typeof CONFIRM; id: string } | null;

/** What each button asks before it does anything, and the button that does it. */
const CONFIRM = {
    delete: { text: 'WEBHOOKS.LIST.CONFIRM_DELETE', button: 'WEBHOOKS.LIST.DELETE' },
    rotate: { text: 'WEBHOOKS.LIST.CONFIRM_ROTATE', button: 'WEBHOOKS.LIST.ROTATE' },
    stop: { text: 'WEBHOOKS.LIST.CONFIRM_STOP_OLD', button: 'WEBHOOKS.LIST.STOP_OLD' },
    switch: { text: 'WEBHOOKS.LIST.CONFIRM_SWITCH', button: 'WEBHOOKS.LIST.SWITCH_CONFIRM' }
} as const;

/** `headless`: inside a card's side sheet, which has the title and intro, and its own deliveries drawer. */
export function WebhooksSettings({ workspaceId, formId, headless = false }: { workspaceId: string; formId: string; headless?: boolean }) {
    const { t, i18n } = useTranslation('builder');
    const hooks = useGetWebhooksQuery({ workspaceId, formId });
    const variables = useGetWebhookVariablesQuery({ workspaceId, formId });
    const [update] = useUpdateWebhookMutation();
    const [remove] = useDeleteWebhookMutation();
    const [rotate] = useRotateWebhookSecretMutation();
    const [stopOld] = useStopOldWebhookSecretsMutation();
    const [sendTest] = useSendWebhookTestMutation();
    const [editing, setEditing] = useState<Editing>(null);
    const [pending, setPending] = useState<Pending>(null);
    const secrets = useNewSecrets(hooks.data);
    const [busy, setBusy] = useState<string | null>(null);
    const [message, setMessage] = useState<{ text: string; failed: boolean } | null>(null);

    const list = hooks.data ?? [];
    const loading = hooks.isLoading || variables.isLoading;
    const failed = hooks.isError || variables.isError;
    const say = (text: string, failedCall = false) => setMessage({ text, failed: failedCall });

    const run = async (id: string, call: () => Promise<any>, done?: (data: any) => void) => {
        setBusy(id);
        setMessage(null);
        const response = await call();
        setBusy(null);
        if (response.error) say(t(errorKey(errorCodeOf(response.error))), true);
        else done?.(response.data);
    };

    const toggle = (hook: Webhook, enabled: boolean) =>
        run(
            hook.id,
            () => update({ workspaceId, formId, webhookId: hook.id, body: { enabled } }),
            () => say(t(enabled ? 'WEBHOOKS.LIST.SWITCHED_ON' : 'WEBHOOKS.LIST.SWITCHED_OFF', { host: hook.host }))
        );

    const test = (hook: Webhook) =>
        run(
            hook.id,
            () => sendTest({ workspaceId, formId, webhookId: hook.id }),
            () => say(t('WEBHOOKS.LIST.TEST_QUEUED', { host: hook.host }))
        );

    const rotateSecret = (hook: Webhook) => {
        setPending(null);
        return run(
            hook.id,
            () => andForget(rotate({ workspaceId, formId, webhookId: hook.id })),
            (data: WebhookWithSecret) => secrets.show(data, data.secret, hook.host, true)
        );
    };

    const stopOldSecret = (hook: Webhook) => {
        setPending(null);
        return run(
            hook.id,
            () => stopOld({ workspaceId, formId, webhookId: hook.id }),
            () => say(t('WEBHOOKS.LIST.STOPPED_OLD', { host: hook.host }))
        );
    };

    const switchToSigned = (hook: Webhook) => {
        setPending(null);
        return run(
            hook.id,
            () => update({ workspaceId, formId, webhookId: hook.id, body: { format: 'envelope' } }),
            () => say(t('WEBHOOKS.LIST.SWITCHED', { host: hook.host }))
        );
    };

    const deleteHook = (hook: Webhook) => {
        setPending(null);
        return run(
            hook.id,
            () => remove({ workspaceId, formId, webhookId: hook.id }),
            () => {
                secrets.hide(hook.id);
                say(t('WEBHOOKS.LIST.DELETED', { host: hook.host }));
            }
        );
    };

    const confirmed = { delete: deleteHook, rotate: rotateSecret, stop: stopOldSecret, switch: switchToSigned };

    const editingHook = editing?.kind === 'edit' ? list.find((h) => h.id === editing.id) : undefined;

    return (
        <>
            <section className="flex flex-col gap-4" aria-labelledby={headless ? undefined : 'webhooks-title'} data-testid="webhooks-section">
                {!headless && (
                    <>
                        <h2 id="webhooks-title" className="text-xs font-semibold tracking-wide text-black-600 uppercase">
                            {t('WEBHOOKS.TITLE')}
                        </h2>
                        <p className="max-w-[62ch] text-sm leading-relaxed text-black-700">{t('WEBHOOKS.INTRO')}</p>
                    </>
                )}
                <p className="max-w-[62ch] rounded-md border border-app-edge bg-app-wash px-3 py-2 text-xs leading-relaxed text-black-700">{t('WEBHOOKS.NOTICE')}</p>

                {loading && <p className="text-sm text-black-600">{t('WEBHOOKS.LOADING')}</p>}
                {failed && (
                    <p role="alert" className="text-sm text-[#A83434]">
                        {t('WEBHOOKS.LOAD_ERROR')}
                    </p>
                )}

                <p role="status" className={message?.failed ? 'text-sm font-medium text-[#A83434]' : 'text-sm text-black-800'}>
                    {message?.text ?? ''}
                </p>

                {secrets.shown.map((secret) => (
                    <SecretOnce key={secret.value} secret={secret.value} name={secret.name} rotated={secret.rotated} onDone={() => secrets.hide(secret.of.id)} />
                ))}

                {!loading && !failed && (
                    <>
                        {list.length === 0 && editing?.kind !== 'add' && <p className="text-sm text-black-700">{t('WEBHOOKS.LIST.NONE')}</p>}
                        <ul className="flex flex-col gap-3" aria-label={t('WEBHOOKS.LIST.LABEL')}>
                            {list.map((hook) => {
                                const confirming = pending?.id === hook.id ? pending.kind : null;
                                return (
                                    <li key={hook.id} className="flex flex-col gap-3 rounded-lg border border-hairline-strong bg-white p-4" data-testid={`webhook-${hook.id}`}>
                                        {editing?.kind === 'edit' && editing.id === hook.id && editingHook ? (
                                            <EditWebhook
                                                workspaceId={workspaceId}
                                                formId={formId}
                                                hook={editingHook}
                                                variables={variables.data ?? []}
                                                onSaved={() => {
                                                    setEditing(null);
                                                    say(t('WEBHOOKS.LIST.SAVED', { host: hook.host }));
                                                }}
                                                onCancel={() => setEditing(null)}
                                            />
                                        ) : (
                                            <>
                                                <div className="flex flex-wrap items-center justify-between gap-3">
                                                    <div className="flex min-w-0 flex-col">
                                                        <span className="text-sm font-semibold break-all text-black-900">{hook.host}</span>
                                                        {hook.format && hook.format !== 'envelope' && (
                                                            <span className="mt-1 inline-flex w-fit rounded-full border border-app-edge-strong bg-app-wash px-2 py-0.5 text-xs font-medium text-black-800" data-testid={`webhook-format-${hook.id}`}>
                                                                {t(`WEBHOOKS.LIST.FORMAT_${hook.format.toUpperCase()}`)}
                                                            </span>
                                                        )}
                                                        <span className="text-xs text-black-600">
                                                            {sendsEveryQuestionByFormat(hook.format) || (hook.allQuestions && hook.fields.length === 0) ? t('WEBHOOKS.LIST.QUESTIONS_ALL') : t('WEBHOOKS.LIST.QUESTIONS', { count: hook.fields.length })}
                                                        </span>
                                                        {hook.condition && hook.condition.conditions.length > 0 && <span className="text-xs text-black-600">{t('ACTION_CONDITION.BADGE')}</span>}
                                                        {hook.previousSecretUntil && <span className="text-xs text-black-700">{t('WEBHOOKS.LIST.OLD_SECRET', { time: formatDateTime(hook.previousSecretUntil, i18n.language) })}</span>}
                                                    </div>
                                                    <div className="flex items-center gap-2">
                                                        <Switch
                                                            id={`webhook-on-${hook.id}`}
                                                            checked={hook.enabled}
                                                            disabled={busy === hook.id}
                                                            aria-label={t('WEBHOOKS.LIST.ENABLED_FOR', { host: hook.host })}
                                                            onCheckedChange={(checked) => toggle(hook, checked)}
                                                        />
                                                        <span className="text-sm text-black-800" aria-hidden="true">
                                                            {t(hook.enabled ? 'WEBHOOKS.LIST.ON' : 'WEBHOOKS.LIST.OFF')}
                                                        </span>
                                                    </div>
                                                </div>
                                                <div className="flex flex-wrap gap-2">
                                                    <Button type="button" variant="v2Button" size="sm" disabled={busy === hook.id} onClick={() => setEditing({ kind: 'edit', id: hook.id })} aria-label={t('WEBHOOKS.LIST.EDIT_NAMED', { host: hook.host })}>
                                                        {t('WEBHOOKS.LIST.EDIT')}
                                                    </Button>
                                                    <Button type="button" variant="v2Button" size="sm" isLoading={busy === hook.id} disabled={busy !== null} onClick={() => test(hook)} aria-label={t('WEBHOOKS.LIST.TEST_NAMED', { host: hook.host })}>
                                                        {t('WEBHOOKS.LIST.TEST')}
                                                    </Button>
                                                    {hook.format === 'legacy_list' && (
                                                        <Button
                                                            type="button"
                                                            variant="v2Button"
                                                            size="sm"
                                                            disabled={busy !== null}
                                                            onClick={() => setPending({ kind: 'switch', id: hook.id })}
                                                            aria-label={t('WEBHOOKS.LIST.SWITCH_NAMED', { host: hook.host })}
                                                        >
                                                            {t('WEBHOOKS.LIST.SWITCH')}
                                                        </Button>
                                                    )}
                                                    {hook.hasSecret !== false && (
                                                        <Button
                                                            type="button"
                                                            variant="v2Button"
                                                            size="sm"
                                                            disabled={busy !== null}
                                                            onClick={() => setPending({ kind: 'rotate', id: hook.id })}
                                                            aria-label={t('WEBHOOKS.LIST.ROTATE_NAMED', { host: hook.host })}
                                                        >
                                                            {t('WEBHOOKS.LIST.ROTATE')}
                                                        </Button>
                                                    )}
                                                    {hook.previousSecretUntil && (
                                                        <Button
                                                            type="button"
                                                            variant="v2Button"
                                                            size="sm"
                                                            disabled={busy !== null}
                                                            onClick={() => setPending({ kind: 'stop', id: hook.id })}
                                                            aria-label={t('WEBHOOKS.LIST.STOP_OLD_NAMED', { host: hook.host })}
                                                        >
                                                            {t('WEBHOOKS.LIST.STOP_OLD')}
                                                        </Button>
                                                    )}
                                                    <Button
                                                        type="button"
                                                        variant="dangerGhost"
                                                        size="sm"
                                                        disabled={busy !== null}
                                                        onClick={() => setPending({ kind: 'delete', id: hook.id })}
                                                        aria-label={t('WEBHOOKS.LIST.DELETE_NAMED', { host: hook.host })}
                                                    >
                                                        {t('WEBHOOKS.LIST.DELETE')}
                                                    </Button>
                                                </div>
                                                {confirming && (
                                                    <div role="alertdialog" aria-labelledby={`webhook-confirm-${hook.id}`} className="flex flex-col gap-2 rounded-md border border-[#E5B9B9] bg-[#FBEFEF] p-3">
                                                        <p id={`webhook-confirm-${hook.id}`} className="text-sm text-black-900">
                                                            {t(CONFIRM[confirming].text, { host: hook.host })}
                                                        </p>
                                                        <div className="flex flex-wrap gap-2">
                                                            <Button type="button" size="sm" variant={confirming === 'delete' ? 'danger' : 'primary'} onClick={() => confirmed[confirming](hook)}>
                                                                {t(CONFIRM[confirming].button)}
                                                            </Button>
                                                            <Button type="button" size="sm" variant="v2Button" onClick={() => setPending(null)}>
                                                                {t('WEBHOOKS.EDITOR.CANCEL')}
                                                            </Button>
                                                        </div>
                                                    </div>
                                                )}
                                            </>
                                        )}
                                    </li>
                                );
                            })}
                        </ul>

                        {editing?.kind === 'add' ? (
                            <WebhookEditor
                                workspaceId={workspaceId}
                                formId={formId}
                                variables={variables.data ?? []}
                                onCreated={(created) => {
                                    setEditing(null);
                                    secrets.show(created, created.secret, created.host, false);
                                }}
                                onSaved={() => setEditing(null)}
                                onCancel={() => setEditing(null)}
                            />
                        ) : (
                            <div>
                                <Button type="button" variant="v2Button" size="sm" onClick={() => setEditing({ kind: 'add' })} data-testid="webhook-add">
                                    {t('WEBHOOKS.LIST.ADD')}
                                </Button>
                            </div>
                        )}
                    </>
                )}
            </section>
            {!headless && <WebhookDeliveries workspaceId={workspaceId} formId={formId} />}
        </>
    );
}

/**
 * The editor of an existing webhook. The list never carries an address (it can
 * hold a token): this reads the owner-facing view, which opens it, and only
 * while the webhook is being edited.
 */
function EditWebhook({ workspaceId, formId, hook, variables, onSaved, onCancel }: { workspaceId: string; formId: string; hook: Webhook; variables: WebhookVariable[]; onSaved: () => void; onCancel: () => void }) {
    const { t } = useTranslation('builder');
    const detail = useGetWebhookDetailQuery({ workspaceId, formId, webhookId: hook.id });
    if (detail.isLoading) return <p className="text-sm text-black-600">{t('WEBHOOKS.LOADING')}</p>;
    return (
        <>
            {detail.isError && (
                <p role="alert" className="text-sm font-medium text-[#A83434]">
                    {t(errorKey(errorCodeOf(detail.error)))}
                </p>
            )}
            {/* a webhook whose address cannot be read is edited with the address left empty: entering it again repairs it */}
            <WebhookEditor workspaceId={workspaceId} formId={formId} variables={variables} webhook={detail.data ?? { ...hook, url: '' }} onCreated={() => undefined} onSaved={onSaved} onCancel={onCancel} />
        </>
    );
}
