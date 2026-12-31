'use client';

import React, { useRef, useState } from 'react';

import { flushSync } from 'react-dom';
import { useTranslation } from 'react-i18next';

import { Field, inputClass } from '@app/components/registration/field';
import { Button } from '@app/shadcn/components/ui/button';
import { formatDay } from '@app/utils/registration';

interface Props {
    id: string;
    /** What was typed. The form that holds it drops it when it closes. */
    value: string;
    onChange: (value: string) => void;
    error?: string | null;
    /** A secret is in use already: only since when is shown, and the field on request. */
    stored?: boolean;
    setAt?: string | null;
    /** The address goes to another host in the same save: the present secret does not count there. */
    elsewhere?: boolean;
    inputRef?: React.RefObject<HTMLInputElement | null>;
}

/**
 * The signing secret a person may choose. It is write-only: never prefilled,
 * never shown, and left empty it means "create one" or "keep the present one".
 * The field has no length limit on purpose: a longer secret that is cut off
 * without a word would not match the one in the other system.
 */
export default function OwnSecretField({ id, value, onChange, error, stored = false, setAt, elsewhere = false, inputRef }: Props) {
    const { t, i18n } = useTranslation('builder');
    // open from the start with something typed: a form takes this field away while a destination is chosen, and what
    // it still holds then must be seen, since saving replaces the secret with it
    const [replacing, setReplacing] = useState(value !== '');
    const own = useRef<HTMLInputElement>(null);
    const input = inputRef ?? own;

    const replace = () => {
        flushSync(() => setReplacing(true));
        input.current?.focus();
    };
    const change = (typed: string) => {
        setReplacing(true);
        onChange(typed);
    };

    if (stored && !replacing)
        return (
            <div className="flex flex-col gap-1.5" data-testid="webhook-secret-stored">
                <span className="text-sm font-medium text-black-900">{t('WEBHOOKS.SECRET.LABEL')}</span>
                <p className="text-sm text-black-700">{t('WEBHOOKS.SECRET.SET_ON', { date: formatDay(setAt, i18n.language) })}</p>
                <div>
                    <Button type="button" variant="v2Button" size="sm" onClick={replace}>
                        {t('WEBHOOKS.SECRET.REPLACE')}
                    </Button>
                </div>
            </div>
        );
    const hint = !stored ? 'OWN_HINT_NEW' : elsewhere ? 'OWN_HINT_ELSEWHERE' : 'OWN_HINT_REPLACE';
    return (
        <Field id={id} label={t('WEBHOOKS.SECRET.OWN')} hint={t(`WEBHOOKS.SECRET.${hint}`)} error={error}>
            {(props) => <input {...props} ref={input} type="password" className={inputClass} value={value} autoComplete="new-password" spellCheck={false} onChange={(e) => change(e.target.value)} />}
        </Field>
    );
}
