# Third-party notices

Kanzen's own code is under the MIT licence (see `LICENSE`). It includes, or is built with, the
software below. Each keeps its own licence.

**A packaged build is distributed, as a whole, under the GNU General Public License version 3 or later, and
under the GNU Affero General Public License version 3**: see "The packaged app as a whole" below. The full
texts of both are in the `LICENSES` folder of this repository and of every build.

## In this repository

| Component | Where | Licence |
|---|---|---|
| [Kindle Comic Converter](https://github.com/ciromattia/kcc) 10.1.0 | `vendor/kcc` (its Qt window is not used; one local change: `makeZIP` in `kindlecomicconverter/comic2ebook.py` adds files in name order, so books keep reading order on macOS) | ISC, text below and in `vendor/kcc/LICENSE.txt`. Two of its files, `kindlecomicconverter/image.py` and `kindlecomicconverter/dualmetafix.py`, are **GPL-3.0-or-later** (see their headers; text in `LICENSES/GPL-3.0.txt`) |
| [Pico CSS](https://picocss.com) 2.1.1 | `kanzen/static/vendor/pico.min.css` | MIT, text below |
| Reviewer prompts adapted from [ECC](https://github.com/affaan-m/ECC) (commit `4adeee6`) | `.claude/agents/` (used by AI review, not shipped in the app) | MIT, text below |

## Added when the app is built

The Windows build (`build_windows.bat`, PyInstaller) packs these into the app folder. Running from source
installs the same libraries with `pip` from `requirements.txt`. The exact versions of a build are pinned in
`requirements-lock.txt`.

| Component | Used for | Licence |
|---|---|---|
| [Python](https://www.python.org) runtime and standard library | everything | PSF-2.0 |
| [PyInstaller](https://pyinstaller.org) bootloader | starting the packaged app | GPL-2.0-or-later **with the bootloader exception**: an app packed with PyInstaller may be distributed under any licence |
| [pywebview](https://pywebview.flowrl.com) | the app window | BSD-3-Clause |
| [pythonnet](https://github.com/pythonnet/pythonnet), [clr-loader](https://github.com/pythonnet/clr-loader) | pywebview on Windows | MIT |
| [bottle](https://bottlepy.org), [proxy_tools](https://github.com/jtushman/proxy_tools), [typing_extensions](https://github.com/python/typing_extensions) | pywebview | MIT, MIT, PSF-2.0 |
| Microsoft WebView2 loader and .NET assemblies shipped inside pywebview | the app window on Windows | Microsoft WebView2 SDK licence (BSD-style redistribution terms) |
| [Pillow](https://python-pillow.github.io) | image processing (KCC), icons | MIT-CMU (HPND) |
| [NumPy](https://numpy.org) | image processing (KCC) | BSD-3-Clause, with bundled parts under 0BSD, MIT, Zlib and CC0-1.0 |
| [PyMuPDF](https://pymupdf.readthedocs.io) and MuPDF | reading and writing PDF (KCC) | **AGPL-3.0** (or a commercial licence from Artifex). See the note below |
| [mozjpeg-lossless-optimization](https://github.com/wanadev/mozjpeg-lossless-optimization) and [MozJPEG](https://github.com/mozilla/mozjpeg) | smaller JPEG files (KCC) | BSD-3-Clause; MozJPEG: IJG, BSD-3-Clause and zlib |
| [psutil](https://github.com/giampaolo/psutil) | stopping a conversion | BSD-3-Clause |
| [python-slugify](https://github.com/un33k/python-slugify) | file names (KCC) | MIT |
| [text-unidecode](https://github.com/kmike/text-unidecode) | python-slugify | Artistic License 1.0 (Perl), or GPL-2.0-or-later. Used here under the GPL option |
| [natsort](https://github.com/SethMMorton/natsort) | page order | MIT |
| [distro](https://github.com/python-distro/distro), [packaging](https://github.com/pypa/packaging) | KCC | Apache-2.0; Apache-2.0 or BSD-2-Clause |
| [setuptools](https://github.com/pypa/setuptools), [cffi](https://cffi.readthedocs.io), [pycparser](https://github.com/eliben/pycparser) | pulled in by the libraries above and by PyInstaller | MIT, MIT-0, BSD-3-Clause |
| OpenSSL, libffi, Microsoft Visual C++ runtime | part of the Python runtime on Windows | Apache-2.0, MIT, Microsoft redistributable terms |

Each library's own licence file is copied into the build, in `LICENSES/packages/<name>-<version>/` next to the
program (`packaging/stamp_build.py` does this from the build environment).

### The packaged app as a whole

The code Kanzen's authors wrote is MIT, and stays MIT. A packaged build (the app folder or the installer)
is more than that code. It also contains:

- two Kindle Comic Converter files under the GPL-3.0-or-later (`image.py`, `dualmetafix.py`),
- text-unidecode, used under its GPL option,
- PyMuPDF and MuPDF under the AGPL-3.0.

A packaged build is therefore distributed, as a whole, under the GNU General Public License version 3 or
later, and, because PyMuPDF is in it, under the GNU Affero General Public License version 3. Anyone who
receives a build may use, study, change and pass it on under those terms, and is entitled to its complete
corresponding source: this repository, https://github.com/fujiason/kanzen, at the version of the build,
plus the libraries listed above at the versions in `requirements-lock.txt`. If you pass a build on, keep it
open in the same way. The full licence texts are in `LICENSES/GPL-3.0.txt` and `LICENSES/AGPL-3.0.txt`,
which ship inside every build.

Building without PyMuPDF removes the AGPL part (PDF input and output then stop working); the GPL part
remains because of the two KCC files.

## Not included

MOBI/AZW3 output uses Amazon's KindleGen (part of Kindle Previewer 3) if it is installed on the computer.
It is not distributed with this app.

The app can search and download from third-party websites. It is not affiliated with, or endorsed by, any
of them, or by Amazon, Kobo, reMarkable, Wikipedia, MangaDex or HakuNeko. Names are used only to say what
the app works with.

## Licence texts

### Kindle Comic Converter (ISC)

```
ISC LICENSE

Copyright (c) 2012-2025 Ciro Mattia Gonano <ciromattia@gmail.com>
Copyright (c) 2013-2019 Paweł Jastrzębski <pawelj@iosphe.re>
Copyright (c) 2021-2023 Darodi (https://github.com/darodi)
Copyright (c) 2023-2025 Alex Xu (https://github.com/axu2)

Permission to use, copy, modify, and/or distribute this software for
any purpose with or without fee is hereby granted, provided that the
above copyright notice and this permission notice appear in all
copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL
WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE
AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL
DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA
OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER
TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
```

### Pico CSS (MIT)

```
MIT License

Copyright (c) 2019-2025 Pico (https://picocss.com)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### ECC reviewer prompts (MIT)

```
MIT License

Copyright (c) 2026 Affaan Mustafa

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### PyInstaller bootloader exception

PyInstaller is distributed under the GPL-2.0-or-later with a special exception: its bootloader, the part
that ends up inside a packaged app, may be combined with other programs and distributed without any
restriction coming from PyInstaller's licence. Full text:
https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt
