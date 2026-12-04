# Roadmap

**Ideas, not promises.** Nothing on this page exists in Kanzen today, none of it has a date, and any of it
may change or be dropped.

## Reading sync

The idea: what you have read follows you between the built-in reader, the trackers you already use and
your e-reader. Kanzen would only ever handle reading progress and metadata. It will never host manga files.

**Phase 0, no server**

- Opt-in: send reading progress from the built-in reader to AniList, MyAnimeList and MangaUpdates. Off unless
  you turn it on, per tracker.
- Export and import of reading progress as a file.

**Phase 1, an optional sync service**

- A small service that also speaks KOReader's kosync protocol, so pages read on an e-reader count too.
- It could be self-hosted, and would be private by default.

**Phase 2, a shared chapter-to-volume map**

- An open, community-maintained dataset of which chapters belong to which volume.
- Contributions would be reviewed the same way as pull requests.

## Also being considered

- Volume-first collection tracking: owned in print, on the device, next release.

## Out of scope

- Reviews, comments and forums.
- Hosting images or pages.
