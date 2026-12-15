- Background jobs work again after an upgrade to 5.3.0: the backend, the jobs
  worker and the actions executor are back on `procrastinate` 3.10, which
  matches the job queue's database schema. 5.3.0 shipped `procrastinate` 3.12,
  which needs a newer queue schema that the upgrade does not install, so no job
  could be queued and the jobs worker did not start.
