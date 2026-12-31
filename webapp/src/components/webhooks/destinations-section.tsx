'use client';

import React, { useEffect, useRef, useState } from 'react';

import Link from 'next/link';

import { Plus, Webhook as WebhookIcon } from 'lucide-react';
import { useTranslation } from 'react-i18next';

import EmptyState from '@app/components/ui/empty-state';
import DestinationDialog from '@app/components/webhooks/destination-dialog';
import SecretOnce from '@app/components/webhooks/secret-once';
import { useNewSecrets } from '@app/components/webhooks/use-new-secrets';
import { Button } from '@app/shadcn/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@app/shadcn/components/ui/dialog';
import { useToast } from '@app/shadcn/components/ui/use-toast';
import { useAppSelector } from '@app/store/hooks';
import { selectWorkspace } from '@app/store/workspaces/slice';
import {
    SavedWebhookDestination,
    WebhookDestination,
    WebhookDestinationForm,
    useDeleteWebhookDestinationMutation,
    useGetWebhookDestinationsQuery,
    useRotateWebhookDestinationSecretMutation,
    useStopOldWebhookDestinationSecretsMutation
} from '@app/store/workspaces/webhooks-api';
import { formatDay } from '@app/utils/registration';
import { andForget, destinationErrorKey, errorCodeOf, formatDateTime } from '@app/utils/webhooks';

type Ask = { kind: 'rotate' | 'stop' | 'delete'; destination: WebhookDestination };

const ASK_TEXT = {
    rotate: { title: 'ROTATE_TITLE', text: 'ROTATE_TEXT', confirm: 'WEBHOOKS.LIST.ROTATE' },
    stop: { title: 'STOP_OLD_TITLE', text: 'STOP_OLD_TEXT', confirm: 'WEBHOOKS.LIST.STOP_OLD' },
    delete: { title: 'DELETE_TITLE', text: 'DELETE_TEXT', confirm: 'WEBHOOKS.DESTINATIONS.DELETE' }
} as const;

/**
 * Workspace page "Webhooks": the addresses, each with one signing secret, that
 * the workspace's forms can share. Admins add, change and delete them, and
 * replace a secret. One that a form still uses is not deleted: the forms are
 * named instead.
 */
