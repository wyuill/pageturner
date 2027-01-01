# PageTurner technical notes

For developers. See also the [README](README.md) and the [user guide](GUIDE.md).

## Installing from the source

For developers, and for computers that won't run the program from the zip.

1. On [the GitHub page](https://github.com/wyuill/pageturner), press **Code**, then **Download ZIP**, and extract it somewhere
   you will keep it.
2. Open the folder until you can see `app.py`. Click the address bar at the top of the window, type `cmd` and press Enter.
3. Paste these lines one at a time, pressing Enter after each and waiting for it to finish:

   ```bat
   winget install -e --id Python.Python.3.13
   py -3.13 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   .venv\Scripts\python tools\make_shortcut.py
   ```

4. Start PageTurner from its icon on the desktop or in the Start menu.

The first line installs Python 3.13; leave it out if you have it. If `py` is not recognised after it, close the black window and
open it again as in step 2. Run the last line again if you move the folder.

## Making the Windows program

A tag makes GitHub build the zip and put it in a release (`.github/workflows/release.yml`). Raise `VERSION` in
`pageturner/settings.py` first; the tag must be the same, for example `v0.3.0`. **Run workflow** on the Actions page builds it
without a release. To build it here:

```bat
.venv\Scripts\pip install -r requirements-build.txt
.venv\Scripts\python tools\build_exe.py
```

The program is tried before it is zipped (`app.py --check FILE`). It keeps its settings in `%LOCALAPPDATA%\PageTurner`. Google's
terms do not allow passing on `adb`, so it is not in the zip: the app downloads it from Google (`pageturner/phone_tool.py`).

## Running from a terminal

```bat
.venv\Scripts\python app.py
```

## Command-line options

| Command | What it does |
| --- | --- |
| `python app.py --demo` | Try the app without a phone. Example photos in `.examples\` act as the camera, and settings and output are kept separate (`demo_config.json`, `demo_output\`). |
| `python app.py --version` | Print the version. |
| `python app.py --size 1366x768` | Open the window at a set size, for checking layouts. |
| `python tools\process_examples.py [photos] [out]` | Run page detection on a folder of photos and save a contact sheet to check by eye. |
| `python tools\mark_corners.py [photos]` | Mark the true page corners (and covers, hands, cut-offs) in a folder of photos. |

## Better models

PageTurner is made to run on an ordinary laptop, without the internet and without sending your photos anywhere. So its models are light ones:
RapidOCR for reading, GLM-OCR or Qwen3-VL 2B for the deep read, small ones for names, outlines and translation. **There are models that read much better**,
above all handwriting: larger ones for a computer with a strong graphics card, and online services. It may be possible to connect one. There is
no setting for it (other than DeepL for translation), so it takes some programming:

- **The deep read** is the easiest to change. `pageturner/deep_read.py` talks to llama.cpp over the common "chat completions" interface. Another model
  in llama.cpp's format needs an entry in `MODELS` (and in `pageturner/deep_install.py`, to be downloaded), and is then in Settings too; another program or service with that interface needs its address in `Server.read`,
  and usually a key. Raise `VERSION` afterwards, so that pages read earlier are offered again. What is left out as made up goes by how sure the
  model was of each word, which not every service tells, and was tuned on the present models: test it on pages you know.
- **The fast reader** is `pageturner/ocr.py`. Another one must give each line's text, its place on the page and how sure it was.

An online service gets a copy of your pages, may keep it, and usually costs money for each page. Check first that the archive's rules,
copyright and data protection allow it. A better model still makes mistakes, so go on checking against the photo.

## How page edges are found

The page is separated from the desk by colour (OpenCV GrabCut), so coloured paper is not penalised. A page is only
perspective-corrected when its outline is confident and shaped like a page; otherwise it is cropped loosely or kept
whole. Where the picture looks the same on both sides of one edge (a fold, not the edge of the paper), the crop keeps
everything beyond that edge. Thin tracing paper on a wooden desk can still be found wrongly; the original photo is
always kept. "Cut off" (red) needs the page to actually touch the photo's edge along a good part of a side, and "hand over
the page" needs skin colour reaching in from the frame. A page merely near the edge or with a ragged outline is amber.

Once a page has been read, `pageturner/sheets.py` can crop it down to one sheet. SlimSAM, a small outlining model (40 MB, turned on in
Settings), outlines every sheet in the photo; the page is the smallest one with real paper edges that holds at least 90% of the letters
read. The whole file is kept if no sheet does, or if there is another sheet below it or one with strong writing of its own. This runs in the
text reader's low-priority process. `page_detect.slope` then works out how much the lines slope, from where the reader found them, and the
page is flattened so that they are level. The page is read again afterwards.

`page_detect.two_pages` tells whether a photo of one page holds two: there must be a clear edge along nearly the whole length about the
middle, and print on both sides of it. `find_fold` finds that edge, and is also where photos of two pages are cut (or, if there is none, at
the shadow in the fold). The halves of page 3 are
called `3_1` and `3_2` (`pages.Half`), so that no other page changes its number. `pageturner/rename_page.py` renames all of a page's files or none, and
finishes at the next start if it was cut short.

When pages come out differently, raise `VERSION` in `pageturner/page_detect.py`; for the deep read, the one in `pageturner/deep_read.py`. The fast reader goes by the
version of the `rapidocr` package. **Crop and read again**, in the settings menu, then offers the older pages.

To judge a change to the detector, mark a folder of photos once, then compare scores:

```bat
.venv\Scripts\python tools\process_examples.py .examples examples_out --save before.json
rem change the detector, then:
.venv\Scripts\python tools\process_examples.py .examples examples_out --compare before.json
```

## Settings files

Settings are read from three places, each one overriding the one before:

1. the built-in defaults (in `pageturner/settings.py`)
2. **`config.json`**: shared starting settings, kept in the repository. A new copy of PageTurner starts from these.
3. **`capture_config.json`**: your own settings, saved as you change them. It is not committed.

To update `config.json` from your current settings, open **Settings**, then **More options** under Saving, and press **Save and export to config.json**.
Personal and machine-specific settings are left out of the export: the save and backup folders, the word list and
file list paths, the adb path, the phone serial, the deep-reader folder, the camera picture area, the last piece and
the window layout.

If `capture_config.json` can't be read (for example after a hand edit that broke it), it is renamed to
`capture_config.json.unreadable` rather than overwritten. Windows paths typed with single backslashes are read
correctly.

## Running the tests

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q -n 4
```

`-n 4` runs four at a time: about as many as the computer has real cores is quickest, and with more some tests can fail for lack of time or memory.

While you work on something, run its own test file, and these, which leave out the tests that open the whole window and take under a minute:

```bat
.venv\Scripts\python -m pytest -q -n 4 -m "not window"
```

Run all of them before you commit. If pytest does not know `-n`, run the first line: it installs what the tests need. Some tests use the example photos in `.examples\` and are
skipped if that folder is missing. GitHub runs them for every push and pull request (`.github/workflows/tests.yml`).

## Project layout

The modules are in the `pageturner` folder; `app.py`, `tools`, `tests` and `assets` are at the top.

| File | Purpose |
| --- | --- |
| `app.py` | entry point |
| `pageturner/engine.py` | capture loop: watches the live view and takes and saves photos |
| `pageturner/engine_split.py`, `pageturner/engine_crop.py` | parts of the engine: two pages found in one photo; cropping pages again, with undo |
| `pageturner/page_rules.py` | what the warnings on a page are, how serious, what to say about each, and which count for a piece |
| `pageturner/pages.py` | page numbers, where a page's files are, and its record |
| `pageturner/waiting.py` | photos taken but not saved yet, so that none is forgotten |
| `pageturner/leftovers.py` | removes old copies of processed pages |
| `pageturner/phone.py`, `pageturner/phone_banner.py` | phone control over adb, and the optional status banner on the phone (Tasker) |
| `pageturner/page_detect.py`, `pageturner/adjust.py`, `pageturner/image_checks.py` | finding page edges, flattening, and photo quality checks |
| `pageturner/ocr.py`, `pageturner/deep_read.py` | the fast reader and the background deep reader |
| `pageturner/wordlist.py`, `pageturner/search.py`, `pageturner/results.py` | word-list matching, search, and stored results |
| `pageturner/notes.py`, `pageturner/geometry.py` | notes, tags, pins and items; mapping pins between the original photo and the page |
| `pageturner/covers.py` | suggesting which pages start a new item |
| `pageturner/textfix.py` | your corrections to the text: laid over what was read, and found again when a page is read again |
| `pageturner/backup.py`, `pageturner/leaving_check.py` | what belongs in the backup and copying it; the "before you leave" check |
| `pageturner/applog.py` | the log of errors |
| `pageturner/findings.py` | your findings on a person, place or period: write-ups, the table, their copies to read and for Excel |
| `pageturner/mdtext.py` | which parts of what you type are Markdown, so that nothing else is changed or left out |
| `pageturner/own_files.py` | keeping the files of your own work safe: held files, earlier copies, the backup |
| `pageturner/dates.py` | finding dates on pages for the date index |
| `pageturner/when.py`, `pageturner/where.py` | the date and place of a finding, rough or exact, for the table, timeline and map |
| `pageturner/ner.py`, `pageturner/places.py`, `pageturner/entities.py`, `pageturner/name_index.py` | finding names, where places are, putting spellings together and the network, and doing it in the background |
| `pageturner/translate.py`, `pageturner/secret.py` | translation on this computer or by DeepL, and keeping the DeepL key encrypted |
| `pageturner/sheets.py` | which one sheet of an open file is the page |
| `pageturner/rename_page.py` | giving a page another number: 3 becomes 3_1 when its photo is split |
| `pageturner/deep_install.py` | downloading the deep reader |
| `pageturner/language_models.py` | what the name finder, translation and `sheets.py` need, and downloading it |
| `pageturner/citation.py` | the reference copied for the pages you are looking at |
| `pageturner/export_pdf.py` | PDF export |
| `pageturner/excel.py` | keeps Excel from taking text in the CSV files for a sum |
| `pageturner/file_list.py`, `pageturner/recent.py` | your list of pieces to photograph; the pieces opened lately |
| `pageturner/updates.py`, `pageturner/selfcheck.py` | is there a newer version; is this copy of the program whole (`--check`) |
| `pageturner/settings.py` | default settings and the app version |
| `pageturner/ui/` | the Qt (PySide6) interface |
| `pageturner/ui/controller.py`, `pageturner/ui/control/` | joins the engine and the window. The controller is one object in parts: pages, what is left to review in other pieces, reading, deep read, capturing, changing, notes, words, downloads |
| `pageturner/ui/guide.py` | the two illustrated guides, also used for this page |
| `tools/` | deep-reader and language-model installers, page-detection scoring and corner marking, and the pictures of the app guide (`draw_guide.py`) |
| `tests/` | pytest tests |

## Credits

- Letters: [Source Sans 3](https://github.com/adobe-fonts/source-sans) by Adobe, under the SIL Open Font License (`assets/SourceSans3-LICENSE.md`).
- Name finder: [bert-base-NER](https://huggingface.co/dslim/bert-base-NER) by David S. Lim, as converted by Xenova.
- French and German to English: [OPUS-MT](https://github.com/Helsinki-NLP/Opus-MT) by the University of Helsinki, as
  converted by Xenova.
- Sheet finder: [SlimSAM](https://github.com/czg1225/SlimSAM) (Apache 2.0) by Zigeng Chen and others, as converted by Xenova.
- Map outlines: [Natural Earth](https://www.naturalearthdata.com/), public domain.
- List of places: [GeoNames](https://www.geonames.org/), licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
