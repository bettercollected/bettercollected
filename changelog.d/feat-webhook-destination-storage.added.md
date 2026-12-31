- Migration `0043` adds the table `workspace_webhook_destinations` and a column to
  `form_webhooks`, for the webhook destinations of a workspace. Without `deploy.sh`, run
  `postgres/ensure-admin-roles.sh` once after it: the key rotation tasks (`authkeys.*`) need
  the grant it adds on the new table.
