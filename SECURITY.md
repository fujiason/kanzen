# Security policy

## Reporting a vulnerability

Reports go through GitHub's **private vulnerability reporting**:
[Report a vulnerability](https://github.com/fujiason/kanzen/security/advisories/new)
(the repository's **Security** tab → **Report a vulnerability**). Only you and the maintainer see the
report.

Please don't open a public issue, pull request or discussion for a vulnerability, and don't use email:
private reporting keeps the details between you and the maintainer until a fix is out.

Helpful to include: the Kanzen version, what an attacker could do, and the steps to reproduce it.

## What happens next

Kanzen is maintained by one person, so timelines are best effort: you should get a first answer within
about a week. Once a fix is released, the advisory is published and you are credited if you like.

## Supported versions

Only the latest stable release gets security fixes. Nightly builds are for testing.

## Verifying a download

Each release lists the SHA-256 of its installer in `SHA256SUMS`. Releases are checksummed but not
signed: the checksum shows the file is the one GitHub's release build published, and that trust rests on
the GitHub account and workflow that publish it. Download only from this repository's Releases page.

## Scope

Of particular interest:

- Ways for a web page in the user's browser, or another program, to use Kanzen's local server
  (127.0.0.1) without its per-launch token, or to get around its Host/Origin checks.
- Reading, writing or deleting files outside the library and the folders the user chose.
- A manga site's data (titles, links, images, archives) leading to code execution or files written
  outside the library.
- The updater or installer running something other than a genuine Kanzen build.

Out of scope: problems that need an attacker who already controls the user's Windows account, and the
manga sites themselves.
