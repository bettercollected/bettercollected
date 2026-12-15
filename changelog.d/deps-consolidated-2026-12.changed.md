- Dependency updates across the services, in one change: the webapp's minor and
  patch updates with `@xyflow/react` 13, `react-i18next` 18 and
  `@testing-library/jest-dom` 8; the Python services' minor and patch updates
  with SQLAlchemy 2.1, Starlette 1.10 and `stripe` 17; the Rust services'
  updates with `sqlx` 0.9, `hkdf` 0.13 and `getrandom` 0.4; Node 26.15 in the
  webapp image and newer CI actions.
- Every API response now carries `Vary: Origin`, also without an `Origin`
  request header (Starlette 1.7 and the Rust edge alike), so shared caches
  keep answers for different origins apart.
