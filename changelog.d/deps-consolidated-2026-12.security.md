- Dependency updates that close the open security alerts: `cross-spawn` 7.1.2,
  `css-what` 8.1.0 and `minimatch` 11.0.12 in the webapp; `filelock` 4.3.0 in
  auth and the Google Forms integration; `jsonwebtoken` 12 and `rsa` 0.10 in the
  Rust services.
- The Rust crypto crate builds the AES-GCM nonce straight from the system's
  random source, and sealing with a chosen nonce is available to its own tests
  only.
