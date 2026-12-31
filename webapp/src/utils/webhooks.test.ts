import { describe, expect, it, vi } from 'vitest';

import enBuilder from '../../public/locales/en/builder.json';
import nlBuilder from '../../public/locales/nl/builder.json';
import {
    DELIVERY_ERROR_CODES,
    ERROR_CODES,
    addressErrorKey,
    andForget,
    defaultKeyOf,
    deliveryErrorKey,
    destinationErrorKey,
    errorCodeOf,
    errorField,
    errorKey,
    formatDuration,
    hostOf,
    isSigned,
    isValidKey,
    isValidSecret,
    urlProblem,
    urlProblemKey
} from './webhooks';

describe('urlProblem', () => {
    it.each([
        ['https://hooks.example.org/in', null],
        ['https://hooks.example.org', null],
        ['  https://hooks.example.org/in?token=abc  ', null],
        ['https://hooks.example.org:443/in', null],
        ['https://bücher.example/hook', null]
    ])('accepts %s', (value, expected) => {
        expect(urlProblem(value)).toBe(expected);
    });

    it.each([
        ['', 'empty'],
        ['   ', 'empty'],
        ['http://hooks.example.org/in', 'not_https'],
        ['hooks.example.org/in', 'not_https'],
        ['ftp://hooks.example.org', 'not_https'],
        ['https://user:pw@hooks.example.org/in', 'invalid_url'],
        ['https://hooks.example.org@evil.example/in', 'invalid_url'],
        ['https://hooks.example.org:8443/in', 'invalid_url'],
        ['https://127.0.0.1/in', 'invalid_url'],
        ['https://2130706433/in', 'invalid_url'],
        ['https://[::1]/in', 'invalid_url'],
        ['https://localhost/in', 'invalid_url'],
        ['https://hooks.example.org/a b', 'invalid_url'],
        ['https://hooks.example.org\\in', 'invalid_url'],
        ['https://' + 'a'.repeat(2100) + '.example.org', 'invalid_url']
    ])('refuses %s', (value, expected) => {
        expect(urlProblem(value)).toBe(expected);
    });
});

