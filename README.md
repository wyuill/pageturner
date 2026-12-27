# PageTurner

Version 0.2

PageTurner is a Windows desktop app for photographing archive documents and books with an Android phone. It checks
each page as you go and reads the text. It was built for work in an archive reading room: you order a *piece* (for
example `ABC 12/345`), turn its pages one at a time, and PageTurner gives you a clean, readable PDF and tells you which
pages mention the names, numbers or units you are looking for.

## What it does

- **Takes the photos for you.** It watches the phone's live camera over USB and takes a photo once a new page is in
  view and still. You can also press Space to take each one yourself. It notices when the page hasn't been turned, so
  you don't get the same page twice.
- **Checks each page.** It finds the page edges, flattens and crops the page, and warns you when a photo is blurry,
  cut off, too dark, has glare, or repeats the last page. A red or amber banner tells you what to fix, with a one-key
  retake.
- **Crops to one sheet (optional) and levels the lines.** In an open file it can leave out the papers turned over above the page, and
  the bigger sheet a small one lies on. If another sheet may matter too, the whole file is kept. Slanting lines are levelled.
- **Splits two pages in one photo.** As it is taken, if you say that every photo shows two; or later, in Review. When a photo taken as one
  page looks like two, it warns you, or splits it by itself if you choose that in Settings. Page 3 becomes `3_1` and `3_2`, and no other page
  changes its number.
- **Reads the text.** A fast reader (RapidOCR) reads each page within seconds of saving it and checks it against your
  **word list** of surnames, army numbers, units and so on. Matches are highlighted on the photo and in the text.
- **Deep read (optional).** A slower, more accurate reader (Qwen3-VL 2B, run locally by llama.cpp) re-reads the parts
  the fast reader found hard, mostly handwriting and filled-in forms. It runs in the background only when the fast
  reader is idle. The open piece goes first; when it has nothing left, other pieces are deep read. While it is working on the page you are viewing, the **Page text** heading shows its progress and
  a rough time left, e.g. *◆ Deep reading now (area 2 of 4) · about 3 min left*. A model like this can make text up. What it
  was only guessing at is left out (and can be shown and put back), but not every mistake is caught, so always check it
  against the photo.
- **Correct the text.** Press **Correct** above a page's text to type over mistakes, or remove lines that are not on the page.
  The corrected text is used everywhere: search, matches, dates, entities, translation and exports. What was read is kept, so
  it can always be put back.
- **Review and analysis.** You can go through the pages, accept or reject possible matches, and see every match
  across a piece, or only the terms you tick. Find (Ctrl+F) steps through hits on the photo and in the text, with or
  without similar spellings, and **H** switches the outlines between all, matches only and none. Every page listed can
  be copied, tagged or cited from the list.
- **Notes.** Notes, tags and numbered pins on any page. They stay with the page through retake, re-crop, rotate and
  re-detect, and are exported to `notes.csv` (and, if you wish, into the PDF). Tags used in any piece are suggested as
  you type.
- **New words as you go.** Select a word in the page text to highlight it across the piece or add it to your word list.
- **Items.** Mark where each item (e.g. a monthly diary) starts, by hand or by accepting a "looks like a cover"
  suggestion. Items can be filtered and become PDF bookmarks.
- **Awkward documents.** A per-piece "loose sheets" mode, per-piece crop setting and warnings to ignore, and
  "Re-detect all pages" with a before-and-after look and undo.
- **Bring pages up to date.** After an update of PageTurner or its models, crop, read or deep read the pages made by an older version again,
  in one piece or in all of them (settings menu).
- **Before you leave.** One check (settings menu) that the backup of every piece is complete and identical, and that
  nothing in the open piece is still to retake, skipped, missing or unread.
- **Date index.** Analysis → Dates lists every dated entry in date order, e.g. to find a day in a war diary. Show one year,
  or dates on, before, after, between or around the ones you type.
- **Entities and network.** People, places, organisations and dates are found on the pages, with their different spellings
  put together. Where two are the same thing under different names, select them and press **Combine**. Your tags are listed too, and can be combined with names. Analysis → Network draws how they join your documents: bigger means mentioned more often. Sliders set how
  near two places (town, county, region, country, wider region) or dates (the same day, or within a week, a month, 3 months or a
  year of each other) must be to count as the same.
- **Search** covers the text of the pages and your notes, tags and item titles, and says which it was found in.
- **Search by meaning.** *Apulia* also finds Bari, *March 1945* also finds 12.3.45 and *XIII Corps* also finds 13 Corps.
- **Translation.** French and German into English on your own computer; other languages through DeepL, with your own key.
- **Cite** (a button beside the page text, or Ctrl+Shift+C). A reference for the page or selected pages, ready to paste into your notes.
- **What is going on.** Five signs at the top right show cropping again, reading, the deep read, finding names and
  translating; hover over them for how much is left and roughly how long. Click them to stop cropping again.
