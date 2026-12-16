/**
 * OpenAI's domain verification for the ChatGPT app (plugins/chatgpt/README.md): the token the OpenAI
 * platform shows under MCPs → Connect, served as /.well-known/openai-apps-challenge, plain text, exactly
 * the token. Unset (the default, and every self-hosted instance) answers 404.
 */
import { NextResponse } from 'next/server';

export const dynamic = 'force-dynamic';

// the token as OpenAI issues it: one line of URL-safe characters; anything else is a misconfiguration
const TOKEN = /^[A-Za-z0-9._~+/=-]{1,512}$/;

export async function GET() {
    const token = (process.env.OPENAI_APPS_CHALLENGE ?? '').trim();
    if (!TOKEN.test(token)) return new NextResponse('Not Found', { status: 404 });
    return new NextResponse(token, {
        status: 200,
        headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store', 'x-content-type-options': 'nosniff' }
    });
}
