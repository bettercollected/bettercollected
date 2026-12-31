import { useState } from 'react';

/** Of a webhook or a destination: when it was last changed, and since when it has its secret. */
interface Holder {
    id: string;
    secretSetAt?: string | null;
    updatedAt?: string | null;
}

interface NewSecret {
    of: Holder;
    value: string;
    /** What to call what it belongs to: a host, or the name of a destination. */
    name: string;
    rotated: boolean;
}

const time = (value?: string | null) => Date.parse(value ?? '');

/**
 * Whether another secret signs by now, as far as the list knows. Right after a secret was made the list is older than
 * that and says nothing; later it has the same dates, only less precise.
 */
function isReplaced({ of }: NewSecret, listed: Holder[]): boolean {
    const now = listed.find((holder) => holder.id === of.id);
    return time(now?.updatedAt) > time(of.updatedAt) && !(Math.abs(time(now?.secretSetAt) - time(of.secretSetAt)) < 1000);
}

/**
 * The secrets the server generated that the person did not save yet, the newest first. The server never shows one again,
 * so each stays until it is put away, or until it is not the one in use any more: copying it would be a mistake then.
 */
export function useNewSecrets(listed: Holder[] = []) {
    const [secrets, setSecrets] = useState<NewSecret[]>([]);
    const shown = secrets.filter((secret) => !isReplaced(secret, listed));
    if (shown.length < secrets.length) setSecrets(shown);

    const hide = (id: string) => setSecrets((current) => current.filter((secret) => secret.of.id !== id));
    const show = ({ id, secretSetAt, updatedAt }: Holder, value: string, name: string, rotated: boolean) => setSecrets((current) => [{ of: { id, secretSetAt, updatedAt }, value, name, rotated }, ...current.filter((secret) => secret.of.id !== id)]);
    return { shown, show, hide };
}