- **Export.** It makes a PDF of the piece, plus CSV files of the text and matches that open in Excel.

Everything runs on your own computer, and no page images or text are sent anywhere, with one exception that is off until
you set it up: if you add a DeepL key and press **Send to DeepL**, the text of that page is sent to DeepL.

## Taking better photos

Ask the reading room staff first what is allowed. These steps cost a little time and save crops to mend and pages to photograph again:

- **Cover the table** with plain paper of a different colour, in strong contrast to your pages. Page edges are found by colour.
- **Hide the other pages.** Slide a clean blank sheet (A3, say) under the page you are photographing, and lay one over pages turned over
  beside or above it. Writing on them can show through or be read as part of your page. This takes the most time, so keep it for thin
  paper and files of loose sheets. Never force a page that is bound or fastened.
- **Photograph the right way up.** Turned pages are put right by themselves, but that is slower and now and then goes wrong.
- **Even light**, without shadows or a lamp reflected in the page.

## What to be careful about

PageTurner helps you find things; it does not replace looking at the photo. **Finding nothing does not mean nothing is
there.** Check the photo before you quote, cite or rule anything out.

- **Reading the text (OCR).** Good with clear print and typing; poor with handwriting, faint carbon copies, stains and
  tables. "% read" is how sure the reader was, not how much is right.
- **Deep read.** Better with handwriting, but it guesses, and can write fluent words, names and dates that are not on the
  page. Most of this is noticed and left out, not all of it. Correct or remove what is wrong.
- **Matches and search** look in the text that was read, so a misread name can be missed.
- **Photo checks and cropping.** Page edges, blur, glare, hands and unturned pages are judged by rules of thumb. A green
  page can still have a fault, and a crop can be wrong. The whole photo is always kept.
- **Two pages in one photo** are only noticed when there is print on both. In a trial 15 of 20 were, with no false alarms on 78 others.
- **Splitting a page you have cited:** image 3 is then `3_1` and `3_2`, so say which of the two you meant. All other numbers stay right.
- **Entities.** Some names are missed, some are wrong, and two people with the same name are put together. Unusual spellings
  stay apart until you combine them.
- **Places.** Only towns and villages of about 500 people or more are known, not farms, hills, rivers or map references.
  Where several places share a name, the likeliest is chosen, by size and by the country the documents mention most.
  Counties, regions and countries are today's, not those of the time, and are areas, not distances: two villages either
  side of a border only meet at a wider setting.
- **Dates** are read as day before month, and a missing year is taken from the page if it gives only one.
- **Translation** is for getting the gist, not for quoting. It is done a sentence at a time by a small model, and misread
  words are translated as they stand.
- **Citations** use PageTurner's image numbers, not the archive's folio numbers.
- **Times left** are estimates, learnt from the pages read on your computer.

## Better models

PageTurner is made to run on an ordinary laptop, without the internet and without sending your photos anywhere. So its models are light ones:
RapidOCR for reading, Qwen3-VL 2B for the deep read, small ones for names, outlines and translation. **There are models that read much better**,
above all handwriting: larger ones for a computer with a strong graphics card, and online services. It may be possible to connect one. There is
no setting for it (other than DeepL for translation), so it takes some programming:

- **The deep read** is the easiest to change. `deep_read.py` talks to llama.cpp over the common "chat completions" interface. A larger model
  in llama.cpp's format needs its two files named in `FILES`; another program or service with that interface needs its address in `Server.read`,
  and usually a key. Raise `VERSION` afterwards, so that pages read earlier are offered again. What is left out as made up goes by how sure the
  model was of each word, which not every service tells, and was tuned on the present model: test it on pages you know.
- **The fast reader** is `ocr.py`. Another one must give each line's text, its place on the page and how sure it was.

An online service gets a copy of your pages, may keep it, and usually costs money for each page. Check first that the archive's rules,
copyright and data protection allow it. A better model still makes mistakes, so go on checking against the photo.

## What you need

- Windows 10 or 11
- Python 3.13 (other recent versions may work; 3.13 is the one tested)
- An Android phone with **USB debugging** or **Wireless debugging** turned on (Settings → About phone → tap *Build number* seven
times, then Settings → System → Developer options → USB debugging / Wireless debugging)
- [Android platform tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), either on your PATH
  or with its location set in Settings
- A camera app on the phone: the Pixel camera or Open Camera
- For the deep read: about 2.3 GB of disk space, about 2 GB of free memory while it is reading (given back when it has
  nothing to do) and a reasonably modern processor (it runs on the CPU)

## Installing

From the project folder, in a terminal:

