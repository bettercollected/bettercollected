'use client';

import React, { FormEvent, useRef, useState } from 'react';

import { useTranslation } from 'react-i18next';

import { Field, inputClass } from '@app/components/registration/field';
import OwnSecretField from '@app/components/webhooks/own-secret-field';
import { Button } from '@app/shadcn/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@app/shadcn/components/ui/dialog';
import { SavedWebhookDestination, WebhookDestination, WebhookDestinationInput, useCreateWebhookDestinationMutation, useGetWebhookDestinationQuery, useUpdateWebhookDestinationMutation } from '@app/store/workspaces/webhooks-api';
import { andForget, destinationErrorKey, errorCodeOf, errorField, hostOf, isValidSecret, readErrorCode, urlProblem, urlProblemKey } from '@app/utils/webhooks';

type FieldName = 'name' | 'url' | 'secret';
const FIELD_ORDER: FieldName[] = ['name', 'url', 'secret'];

interface FormProps {
    workspaceId: string;
    /** The destination being edited; none to add one. */
    destination?: WebhookDestination | null;
    /** With a `secret` when the server generated one. */
    onSaved: (saved: SavedWebhookDestination) => void;
    /** Whether a request is under way. */
    onSaving: (saving: boolean) => void;
    onCancel: () => void;
}

interface DialogProps {
    open: boolean;
    onOpenChange: (open: boolean) => void;
    /** Says where the focus goes once the dialog is gone. */
    onCloseAutoFocus: (event: Event) => void;
}

/**
 * Adds or edits a destination of the workspace: its name, its address and,
 * if one is chosen by hand, its signing secret. The form lives only while the
 * dialog is open, so what was typed (the secret above all) is gone when it closes.
 */
export default function DestinationDialog({ open, onOpenChange, onCloseAutoFocus, workspaceId, destination, onSaved }: Omit<FormProps, 'onSaving' | 'onCancel'> & DialogProps) {
    const { t } = useTranslation('builder');
    const title = destination ? t('WEBHOOKS.DESTINATIONS.DIALOG.EDIT_TITLE', { name: destination.name }) : t('WEBHOOKS.DESTINATIONS.DIALOG.ADD_TITLE');
    // open until the answer is there: it is shown in this form, and must not end up in one that was opened after it
    const [saving, onSaving] = useState(false);
    const onCancel = () => {
        if (!saving) onOpenChange(false);
    };
    const form = { workspaceId, onSaved, onSaving, onCancel };
    return (
        <Dialog open={open} onOpenChange={onCancel}>
            <DialogContent className="max-h-[92dvh] max-w-lg overflow-y-auto bg-white" title={title} onClickCloseIcon={onCancel} onCloseAutoFocus={onCloseAutoFocus}>
                <DialogHeader>
                    <DialogTitle>{title}</DialogTitle>
                    <DialogDescription>{t(destination ? 'WEBHOOKS.DESTINATIONS.DIALOG.INTRO_EDIT' : 'WEBHOOKS.DESTINATIONS.DIALOG.INTRO_NEW')}</DialogDescription>
                </DialogHeader>
                {destination ? <EditDestination {...form} destination={destination} /> : <DestinationForm {...form} />}
            </DialogContent>
        </Dialog>
    );
}

/** The list never carries an address (it can hold a token): this reads the one that is edited, and only then. */
function EditDestination(props: FormProps & { destination: WebhookDestination }) {
    const { t } = useTranslation('builder');
    const detail = useGetWebhookDestinationQuery({ workspaceId: props.workspaceId, destinationId: props.destination.id });
    // not `isLoading`: that is true again while a failed read is repeated, and the form would lose what was typed
    if (!detail.data && !detail.error) return <p className="text-sm text-black-600">{t('WEBHOOKS.LOADING')}</p>;
    const problem = readErrorCode(detail);
    return (
        <>
            {problem && (
                <p role="alert" className="text-sm font-medium text-bad">
                    {t(destinationErrorKey(problem))}
                </p>
            )}
            {/* one whose address cannot be read is edited with the address left empty: entering it again repairs it.
                One that is gone is not edited, but what was typed before that stays to be copied */}
            {(detail.data || problem !== 'not_found') && <DestinationForm {...props} destination={detail.data ?? props.destination} savedUrl={detail.data?.url} />}
        </>
    );
}

