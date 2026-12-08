# Release process: manual tag vs release-please

**Recommendation: keep the manual flow** (bump `VERSION` in a PR → merge → owner pushes `v<VERSION>`).

| | Manual tag | release-please |
|---|---|---|
| Moving parts | `release.yml` only (its Windows and macOS jobs) | an extra workflow, a config and manifest file, and a bot PR that stays open |
| Version source | `VERSION` in `kanzen/paths.py`, checked against the tag | needs a custom "generic" updater to rewrite `VERSION` in a `.py` file |
| Commit messages | anything | Conventional Commits needed for sensible bumps and changelogs; squash titles from outside contributors and the daily session would have to follow them |
| Changelog | GitHub's auto-generated notes (list of merged PRs) | `CHANGELOG.md` maintained in the repo |
| Permissions | the release workflow writes only on a tag push | a workflow that pushes branches and opens PRs on every push to `main`; its PRs made with GITHUB_TOKEN don't trigger the Tests/AI review workflows without a PAT or app token |
| Owner effort per release | one small PR and one `git tag` / `git push` | merge the bot's PR |

For a solo project releasing every few weeks, release-please saves about a minute per release and adds a
token problem, a commit-message convention and a second always-open bot PR. Reconsider only if releases
become frequent or a maintained `CHANGELOG.md` becomes important.

## "What's new" in the app

After an update, the app shows a short "New in Kanzen X.Y.Z" card once. Its lines live in `WHATS_NEW` in
`kanzen/static/js/updates.js`, keyed by version. In the PR that bumps `VERSION`, make sure there is an entry
for the new version: three or four plain sentences about what a reader will notice. With no entry, nothing is
shown. Changes waiting for the next release are listed under the version they are expected to ship in; rename
that key if the release gets a different number.
