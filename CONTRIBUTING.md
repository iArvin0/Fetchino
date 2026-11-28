# Contributing

Use Python 3.12+ and a virtual environment. Install `python -m pip install -e ".[dev]"`,
then run lint, formatting and tests as documented in [TESTING.md](docs/TESTING.md).

For a bug report, include the service, selected mode, operating system, API mode,
package versions and sanitized error. Include a public example URL when possible.
Never post `.env`, API hashes, session files, private channel links or database backups.

For changes:

1. Keep Telegram handlers responsive; blocking extraction belongs in the worker.
2. Keep credential boundaries intact. API ID/hash belong only to the API server.
3. Add a behavior regression test for a bug fix rather than a test duplicating code.
4. Update diagrams/docs if navigation, state, settings or deployment changes.
5. Record real service tests separately; fake HTTP/Telegram responses are not proof
   that a website or large Telegram upload works from every server IP.
6. Preserve the original attribution and licenses in `fetchino/vendor/`.

PR descriptions should state the problem, the resulting behavior and tests run.
Report vulnerabilities privately using the maintainer contact linked in SECURITY.md.
