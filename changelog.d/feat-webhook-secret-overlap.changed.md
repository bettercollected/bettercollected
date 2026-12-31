- Rotating a webhook's signing secret no longer cuts off the receiving system. The old
  secret keeps working for 24 hours: a delivery is signed with the new one and, when the
  receiver refuses the signature (401 or 403), sent again signed with the old one. The delivery
  log shows when that was needed. "Stop the old secret" ends it at once, for a secret that
  leaked (docs/webhooks.md#replacing-a-secret).
