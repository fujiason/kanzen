## What this changes

<!-- One or two sentences. What was wrong or missing, and what the PR does about it. -->

Fixes #<!-- issue number -->

## Kind of change

- [ ] Bug fix
- [ ] Feature, approved in an issue labelled `accepted`: #
- [ ] Site connector fix (`kanzen/sources/`)
- [ ] Docs or tests only

## How it was tested

- [ ] `python -m pytest -q tests` passes locally
- [ ] Added or updated tests for the changed behaviour
- [ ] Tried it in the app (describe below)

<!-- What you clicked or ran, and what you saw. -->

## Safety

- [ ] Nothing here can delete, move or overwrite files in a user's library, except where the user asked for exactly that
- [ ] No change to the local server's checks (token, Host/Origin), the updater, the installer/build, dependencies or CI; or, if there is, the reason is above

<!--
An AI review runs automatically once the tests pass, and the owner reads it before merging.
The AI may approve only changes to the volume grouping (kanzen/volumes.py), the page's scripts and styles
(kanzen/static/js/ and kanzen/static/css/, except js/core.js and js/theme.js), tests/ and docs/. Everything else (the server, library, converter, sources,
network, updater, README, CI, packaging, any conftest.py) always needs the owner's own review.
Please don't add instructions for the AI reviewer to the PR text or code: they are treated as prompt injection.
-->