function DestinationForm({ workspaceId, destination, savedUrl = '', onSaved, onSaving, onCancel }: FormProps & { savedUrl?: string }) {
    const { t } = useTranslation('builder');
    const [create, { isLoading: creating }] = useCreateWebhookDestinationMutation();
    const [update, { isLoading: updating }] = useUpdateWebhookDestinationMutation();
    const saving = creating || updating;
    // what the form started from. The page reads again whenever its window gets the focus: what a colleague changed
    // meanwhile is not a change made here, and saving must not undo it
    const [start, setStart] = useState({ name: destination?.name ?? '', url: savedUrl });
    const [name, setName] = useState(start.name);
    const [url, setUrl] = useState(start.url);
    // it was opened after a failed read, and a later one brought the address
    if (savedUrl && !start.url) {
        setStart({ ...start, url: savedUrl });
        if (!url) setUrl(savedUrl);
    }
    const [secret, setSecret] = useState('');
    const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({});
    const [general, setGeneral] = useState<string | null>(null);
    const nameField = useRef<HTMLInputElement>(null);
    const urlField = useRef<HTMLInputElement>(null);
    const secretField = useRef<HTMLInputElement>(null);

    const refuse = (found: Partial<Record<FieldName, string>>) => {
        setErrors(found);
        const first = FIELD_ORDER.find((field) => found[field]);
        if (first) ({ name: nameField, url: urlField, secret: secretField })[first].current?.focus();
    };
    const typed = (field: FieldName, set: (value: string) => void) => (value: string) => {
        setErrors((current) => ({ ...current, [field]: undefined }));
        set(value);
    };

    // a new address sends the answers of these forms somewhere else: say which, before it is saved
    const problem = urlProblem(url);
    const forms = destination?.forms ?? [];
    const moved = !!destination && !problem && url.trim() !== start.url;
    const moves = moved && forms.length > 0;
    const host = moved ? hostOf(url) : '';
    const elsewhere = moved && host !== destination.host;

    const submit = async (event: FormEvent) => {
        event.preventDefault();
        setGeneral(null);
        const own = secret.trim();
        const found: Partial<Record<FieldName, string>> = {};
        if (!name.trim()) found.name = t('WEBHOOKS.ERROR.invalid_name');
        if (problem) found.url = t(urlProblemKey(problem));
        if (own && !isValidSecret(own)) found.secret = t('WEBHOOKS.ERROR.invalid_secret');
        refuse(found);
        if (Object.keys(found).length > 0) return;

        // only what changed: an unchanged address is not checked again
        const body: WebhookDestinationInput = {};
        if (name.trim() !== start.name) body.name = name.trim();
        if (url.trim() !== start.url) body.url = url.trim();
        if (own) body.secret = own;
        if (Object.keys(body).length === 0) return onCancel();

        onSaving(true);
        const response: any = await andForget(destination ? update({ workspaceId, destinationId: destination.id, body }) : create({ workspaceId, body }));
        onSaving(false);
        if (response.data) return onSaved(response.data);
        const code = errorCodeOf(response.error);
        const message = t(destinationErrorKey(code));
        const field = errorField(code);
        if (field === 'name' || field === 'url' || field === 'secret') refuse({ [field]: message });
        else setGeneral(message);
    };

    return (
        <form onSubmit={submit} noValidate className="flex flex-col gap-4" data-testid="webhook-destination-form">
            <Field id="webhook-destination-name" label={t('WEBHOOKS.DESTINATIONS.DIALOG.NAME')} hint={t('WEBHOOKS.DESTINATIONS.DIALOG.NAME_HINT')} error={errors.name}>
                {(props) => <input {...props} ref={nameField} className={inputClass} value={name} maxLength={100} autoComplete="off" onChange={(e) => typed('name', setName)(e.target.value)} />}
            </Field>
            <Field id="webhook-destination-url" label={t('WEBHOOKS.EDITOR.URL')} hint={t('WEBHOOKS.EDITOR.URL_HINT')} error={errors.url}>
                {(props) => (
                    <input {...props} ref={urlField} type="url" inputMode="url" className={inputClass} value={url} maxLength={2048} placeholder="https://" autoComplete="off" spellCheck={false} onChange={(e) => typed('url', setUrl)(e.target.value)} />
                )}
            </Field>
            {moves && (
                <p id="webhook-destination-moves" className="rounded-md border border-app-edge bg-app-wash px-3 py-2 text-xs leading-relaxed text-black-800" data-testid="webhook-destination-moves">
                    {t('WEBHOOKS.DESTINATIONS.DIALOG.MOVES', { count: forms.length, forms: forms.map((form) => form.title || t('WEBHOOKS.DESTINATIONS.UNTITLED_FORM')).join(', ') })}
                    {elsewhere && ` ${t('WEBHOOKS.DESTINATIONS.DIALOG.MOVES_HOST', { host, from: destination.host })}`}
                </p>
            )}
            <OwnSecretField id="webhook-destination-secret" value={secret} onChange={typed('secret', setSecret)} error={errors.secret} stored={!!destination} setAt={destination?.secretSetAt} elsewhere={elsewhere} inputRef={secretField} />
            {general && (
                <p role="alert" className="rounded-md bg-bad-tint px-3 py-2 text-sm text-bad">
                    {general}
                </p>
            )}
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
                <Button type="button" variant="v2Button" disabled={saving} onClick={onCancel}>
                    {t('WEBHOOKS.EDITOR.CANCEL')}
                </Button>
                <Button type="submit" isLoading={saving} aria-describedby={moves ? 'webhook-destination-moves' : undefined}>
                    {t('WEBHOOKS.DESTINATIONS.DIALOG.SAVE')}
                </Button>
            </div>
        </form>
    );
}
