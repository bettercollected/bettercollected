- A form's webhook can send to a destination of the workspace in place of an address of its
  own. A new address or secret then holds for every form at once, their privacy panels
  included, and a destination in use cannot be deleted. The questions, their names, the
  condition and the on/off switch stay with each form, and existing webhooks keep their own
  address and secret. After going back to the previous release, do not change a webhook that
  uses a destination there: its save drops the destination, which then has to be chosen again.
  It sends nothing for such a webhook.
  When upgrading, start using destinations only once every backend and jobs worker runs this
  version: an older one sends nothing for a webhook that uses one.
