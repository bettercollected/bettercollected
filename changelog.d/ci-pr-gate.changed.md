- CI runs on a pull request only when its opener is a code owner or the pull
  request has the `ci-approved` label, so Dependabot's pull requests and those
  from forks wait for someone to approve them (see [docs/ci.md](docs/ci.md)).