describe('names, codes and keys', () => {
    it('keeps names to what the server accepts', () => {
        expect(isValidKey('full_name')).toBe(true);
        expect(isValidKey('_x1')).toBe(true);
        for (const bad of ['', '1x', 'a b', 'é', 'a'.repeat(65), 'a-b']) expect(isValidKey(bad)).toBe(false);
        expect(defaultKeyOf('people.name')).toBe('people_name');
    });

    it('reads the code of a failed call from the API, else from the status', () => {
        expect(errorCodeOf({ data: { code: 'not_allowed' } })).toBe('not_allowed');
        expect(errorCodeOf({ status: 403 })).toBe('forbidden');
        expect(errorCodeOf({ status: 404 })).toBe('not_found');
        expect(errorCodeOf({ status: 429 })).toBe('rate_limited');
        expect(errorCodeOf({ status: 500 })).toBe('unknown');
        expect(errorCodeOf(undefined)).toBe('unknown');
    });

    it('puts a refusal next to the field it belongs to', () => {
        for (const code of ['invalid_url', 'not_https', 'not_allowed', 'unreachable']) expect(errorField(code)).toBe('url');
        for (const code of ['invalid_key', 'file_not_sent', 'unknown_variable']) expect(errorField(code)).toBe('fields');
        expect(errorField('invalid_secret')).toBe('secret');
        expect(errorField('destination_not_found')).toBe('destination');
        for (const code of ['invalid_name', 'name_taken']) expect(errorField(code)).toBe('name');
        expect(errorField('webhooks_off')).toBeNull();
    });

    it('takes the secrets the server takes (24 to 256 printable characters, no spaces)', () => {
        // the shape of one the server generates, built here so no literal looks like a live provider secret
        const generated = 'whsec_' + 'k3Y9qL2vZ8wR5mN7tP4xB6cD1f';
        const long = Array.from({ length: 256 }, (_, i) => String.fromCharCode(0x21 + ((i * 37 + (i >> 3)) % 94))).join('');
        for (const good of ['k3Y9-qL2_vZ8+wR5!mN7@tP4', long, '!"#$%&~[]{}|0123456789-_', generated]) expect(isValidSecret(good), good).toBe(true);
        // too few different characters, or a short piece repeated
        for (const weak of ['a'.repeat(24), 'x'.repeat(256), 'passwordpasswordpassword', 'passwordpasswordpasswordpass', 'abcdefghabcdefghabcdefgh']) expect(isValidSecret(weak), weak).toBe(false);
        for (const bad of ['', 'a'.repeat(23), 'a'.repeat(257), 'a'.repeat(23) + ' ', 'a'.repeat(23) + 'é', 'a'.repeat(23) + '\n', 'a'.repeat(24) + '\n']) expect(isValidSecret(bad), JSON.stringify(bad)).toBe(false);
    });

    it('names the host of an address as the server does', () => {
        expect(hostOf(' https://Hooks.Example.org:443/in?key=1 ')).toBe('hooks.example.org');
        expect(hostOf('https://bücher.example/hook')).toBe('xn--bcher-kva.example');
        expect(hostOf('https://hooks.example.org./in')).toBe('hooks.example.org');
    });

    it('knows which formats are signed', () => {
        for (const format of [undefined, 'envelope', 'legacy_list']) expect(isSigned(format)).toBe(true);
        for (const format of ['slack', 'discord']) expect(isSigned(format)).toBe(false);
    });

    it("speaks of a destination on its page, and of a webhook on the form's", () => {
        expect(destinationErrorKey('not_found')).toBe('WEBHOOKS.DESTINATIONS.NOT_FOUND');
        expect(destinationErrorKey('name_taken')).toBe('WEBHOOKS.ERROR.name_taken');
        expect(errorKey('not_found')).toBe('WEBHOOKS.ERROR.not_found');
        for (const tree of [enBuilder as any, nlBuilder as any])
            for (const key of [...['not_found', 'url_unreadable', 'rate_limited'].map(destinationErrorKey), ...(['empty', 'not_https', 'invalid_url'] as const).map(urlProblemKey)])
                expect(
                    key.split('.').reduce((node, part) => node?.[part], tree),
                    key
                ).toBeTruthy();
    });

    it("speaks of a destination when the address of a form's webhook is its destination's", () => {
        expect(addressErrorKey('url_unreadable', true)).toBe('WEBHOOKS.DESTINATIONS.URL_UNREADABLE');
        expect(addressErrorKey('url_unreadable', false)).toBe('WEBHOOKS.ERROR.url_unreadable');
        // the webhook that was saved is gone, not its destination; and no test event was sent
        for (const usesDestination of [true, false]) {
            expect(addressErrorKey('not_found', usesDestination)).toBe('WEBHOOKS.ERROR.not_found');
            expect(addressErrorKey('rate_limited', usesDestination)).toBe('WEBHOOKS.DESTINATIONS.RATE_LIMITED');
        }
        // a delivery does not say whether its webhook used one, so its texts name both
        for (const code of ['secret_unreadable', 'url_unreadable'] as const) {
            expect(enBuilder.WEBHOOKS.DELIVERIES.ERROR[code]).toMatch(/webhook.*destination/);
            expect(nlBuilder.WEBHOOKS.DELIVERIES.ERROR[code]).toMatch(/webhook.*bestemming/);
        }
    });

    it('takes the answer of a request out of the query cache once it is there, refused or not', async () => {
        for (const answer of [{ data: { secret: 'whsec_x' } }, { error: { status: 409 } }]) {
            const reset = vi.fn();
            let give!: (value: typeof answer) => void;
            const answered = andForget(Object.assign(new Promise<typeof answer>((resolve) => (give = resolve)), { reset }));
            expect(reset).not.toHaveBeenCalled();
            give(answer);
            expect(await answered).toBe(answer);
            expect(reset).toHaveBeenCalledTimes(1);
        }
    });

    it('has a sentence in English and Dutch for every code, and a fallback', () => {
        for (const tree of [enBuilder.WEBHOOKS as any, nlBuilder.WEBHOOKS as any]) {
            for (const code of ERROR_CODES) expect(tree.ERROR[code], code).toBeTruthy();
            for (const code of DELIVERY_ERROR_CODES) expect(tree.DELIVERIES.ERROR[code], code).toBeTruthy();
            expect(tree.ERROR.unknown).toBeTruthy();
            expect(tree.DELIVERIES.ERROR.unknown).toBeTruthy();
        }
        expect(errorKey('not_allowed')).toBe('WEBHOOKS.ERROR.not_allowed');
        expect(errorKey('something_new')).toBe('WEBHOOKS.ERROR.unknown');
        expect(deliveryErrorKey('timeout')).toBe('WEBHOOKS.DELIVERIES.ERROR.timeout');
        expect(deliveryErrorKey(null)).toBe('WEBHOOKS.DELIVERIES.ERROR.unknown');
    });

    it('formats timings', () => {
        expect(formatDuration(850)).toBe('850 ms');
        expect(formatDuration(2400)).toBe('2.4 s');
        expect(formatDuration(null)).toBe('');
    });
});
