- **Do not deploy 5.3.0.** It shipped `procrastinate` 3.12, which needs a newer
  job queue schema than an upgrade installs, so on a stack upgraded from 5.2.0
  no background job could be queued (email actions, imports, exports, response
  and account deletions) and the jobs worker did not start. The backend, the
  jobs worker and the actions executor are back on `procrastinate` 3.10, which
  matches the queue of every stack upgraded to 5.3.0: those need nothing more.
- A stack **installed fresh on 5.3.0** (or a database created from `develop`
  after the dependency update) made its job queue with 3.12, which 3.10 cannot
  use. With no job waiting in the queue, recreate it: as the database superuser,
  `DROP SCHEMA jobs CASCADE; CREATE SCHEMA jobs AUTHORIZATION bc_app;` (the
  backend's role), then run `deploy.sh`, or `python -m backend.jobs.schema` in
  the backend container and `postgres/ensure-jobs-exec-role.sh` as the
  superuser.
- The backend and the jobs worker now refuse to start, with one message naming
  the missing functions and the steps above, when the job queue was made by
  another `procrastinate` version, instead of failing on the first job queued.
