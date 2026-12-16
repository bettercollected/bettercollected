const environments = {
    // api host configs
    API_ENDPOINT_HOST: process.env.NEXT_PUBLIC_API_ENDPOINT_HOST || 'https://bettercollected.com/api/v1',
    INTERNAL_DOCKER_API_ENDPOINT_HOST: process.env.INTERNAL_DOCKER_API_ENDPOINT_HOST || process.env.API_ENDPOINT_HOST || process.env.NEXT_PUBLIC_API_ENDPOINT_HOST,

    // internal configs
    NEXT_PUBLIC_NODE_ENV: process.env.NEXT_PUBLIC_NODE_ENV || 'development',

    //umami
    UMAMI_WEBSITE_ID: process.env.UMAMI_WEBSITE_ID,
    UMAMI_SCRIPT_URL: process.env.UMAMI_SCRIPT_URL,

    // custom-domain service (server only): the edge's assertion keys, our
    // application id and the origin verification token. Unset = legacy path.
    CUSTOM_DOMAIN_ASSERTION_KEYS: process.env.CUSTOM_DOMAIN_ASSERTION_KEYS,
    CUSTOM_DOMAIN_APPLICATION_ID: process.env.CUSTOM_DOMAIN_APPLICATION_ID,
    CUSTOM_DOMAIN_ASSERTION_MODE: process.env.CUSTOM_DOMAIN_ASSERTION_MODE, // 'optional' during migration, 'required' (default) after
    CUSTOM_DOMAIN_ORIGIN_VERIFICATION_TOKEN: process.env.CUSTOM_DOMAIN_ORIGIN_VERIFICATION_TOKEN,
    // OpenAI's domain verification of the ChatGPT app, served at /.well-known/openai-apps-challenge
    OPENAI_APPS_CHALLENGE: process.env.OPENAI_APPS_CHALLENGE,

    ///Form Webbuilder
    FORM_PRIVACY_POLICY_URL: process.env.FORM_PRIVACY_POLICY_URL ?? 'https://bettercollected.com/privacy-policy',

    // REfactored Environment Variables
    DASHBOARD_DOMAIN: process.env.DASHBOARD_DOMAIN || 'admin.bettercollected.com',
    FORM_DOMAIN: process.env.FORM_DOMAIN || 'forms.bettercollected.com',
    HTTP_SCHEME: process.env.HTTP_SCHEME || 'https://'
};

export default environments;
