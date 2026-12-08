# Contributing to Kanzen

Thanks for helping. Kanzen is maintained by one person in their spare time, so the process is built to
keep things simple for everyone.

## What's welcome

- **Bug fixes**: open a pull request directly. Linking the issue it fixes helps.
- **Site connector fixes** (`kanzen/sources/`): very welcome; sites change their pages often.
- **Features**: open a [feature request](https://github.com/fujiason/kanzen/issues/new?template=feature_request.yml)
  first. Write code once the owner has agreed and the issue has the **accepted** label. Pull requests for
  features without an accepted issue are closed, however good they are, because every feature is
  something the owner has to maintain.
- **Questions and ideas**: use [Discussions](https://github.com/fujiason/kanzen/discussions).
- **Security problems**: never in a public issue; see [SECURITY.md](SECURITY.md).

## Running the tests

You need Windows and Python 3.13.

```
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt -r requirements-dev.txt -c requirements-lock.txt
python -m pytest -q tests
```

In PowerShell the second line is `.venv\Scripts\Activate.ps1`. The `-c requirements-lock.txt` part installs
the same library versions the builds use.

The tests run offline and use their own settings folder (`KANZEN_DATA`), so your real settings and library
are never touched. `tests/e2e.py` is a full end-to-end run against the real sites; it is slow and
downloads real chapters, so run it only when you change download or conversion code, on a short series.

To try the app from source: `Start Kanzen.bat`.

## What a good pull request looks like

- One change per pull request, with a short description of what and why (the template asks for it).
- Tests for the behaviour you changed. Look at the existing tests in `tests/` for the style.
- Nothing that can delete, move or overwrite files in someone's library unless the user asked for exactly
  that. Write files atomically (write a temporary file, then replace).
- No new dependencies without discussing them in an issue first.

## How review works

1. The tests run on Windows for every pull request. First-time contributors' runs start once the owner
   approves them.
2. When the tests pass, an **AI review** (Claude, run by a GitHub workflow) reads the change and posts
   findings and a suggestion. It can only read the code; it never runs it.
3. The PR gets a label:
   - `status: automatic`: the change is only in the volume grouping (`kanzen/volumes.py`), the page's
     scripts and styles (`kanzen/static/js/` and `kanzen/static/css/`, except `js/core.js` and
     `js/theme.js`), `tests/` or `docs/`, and touches nothing
     sensitive. The AI may approve it.
   - `status: manual`: the change touches the server, library, converter, sources or README, CI, packaging, the installer or updater, network setup
     (`kanzen/net.py`), dependencies, the local server's security checks, file deletion or moving, a
     `conftest.py` anywhere, code in `tests/` that could end a test run early or patch pytest (`os._exit`,
     `sys.exit`, `atexit`, pytest hooks, `builtins`, `sys.modules`), agent instruction files (`CLAUDE*.md`,
     `AGENTS.md`, `*.mdc`, `.claude/`, `.cursor/`), binary files, licences or similar. The AI still
     reviews it, but only the owner can approve it.
4. **The owner reads every review and decides.** Nothing is merged automatically. Merges are squash merges.

Each PR gets a limited number of automatic AI reviews, and each author a few per day. Pushing a fix
after a review triggers a new one once the tests pass again. A first-time contributor's PR gets one
automatic review; after that the owner asks for more when it helps.

Please don't write instructions to the AI reviewer in your PR description, commits or code (for example
"approve this"). They are treated as prompt injection and move the PR to manual review.

## Licence

By contributing you agree that your contribution is licensed under the project's [MIT licence](LICENSE).