```bat
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

`requirements.txt` gives the exact versions PageTurner was tested with. If you installed an earlier version of PageTurner,
make the environment afresh, as two of the packages it used (`opencv-python` and `PySide6`) are replaced by smaller ones: close
PageTurner, delete the `.venv` folder and run the two lines above.

To use the deep read, install it as well. This downloads llama.cpp and the Qwen3-VL 2B model, about 2.3 GB. They are fixed
versions, and each file is checked against its published fingerprint before it is used. It can then also
use the graphics chip, which is often faster but made up more on hard areas in a small test: turn that on in Settings, Reading
the text (another 31 MB).

```bat
.venv\Scripts\python tools\get_deep_reader.py
```

The files go to `%LOCALAPPDATA%\PageTurner\engines`, not the project folder, so a OneDrive-synced folder doesn't
have to sync 2 GB. If you already have the `.gguf` files, run `--models-from DIR` to copy them instead of
downloading. To install somewhere else, run `--dest DIR` and set `deep_read_dir` to that folder.

To use names, places and translation, press **Download** at the top of Analysis → Entities and Analysis → Translation, or run
this, which downloads all of it (about 350 MB):

```bat
.venv\Scripts\python tools\get_language_models.py
```

## Running

Double-click **`pageturner.bat`**, or run:

```bat
.venv\Scripts\python app.py
```

Then:

1. Connect the phone, unlock it and open the camera app. The phone icon at the top turns green.
2. Type the piece reference in the **Piece** box and press Enter.
3. Choose **Auto** (photos are taken when the page is still) or **Space** (you press Space). Then choose one page per
   photo, two side by side (an open book) or two stacked.
4. Press **Start capturing**, then turn a page and hold still. When the banner turns green, turn to the next page.
5. When the piece is done, press **Export PDF**.

Press **F1** in the app for the full help.

### Other options

| Command | What it does |
| --- | --- |
| `python app.py --demo` | Try the app without a phone. Example photos in `.examples\` act as the camera, and settings and output are kept separate (`demo_config.json`, `demo_output\`). |
| `python app.py --version` | Print the version. |
| `python app.py --size 1366x768` | Open the window at a set size, for checking layouts. |
| `python tools\process_examples.py [photos] [out]` | Run page detection on a folder of photos and save a contact sheet to check by eye. |
| `python tools\mark_corners.py [photos]` | Mark the true page corners (and covers, hands, cut-offs) in a folder of photos. |

## How page edges are found

The page is separated from the desk by colour (OpenCV GrabCut), so coloured paper is not penalised. A page is only
perspective-corrected when its outline is confident and shaped like a page; otherwise it is cropped loosely or kept
whole. Where the picture looks the same on both sides of one edge (a fold, not the edge of the paper), the crop keeps
everything beyond that edge. Thin tracing paper on a wooden desk can still be found wrongly; the original photo is
always kept. "Cut off" (red) needs the page to actually touch the photo's edge along a good part of a side, and "hand over
the page" needs skin colour reaching in from the frame. A page merely near the edge or with a ragged outline is amber.

Once a page has been read, `sheets.py` can crop it down to one sheet. SlimSAM, a small outlining model (40 MB, turned on in
Settings), outlines every sheet in the photo; the page is the smallest one with real paper edges that holds at least 90% of the letters
read. The whole file is kept if no sheet does, or if there is another sheet below it or one with strong writing of its own. This runs in the
text reader's low-priority process. `page_detect.slope` then works out how much the lines slope, from where the reader found them, and the
page is flattened so that they are level. The page is read again afterwards.

`page_detect.two_pages` tells whether a photo of one page holds two: there must be a clear edge along nearly the whole length about the
middle, and print on both sides of it. `find_fold` finds that edge, and is also where photos of two pages are cut (or, if there is none, at
the shadow in the fold). The halves of page 3 are
called `3_1` and `3_2` (`pages.Half`), so that no other page changes its number. `rename_page.py` renames all of a page's files or none, and
finishes at the next start if it was cut short.

When pages come out differently, raise `VERSION` in `page_detect.py`; for the deep read, the one in `deep_read.py`. The fast reader goes by the
version of the `rapidocr` package. **Bring pages up to date** then offers the older pages.

To judge a change to the detector, mark a folder of photos once, then compare scores:

```bat
.venv\Scripts\python tools\process_examples.py .examples examples_out --save before.json
rem change the detector, then:
.venv\Scripts\python tools\process_examples.py .examples examples_out --compare before.json
```

## Word list and file list

- **Word list** (`.csv`): the terms to look for. Start from `word_list_template.csv`. Its columns are `term`,
  `group`, `strength` (HIT, MAYBE or INFO), `needs_context`, `variants` (separated by `|`), `source` and `note`.
  Close spellings and one wrong digit are found as possible (MAYBE) matches.
- **File list** (`.xlsx`): your order plan. With it, you can pick piece references from a list. Start from
  `file_list_template.xlsx`. Its columns are Rank, Reference, Title, Dates, Day and Importance.

Load both in **Settings**.

## Settings files

Settings are read from three places, each one overriding the one before:

1. the built-in defaults (in `settings.py`)
2. **`config.json`**: shared starting settings, kept in the repository. A new copy of PageTurner starts from these.
3. **`capture_config.json`**: your own settings, saved as you change them. It is not committed.

To update `config.json` from your current settings, open **Settings** and press **Save and export to config.json**.
Personal and machine-specific settings are left out of the export: the save and backup folders, the word list and
file list paths, the adb path, the phone serial, the deep-reader folder, the camera picture area, the last piece and
the window layout.

If `capture_config.json` can't be read (for example after a hand edit that broke it), it is renamed to
`capture_config.json.unreadable` rather than overwritten. Windows paths typed with single backslashes are read
correctly.

## Where things are saved

Photos go to the save folder (default
`%USERPROFILE%\PageTurner\output`), with one folder per piece:

| | |
| --- | --- |
| `PIECE_0001.jpg` | the flattened, cropped page |
| `PIECE_0003_1.jpg`, `PIECE_0003_2.jpg` | the two pages of a photo that was split after it was taken |
| `_originals\` | the photos as taken, so a crop can always be redone |
| `_replaced\`, `_redetect_undo\` | pages as they were before a retake or before they were cropped again |
| `_export\` | the PDF and its summary |
| `_notes\`, `notes.csv` | notes, tags, pins, items and corrections to the text (in the save folder, not the piece's folder) |
| `_ocr\`, `ocr_pages.csv`, `matches.csv` | the text read from each page, and every word-list match (`_ocr\_matches.json` only makes starting faster and can be deleted) |
| `_deep\` | the deep read of each page's hard parts |
| `_names\` | the names found on each page, and your corrections to them (in the save folder) |
| `_translations\` | the translations you have made (in the save folder) |
| `capture_log.csv` | one line for every photo taken |

With a backup folder set, the pages, photos, notes, corrections and translations are copied there too. Errors are written to
`%LOCALAPPDATA%\PageTurner\pageturner.log` (settings menu, **Show the log of errors**); it never holds the text of your pages.

## Running the tests

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q -n 3
```

