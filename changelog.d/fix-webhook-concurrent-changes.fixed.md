- Two people who change a form's webhook at the same moment no longer undo each other's
  work. An edit that was saved while the signing secret was being rotated brought the old
  secret back, and one saved during a deletion brought the webhook back. Rolling back a moved
  built-in action (`migrate_builtins rollback`) no longer undoes such an edit either.
- The form of a webhook sends only what was changed in it. One that had been open for a while
  put back the address, the questions, the condition and the on/off switch as they were when
  it was opened, whatever a colleague had changed since.
- A webhook that sends a question which was removed from the form can be changed again.
  Before, saving it was refused, whatever was changed.
