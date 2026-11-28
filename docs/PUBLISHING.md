# Publishing Fetchino

Run Git commands from the repository root (the folder containing README.md,
pyproject.toml, compose.yaml and the fetchino/ package), not from inside fetchino/.

The intended remote is https://github.com/iArvin0/Fetchino.git.

```sh
git status
git diff --cached --check
python -m pytest -q
git commit -m "Prepare Fetchino Local Bot API release candidate"
git push -u origin main
```

Before pushing, ensure that the repository exists in your GitHub account and that
Git Credential Manager or your SSH setup is authenticated. If the remote already
has commits, fetch and review them before merging; do not force-push over history.
Never add .env, API hashes, bot tokens, databases, logs or runtime downloads.

After pushing, inspect Actions. Local source tests do not replace the Docker and
credentialed large-upload acceptance gates described in BUILD_REPORT.md.