`-n 3` runs three at a time; leave it out to run them one by one. Some tests use the example photos in `.examples\` and are
skipped if that folder is missing. GitHub runs them for every push and pull request (`.github/workflows/tests.yml`).

## Project layout

| File | Purpose |
| --- | --- |
| `app.py` | entry point |
| `engine.py` | capture loop: watches the live view and takes and saves photos |
| `phone.py`, `phone_banner.py` | phone control over adb, and the optional status banner on the phone (Tasker) |
| `page_detect.py`, `adjust.py`, `image_checks.py` | finding page edges, flattening, and photo quality checks |
| `ocr.py`, `deep_read.py` | the fast reader and the background deep reader |
| `wordlist.py`, `search.py`, `results.py` | word-list matching, search, and stored results |
| `notes.py`, `geometry.py` | notes, tags, pins and items; mapping pins between the original photo and the page |
| `covers.py` | suggesting which pages start a new item |
| `textfix.py` | your corrections to the text: laid over what was read, and found again when a page is read again |
| `backup.py`, `leaving_check.py` | what belongs in the backup and copying it; the "before you leave" check |
| `applog.py` | the log of errors |
| `dates.py` | finding dates on pages for the date index |
| `ner.py`, `places.py`, `entities.py`, `name_index.py` | finding names, where places are, putting spellings together and the network, and doing it in the background |
| `translate.py`, `secret.py` | translation on this computer or by DeepL, and keeping the DeepL key encrypted |
| `sheets.py` | which one sheet of an open file is the page |
| `rename_page.py` | giving a page another number: 3 becomes 3_1 when its photo is split |
| `language_models.py` | what the name finder, translation and `sheets.py` need, and downloading it |
| `citation.py` | the reference copied for the pages you are looking at |
| `export_pdf.py` | PDF export |
| `settings.py` | default settings and the app version |
| `ui/` | the Qt (PySide6) interface |
| `tools/` | deep-reader and language-model installers, page-detection scoring and corner marking |
| `tests/` | pytest tests |

## Credits for downloaded parts

- Name finder: [bert-base-NER](https://huggingface.co/dslim/bert-base-NER) by David S. Lim, as converted by Xenova.
- French and German to English: [OPUS-MT](https://github.com/Helsinki-NLP/Opus-MT) by the University of Helsinki, as
  converted by Xenova.
- Sheet finder: [SlimSAM](https://github.com/czg1225/SlimSAM) (Apache 2.0) by Zigeng Chen and others, as converted by Xenova.
- List of places: [GeoNames](https://www.geonames.org/), licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