export default function DestinationsSection() {
    const { t, i18n } = useTranslation('builder');
    const { toast } = useToast();
    const workspace = useAppSelector(selectWorkspace);
    const workspaceId: string | undefined = workspace?.id;
    const { data, isLoading, isError, refetch } = useGetWebhookDestinationsQuery(workspaceId as string, { skip: !workspaceId });
    const [rotate, { isLoading: rotating }] = useRotateWebhookDestinationSecretMutation();
    const [stopOld, { isLoading: stopping }] = useStopOldWebhookDestinationSecretsMutation();
    const [remove, { isLoading: deleting }] = useDeleteWebhookDestinationMutation();

    const [editing, setEditing] = useState<WebhookDestination | null>(null);
    const [dialogOpen, setDialogOpen] = useState(false);
    // what is asked stays while the dialog closes, so its words do not change on the way out
    const [ask, setAsk] = useState<Ask | null>(null);
    const [askOpen, setAskOpen] = useState(false);
    const [refusal, setRefusal] = useState<{ message?: string; forms?: WebhookDestinationForm[] }>({});
    const secrets = useNewSecrets(data);
    const busy = rotating || stopping || deleting;
    // open until the answer is there: it belongs to this question, and must not end up in one that was asked after it
    const closeAsk = () => {
        if (!busy) setAskOpen(false);
    };

    // where the focus goes when a dialog closes: to the button that opened it, or to the heading of the list when that
    // button is gone by then. Nowhere when a new secret is shown, as that notice takes the focus itself
    const heading = useRef<HTMLHeadingElement>(null);
    const focusNext = useRef<HTMLElement | null>(null);
    const closeAskButton = useRef<HTMLButtonElement>(null);
    const moveFocus = (event: Event) => {
        event.preventDefault();
        const next = focusNext.current;
        if (next) (next.isConnected ? next : heading.current)?.focus();
    };

    const openDialog = (opener: HTMLElement, destination: WebhookDestination | null) => {
        focusNext.current = opener;
        setEditing(destination);
        setDialogOpen(true);
    };
    const askFor = (opener: HTMLElement, kind: Ask['kind'], destination: WebhookDestination) => {
        focusNext.current = opener;
        setRefusal({});
        setAsk({ kind, destination });
        setAskOpen(true);
    };

    const showSecret = (saved: WebhookDestination, value: string, rotated: boolean) => {
        focusNext.current = null;
        secrets.show(saved, value, saved.name, rotated);
    };
    const hideSecret = (id: string) => {
        secrets.hide(id);
        heading.current?.focus();
    };

    const onSaved = (saved: SavedWebhookDestination) => {
        setDialogOpen(false);
        if (saved.secret) showSecret(saved, saved.secret, false);
        else toast({ description: t('WEBHOOKS.DESTINATIONS.SAVED', { name: saved.name }) });
    };

    const confirm = async () => {
        if (!ask || !workspaceId) return;
        const { kind, destination } = ask;
        const { id: destinationId, name } = destination;
        const call = { rotate, stop: stopOld, delete: remove }[kind];
        const response = await andForget<any>(call({ workspaceId, destinationId }));
        if (response.error) {
            const code = errorCodeOf(response.error);
            const forms = response.error.data?.forms;
            // a form chose it after this page was loaded
            if (code === 'destination_in_use' && Array.isArray(forms) && forms.length > 0) setRefusal({ forms });
            else setRefusal({ message: t(destinationErrorKey(code)) });
            return;
        }
        setAskOpen(false);
        if (kind === 'rotate') {
            showSecret(response.data, response.data.secret, true);
            return;
        }
        // the button that was pressed goes away with what it was for
        focusNext.current = heading.current;
        if (kind === 'delete') secrets.hide(destinationId);
        toast({ description: t(kind === 'stop' ? 'WEBHOOKS.DESTINATIONS.STOPPED_OLD' : 'WEBHOOKS.DESTINATIONS.DELETED', { name }) });
    };

    const formLink = (form: WebhookDestinationForm) => (
        <Link href={`/${workspace?.workspaceName}/dashboard/forms/${encodeURIComponent(form.formId)}/settings/automations?panel=webhooks`} className="break-words underline underline-offset-2">
            {form.title || t('WEBHOOKS.DESTINATIONS.UNTITLED_FORM')}
        </Link>
    );

    const inUse = ask?.kind === 'delete' ? (refusal.forms ?? ask.destination.forms) : [];
    // A refused delete takes the confirm button away with the rest of the
    // question: the focus goes to the button that is left, and the reason is
    // announced once (the list replaced what was there).
    useEffect(() => {
        if (refusal.forms) closeAskButton.current?.focus();
    }, [refusal.forms]);
    const text = ask ? ASK_TEXT[ask.kind] : ASK_TEXT.rotate;
    const askTitle = t(`WEBHOOKS.DESTINATIONS.${inUse.length > 0 ? 'IN_USE_TITLE' : text.title}`, { name: ask?.destination.name });

    return (
        <div className="flex w-full flex-col gap-6">
            <div className="flex flex-col gap-3">
                <p className="max-w-[62ch] text-sm leading-relaxed text-black-700">{t('WEBHOOKS.DESTINATIONS.INTRO')}</p>
                <p className="max-w-[62ch] rounded-md border border-app-edge bg-app-wash px-3 py-2 text-xs leading-relaxed text-black-700">{t('WEBHOOKS.DESTINATIONS.NOTICE')}</p>
            </div>

            <section className="flex flex-col gap-3" aria-labelledby="webhook-destinations-title" data-testid="webhook-destinations">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <h2 id="webhook-destinations-title" ref={heading} tabIndex={-1} className="text-sm font-semibold text-black-900 outline-hidden">
                        {t('WEBHOOKS.DESTINATIONS.TITLE')}
                    </h2>
                    <Button type="button" variant="v2Button" icon={<Plus className="h-4 w-4" aria-hidden="true" />} onClick={(event) => openDialog(event.currentTarget, null)}>
                        {t('WEBHOOKS.DESTINATIONS.ADD')}
                    </Button>
                </div>

                {secrets.shown.map((secret) => (
                    <SecretOnce key={secret.value} secret={secret.value} name={secret.name} rotated={secret.rotated} onDone={() => hideSecret(secret.of.id)} />
                ))}

                {isLoading && <p className="text-sm text-black-600">{t('WEBHOOKS.LOADING')}</p>}
                {isError && (
                    <p role="alert" className="text-sm text-bad">
                        {t('WEBHOOKS.DESTINATIONS.LOAD_ERROR')}{' '}
                        <button type="button" className="font-medium underline" onClick={() => refetch()}>
                            {t('WEBHOOKS.DESTINATIONS.TRY_AGAIN')}
                        </button>
                    </p>
                )}
                {!isLoading && !isError && data && data.length === 0 && <EmptyState headingLevel={3} title={t('WEBHOOKS.DESTINATIONS.EMPTY_TITLE')} description={t('WEBHOOKS.DESTINATIONS.EMPTY_TEXT')} />}
                {data && data.length > 0 && (
                    <ul className="flex flex-col gap-3" aria-label={t('WEBHOOKS.DESTINATIONS.TITLE')}>
                        {data.map((destination) => (
                            <li key={destination.id} className="flex flex-wrap items-start justify-between gap-3 rounded border border-hairline-strong bg-white p-4" data-testid={`webhook-destination-${destination.id}`}>
                                <div className="flex min-w-0 flex-col gap-1">
                                    <div className="flex items-center gap-2">
                                        <WebhookIcon className="h-4 w-4 shrink-0 text-black-600" aria-hidden="true" />
                                        <h3 className="min-w-0 text-sm font-semibold break-words text-black-900">{destination.name}</h3>
                                    </div>
                                    <dl className="grid gap-x-6 gap-y-0.5 text-xs text-black-700 sm:grid-cols-[max-content_1fr]">
                                        <dt className="font-medium text-black-600">{t('WEBHOOKS.DESTINATIONS.HOST')}</dt>
                                        <dd className="break-all">{destination.host}</dd>
                                        <dt className="font-medium text-black-600">{t('WEBHOOKS.SECRET.LABEL')}</dt>
                                        <dd>
                                            {t('WEBHOOKS.SECRET.SET_ON', { date: formatDay(destination.secretSetAt, i18n.language) })}
                                            {destination.previousSecretUntil && ` ${t('WEBHOOKS.LIST.OLD_SECRET', { time: formatDateTime(destination.previousSecretUntil, i18n.language) })}`}
                                        </dd>
                                        <dt className="font-medium text-black-600">{t('WEBHOOKS.DESTINATIONS.USED_BY')}</dt>
                                        <dd className="min-w-0">
                                            {destination.forms.length === 0 && t('WEBHOOKS.DESTINATIONS.UNUSED')}
                                            {destination.forms.map((form, index) => (
                                                <React.Fragment key={form.formId}>
                                                    {index > 0 && ', '}
                                                    {formLink(form)}
                                                </React.Fragment>
                                            ))}
                                        </dd>
                                    </dl>
                                </div>
                                <div className="flex flex-wrap gap-2">
                                    <Button type="button" variant="v2Button" size="sm" aria-label={t('WEBHOOKS.DESTINATIONS.EDIT_NAMED', { name: destination.name })} onClick={(event) => openDialog(event.currentTarget, destination)}>
                                        {t('WEBHOOKS.DESTINATIONS.EDIT')}
                                    </Button>
                                    <Button type="button" variant="v2Button" size="sm" aria-label={t('WEBHOOKS.DESTINATIONS.ROTATE_NAMED', { name: destination.name })} onClick={(event) => askFor(event.currentTarget, 'rotate', destination)}>
                                        {t('WEBHOOKS.LIST.ROTATE')}
                                    </Button>
                                    {destination.previousSecretUntil && (
                                        <Button type="button" variant="v2Button" size="sm" aria-label={t('WEBHOOKS.DESTINATIONS.STOP_OLD_NAMED', { name: destination.name })} onClick={(event) => askFor(event.currentTarget, 'stop', destination)}>
                                            {t('WEBHOOKS.LIST.STOP_OLD')}
                                        </Button>
                                    )}
                                    <Button type="button" variant="dangerGhost" size="sm" aria-label={t('WEBHOOKS.DESTINATIONS.DELETE_NAMED', { name: destination.name })} onClick={(event) => askFor(event.currentTarget, 'delete', destination)}>
                                        {t('WEBHOOKS.DESTINATIONS.DELETE')}
                                    </Button>
                                </div>
                            </li>
                        ))}
                    </ul>
                )}
            </section>

            <DestinationDialog open={dialogOpen} onOpenChange={setDialogOpen} onCloseAutoFocus={moveFocus} workspaceId={workspaceId as string} destination={editing} onSaved={onSaved} />

            <Dialog open={askOpen} onOpenChange={closeAsk}>
                <DialogContent className="max-h-[92dvh] max-w-md overflow-y-auto bg-white" title={askTitle} onClickCloseIcon={closeAsk} onCloseAutoFocus={moveFocus}>
                    <DialogHeader>
                        <DialogTitle>{askTitle}</DialogTitle>
                        <DialogDescription>{inUse.length > 0 ? t('WEBHOOKS.DESTINATIONS.IN_USE_TEXT', { count: inUse.length }) : t(`WEBHOOKS.DESTINATIONS.${text.text}`)}</DialogDescription>
                    </DialogHeader>
                    {inUse.length > 0 && (
                        <ul className="flex list-disc flex-col gap-1 pl-5 text-sm text-black-900" data-testid="webhook-destination-in-use">
                            {inUse.map((form) => (
                                <li key={form.formId}>{formLink(form)}</li>
                            ))}
                        </ul>
                    )}
                    {refusal.forms && (
                        <p role="alert" className="sr-only">
                            {t('WEBHOOKS.DESTINATIONS.IN_USE_TEXT', { count: inUse.length })}
                        </p>
                    )}
                    {refusal.message && (
                        <p role="alert" className="rounded-md bg-bad-tint px-3 py-2 text-sm text-bad">
                            {refusal.message}
                        </p>
                    )}
                    <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                        <Button ref={closeAskButton} type="button" variant="v2Button" disabled={busy} onClick={closeAsk}>
                            {t(inUse.length > 0 ? 'WEBHOOKS.DESTINATIONS.CLOSE' : 'WEBHOOKS.EDITOR.CANCEL')}
                        </Button>
                        {inUse.length === 0 && (
                            <Button type="button" variant={ask?.kind === 'delete' ? 'danger' : 'primary'} isLoading={busy} onClick={confirm}>
                                {t(text.confirm)}
                            </Button>
                        )}
                    </div>
                </DialogContent>
            </Dialog>
        </div>
    );
}
