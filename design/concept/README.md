# Kanzen concept

A clickable mock-up of the new look: the shelf of spines on Home, the ASCII cover background, the Library on the sky,
Downloads, a series page, Settings, Convert, Setup, the reader and a dialog. It is one HTML file with made-up data; it
is not wired to the app.

Open it through a local web server (the background reads the covers on a canvas, which browsers block from `file://`):

```bash
python3 -m http.server 8799 --bind 127.0.0.1 --directory design/concept
```

Then visit http://127.0.0.1:8799/kanzen-concept.html.

Without covers the books show simple coloured art. To see real covers, fetch them once (they are other people's
artwork, so they stay out of git):

```bash
KANZEN_DATA="$(mktemp -d)" python design/concept/fetch_covers.py
```

`blackjack-v01.jpg` is the first page of *Give My Regards to Black Jack* by Shuho Sato, whose author lets anyone reuse it.

The design rules the mock-up follows (colours, type, spacing, components and wording) are written up in the Kanzen
design system.
