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
- **Reads the text.** A fast reader (RapidOCR) reads each page within seconds of saving it and checks it against your
  **word list** of surnames, army numbers, units and so on. Matches are highlighted on the photo and in the text.
- **Deep read (optional).** A slower, more accurate reader (Qwen3-VL 2B, run locally by llama.cpp) re-reads the parts
  the fast reader found hard, mostly handwriting and filled-in forms. It runs in the background only when the fast
  reader is idle. The open piece goes first; when it has nothing left, other pieces are deep read. While it is working on the page you are viewing, the **Page text** heading shows its progress and
  a rough time left, e.g. *◆ Deep reading now (area 2 of 4) · about 3 min left*. Its text can be wrong, so always
  check what it reads against the photo.
- **Review and analysis.** You can go through the pages, accept or reject possible matches, and see every match
  across a piece. Find (Ctrl+F) steps through hits on the photo and in the text, and **H** switches the outlines
  between all, matches only and none.
- **Notes.** Notes, tags and numbered pins on any page. They stay with the page through retake, re-crop, rotate and
  re-detect, and are exported to `notes.csv` (and, if you wish, into the PDF).
- **New words as you go.** Select a word in the page text to highlight it across the piece or add it to your word list.
- **Items.** Mark where each item (e.g. a monthly diary) starts, by hand or by accepting a "looks like a cover"
  suggestion. Items can be filtered and become PDF bookmarks.
- **Awkward documents.** A per-piece "loose sheets" mode, per-piece crop setting and warnings to ignore, and
  "Re-detect all pages" with a before-and-after look and undo.
- **Before you leave.** One check (settings menu) that the backup of every piece is complete and identical, and that
  nothing in the open piece is still to retake, skipped, missing or unread.
- **Date index.** Analysis → Dates lists every dated entry in date order, e.g. to find a day in a war diary.
- **Names and network.** People, places, organisations and dates are found on the pages, with their different spellings
  put together. Analysis → Network draws how they join your documents: bigger means mentioned more often. Sliders set how
  near two places (town, county, region, country, wider region) or dates (day to year) must be to count as the same.
- **Search by meaning.** *Apulia* also finds Bari, *March 1945* also finds 12.3.45 and *XIII Corps* also finds 13 Corps.
- **Translation.** French and German into English on your own computer; other languages through DeepL, with your own key.
- **Copy citation** (Ctrl+Shift+C). A reference for the page or selected pages, ready to paste into your notes.
- **Export.** It makes a PDF of the piece, plus CSV files of the text and matches that open in Excel.

Everything runs on your own computer, and no page images or text are sent anywhere, with one exception that is off until
you set it up: if you add a DeepL key and press **Send to DeepL**, the text of that page is sent to DeepL.

## What you need

- Windows 10 or 11
- Python 3.13 (other recent versions may work; 3.13 is the one tested)
- An Android phone with **USB debugging** or **Wireless debugging** turned on (Settings → About phone → tap *Build number* seven
times, then Settings → System → Developer options → USB debugging / Wireless debugging)
- [Android platform tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), either on your PATH
  or with its location set in Settings
- A camera app on the phone: the Pixel camera or Open Camera
- For the deep read: about 2.3 GB of disk space and a reasonably modern processor (it runs on the CPU)

## Installing

From the project folder, in a terminal:

```bat
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

To use the deep read, install it as well. This downloads llama.cpp and the Qwen3-VL 2B model, about 2.3 GB:

```bat
.venv\Scripts\python tools\get_deep_reader.py
```

The files go to `%LOCALAPPDATA%\PageTurner\engines`, not the project folder, so a OneDrive-synced folder doesn't
have to sync 2 GB. If you already have the `.gguf` files, run `--models-from DIR` to copy them instead of
downloading. To install somewhere else, run `--dest DIR` and set `deep_read_dir` to that folder.

To use names, places and translation, press **Download** at the top of Analysis → Names and Analysis → Translation, or run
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
| `_originals\` | the photos as taken, so a crop can always be redone |
| `_replaced\` | photos replaced by a retake |
| `_export\` | the PDF and its summary |
| `_notes\`, `notes.csv` | notes, tags, pins and items (in the save folder, not the piece's folder) |
| `_ocr\`, `ocr_pages.csv`, `matches.csv` | the text read from each page, and every word-list match |
| `_deep\` | the deep read of each page's hard parts |
| `_names\` | the names found on each page, and your corrections to them (in the save folder) |
| `_translations\` | the translations you have made (in the save folder) |
| `capture_log.csv` | one line for every photo taken |

## Running the tests

```bat
.venv\Scripts\python -m pytest -q
```

Some tests use the example photos in `.examples\` and are skipped if that folder is missing.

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
| `leaving_check.py` | the "before you leave" check of the backup and unresolved pages |
| `dates.py` | finding dates on pages for the date index |
| `ner.py`, `places.py`, `entities.py`, `name_index.py` | finding names, where places are, putting spellings together and the network, and doing it in the background |
| `translate.py`, `secret.py` | translation on this computer or by DeepL, and keeping the DeepL key encrypted |
| `language_models.py` | what the name finder and translation need, and downloading it |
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
- List of places: [GeoNames](https://www.geonames.org/), licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
