# PageTurner

Version 0.2

PageTurner is a Windows desktop app for photographing archive documents and books with an Android phone. It checks
each page as you go and reads the text. It was built for work in an archive reading room: you order a *piece* (for
example `ABC 12/345`), turn its pages one at a time, and PageTurner gives you a clean, readable PDF and tells you which
pages mention the names, numbers or units you are looking for.

## What it does

- **Takes the photos for you.** It watches the phone's camera over USB and takes a photo once a new page is in view and still. Or press Space for
  each one yourself.
- **Checks each page.** It finds the edges, flattens and crops the page, and warns you when it is blurry, cut off, badly lit or the same as the
  last one. One key takes it again. Two pages in one photo can be split.
- **Doesn't lose photos.** If the cable comes loose or PageTurner is closed too soon, the page stays red until its photo has been copied, and it is
  copied by itself when the phone is back. Photos you already have can be added too.
- **Reads the text.** A fast reader looks for the surnames, numbers and units on your **word list**. An optional slower one (GLM-OCR or Qwen3-VL 2B) reads
  handwriting and filled-in forms again in the background. You can correct the text of any page.
- **Helps you find things.** Search with similar spellings or by meaning (*Apulia* also finds Bari), a list of every date, the people, places
  and organisations named, a picture of how they join your documents, and translation into English.
- **Keeps what you find out.** A write-up and a table of findings, in date order and linked to their pages, for each person, place or period you are
  researching. It also lists the pages about them that you have not used yet.
- **Shows it on a timeline and a map.** Each finding can have a place and a date, exact or rough (*near Foggia*, *early 1944*, *between 6 and 8 June 1944*).
- **Keeps your work together.** Notes (in Markdown), tags, numbered pins, items with bookmarks, and citations ready to paste.
- **Checks before you leave** that every photo is saved and backed up, and nothing is missing or still to retake.
- **Exports** a PDF of the piece, and lists of the text and matches that open in Excel.

Everything runs on your own computer, and no page images or text are sent anywhere, with one exception that is off until
you set it up: if you add a DeepL key and press **Send to DeepL**, the text of that page is sent to DeepL.

Contents: [What you need](#what-you-need) · [Installing](#installing) · [Running](#running) · [How to use PageTurner](#how-to-use-pageturner) · [How to take good photos](#how-to-take-good-photos) ·
[What to be careful about](#what-to-be-careful-about) · [Better models](#better-models) · [Where things are saved](#where-things-are-saved) ·
[For developers](#running-the-tests)

## What you need

- Windows 10 or 11
- Python 3.13 (other recent versions may work; 3.13 is the one tested)
- An Android phone with **USB debugging** or **Wireless debugging** turned on (Settings → About phone → tap *Build number* seven
times, then Settings → System → Developer options → USB debugging / Wireless debugging)
- [Android platform tools](https://developer.android.com/tools/releases/platform-tools) (`adb`), either on your PATH
  or with its location set in Settings
- A camera app on the phone: the Pixel camera or Open Camera
- A stand that holds the phone level above the table
- For the deep read (optional): 1.5 GB of disk space (2.4 GB for the other model) and about 2 GB of free memory while it is reading

## Installing

From the project folder, in a terminal:

```bat
py -3.13 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python tools\make_shortcut.py
```

The last line puts a PageTurner icon on the desktop and in the Start menu. Run it again if you move the folder. The line before it installs exactly the versions PageTurner was tested with. If you installed an earlier version of PageTurner, make the environment afresh, as two
of the packages it used (`opencv-python` and `PySide6`) are replaced by smaller ones: close PageTurner, delete the `.venv` folder and run the
lines above.

The rest is optional, and is downloaded from inside PageTurner:

| | Where | Size |
| --- | --- | --- |
| The deep read, for handwriting | Settings, Reading the text | 1.4 GB (GLM-OCR) or 2.3 GB (Qwen3-VL 2B) |
| Names and places | Analysis, Entities | 130 MB |
| French and German into English | Analysis, Translation | 225 MB |
| Cropping an open file to one sheet | Settings, Saving | 40 MB |

They are fixed versions, checked against their published fingerprints, and go to `%LOCALAPPDATA%\PageTurner\engines`, outside the project folder, so that a
synced folder does not have to sync them. `tools\get_deep_reader.py` and `tools\get_language_models.py` do the same from a terminal; the first can also
copy `.gguf` files you already have (`--models-from DIR`).

## Running

Double-click the **PageTurner** icon on the desktop, or choose it in the Start menu. You can pin it to the taskbar. Without the icon, double-click `pageturner.bat`, or run:

```bat
.venv\Scripts\python app.py
```

Then:

1. Connect the phone, unlock it and open the camera app. The Capture screen says when it is ready.
   Optional: add a [word list and a file list](#word-list-and-file-list).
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

## How to use PageTurner

The numbers in each picture match the lines below it. The same guide is at the top of the help (**F1**), and on the Capture screen before the first photo.
The documents in the pictures are made up.

### Capture: Choose a piece, then start

![Choose a piece, then start](assets/guide/app-1-start.png)

1. **Piece**: type the reference, e.g. ABC 12/345, and press Enter, or pick it from your file list. Each piece has its own folder.
2. **Auto** takes a photo when a new page is still. With **Space** you take each one yourself.
3. **1 page** in each photo, or two that are split: side by side (L/R) or one above the other (T/B).
4. **Start capturing**. This big button always shows the next thing to do.

### Capture: Follow the banner

![Follow the banner](assets/guide/app-2-follow.png)

1. The **banner** says what to do now. Green: turn the page. Red: something needs you.
2. The **page just taken**, as it was saved. Look at it now and then.
3. This button, or R, takes the page again. **Keep** (K) says that the warning doesn't matter.
4. All pages so far. Click one to see it; amber and red ones have a warning.
5. How many are still to retake and to check. Click to go to the next one.

### Review: Look at each page closely

![Look at each page closely](assets/guide/app-3-review.png)

1. Go from page to page with the arrows, or the arrow keys.
2. Scroll to zoom in. Words on your word list are marked. Double-click a spot to look closer.
3. **Crop**: set the corners of the page yourself. The buttons after it take the page again, or keep it as it is.
4. **Read area**: drag a box round writing that was missed, to have it read.
5. Show only the pages to **Retake**, to **Check**, **Unread**, or with **Matches**.

### Review: Find words, correct the text, add notes

![Find words, correct the text, add notes](assets/guide/app-4-text.png)

1. **Find** a word in this piece with the magnifying glass in the corner of the text. The … button beside it chooses similar spellings or exact, and the piece or just this page.
2. **Correct** the text where it was read wrongly. Search and lists then use your version.
3. **Notes**: write about the page, and add tags to find it by.
4. The quotation mark copies a reference to this page, ready to paste.
5. **Add to findings**: write down what you found here about a person, a place or anything else.

### Analysis: Search everything that has been read

![Search everything that has been read](assets/guide/app-5-search.png)

1. Type a name, number or word. Click a result to open its page.
2. Also find similar spellings, such as Smith and Smyth.
3. Search every piece you have photographed, not just this one.
4. Search by meaning: *Apulia* also finds Bari, and *March 1945* also finds 12.3.45.
5. Choose a year, or before, after and between two dates. Leave the word out to see every date, in order.

### Analysis: See what is in the piece

![See what is in the piece](assets/guide/app-6-lists.png)

1. **Matches**: every word on your word list, in its sentence.
2. **Entities**: the people, places and organisations named, however they are spelled.
3. **Network**: which documents those names join, as a picture.
4. **Translation**: French and German pages beside their English. It is in Review too.

### Analysis: Keep what you find out

![Keep what you find out](assets/guide/app-7-findings.png)

1. **Findings** has a page for each person, place, period or anything else you are researching.
2. Write up what you know, with headings, lists and **bold** if you like.
3. Each finding has its date, place and source, in date order. Click a source to see the page. **Timeline and map**, the next tab, draws them.
4. Link it to a name found on the pages, or a tag, to see which pages about it you have not used yet.

### Settings: Settings worth knowing about

![Settings worth knowing about](assets/guide/app-8-settings.png)

1. Not sure where a setting is? Type a word here.
2. **Backup copy in**: a second copy of every page, for example on a USB stick.
3. **Reading the text**: turn on the deep read, which is slower but better at handwriting.
4. **Word list and file list**: the names, numbers and units to look out for, and the pieces to pick from in the Piece box.

**This piece**, **Crop and read again** (for this piece or all of them) and **Before you leave**, the check that everything is saved, are in the settings menu at the top right. **Add photos from this computer** is under More (…) on the Capture
screen, and splitting all pages that look like two, or reading those not read yet, is under the … beside **Pages** in Review.

## How to take good photos

Eight steps, also at the top of the help (**F1**) and on the Capture screen before the first photo.
The one that helps most is step 2, the plain paper between the pages.

### 1. Put the phone on a stand, straight above the table

![Put the phone on a stand, straight above the table](assets/guide/1-table.svg)

- Ask the reading room staff what is allowed: stand, lamp, weights, loose sheets of paper.
- Point the camera straight down, and level. A tilted or hand-held phone gives slanting, blurry pages.
- Plug in the USB cable, unlock the phone and open its camera app. Use the ordinary 4:3 photo setting, without flash.

### 2. Slide plain paper between the page and the ones below

![Slide plain paper between the page and the ones below](assets/guide/2-paper-under.svg)

- In a folder, put it **directly under the page you are photographing**. It hides the pages below, so that their writing isn't picked up, hides the folder and the table, and makes the edges of the page easy to find.
- Use a plain sheet that is **bigger than the page** and **another colour**: dark under white paper, light under brown or blue.
- After each photo, turn the page and slide the sheet under the next one. Never force a page that is bound or fastened.

### 3. Cover the pages beside it

![Cover the pages beside it](assets/guide/3-paper-beside.svg)

- Lay another plain sheet over the facing page, or over the papers you have already turned. Otherwise their writing may be read too.
- If you want both pages, leave them open and choose 2 L/R: one photo then gives two pages.
- Short of time? Do this and the sheet underneath for thin paper and loose sheets first. They need it most.

### 4. Get the whole page in view

![Get the whole page in view](assets/guide/4-whole-page.svg)

- Leave a finger's width of the plain paper showing on every side.
- In the Camera picture a green outline goes round the page. Red means part of it is cut off: follow the arrow.
- Place the page the right way up if you can. It is quicker, and safer than having it turned for you.

### 5. Use even light

![Use even light](assets/guide/5-light.svg)

- Light from both sides is best. Watch for your own shadow, and for a lamp that shines back from glossy paper.
- The line under the Camera picture says if it is too dark or if there is glare.

### 6. Turn the page, let go, hold still

![Turn the page, let go, hold still](assets/guide/6-hands.svg)

- In Auto, the photo is taken once the page is still. Keep your hands out of the picture until the banner turns green.
- If you would rather decide yourself, choose Space and press it for each page.
- Take the first page, then look at it closely in Review before you go on: is it sharp right into the corners?

### 7. Put red pages right straight away

![Put red pages right straight away](assets/guide/7-colours.svg)

- Green is fine. Amber is worth a look: press K to keep it. Red has to be taken again: press R.
- Do it while the page is still in front of you. Finding it again tomorrow takes far longer.

### 8. Before you leave, check that everything is saved

![Before you leave, check that everything is saved](assets/guide/8-before-you-go.svg)

- Choose Before you leave in the settings menu. It looks for pages still to retake, gaps, and photos that are only on the phone.
- If the cable came loose, plug it in again: photos that were missed are copied by themselves.
- Delete photos from the phone only after that.

## What to be careful about

PageTurner helps you find things; it does not replace looking at the photo. **Finding nothing does not mean nothing is
there.** Check the photo before you quote, cite or rule anything out.

- **Reading the text (OCR).** Good with clear print and typing; poor with handwriting, faint carbon copies, stains and
  tables. "% read" is how sure the reader was, not how much is right. Writing that shows through from the back of the paper is
  left out; very faint writing on the same page can be left out with it (use **Read area** in Review to have it read).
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
- **Translation** is made when you ask for it, in Review or Analysis, or by itself once a page has been read (Settings, Entities and
  translation). It is for getting the gist, not for quoting. It is done a sentence at a time by a small model, and misread
  words are translated as they stand.
- **Citations** use PageTurner's image numbers, not the archive's folio numbers.
- **Times left** are estimates, learnt from the pages read on your computer.

## Which deep reader?

Models like these work by **predicting**. From the picture, and the words they have written so far, they work out which words are likely to come next.
So all of them make mistakes, above all where the writing is hard to see, and a wrong name, number or date can look quite right. Each makes
different mistakes, and one that does better on some pages can do worse on others.

There are two to choose from in Settings, Reading the text. This is how they did on 35 hard parts of typed, printed and handwritten pages, compared with a
careful reading by eye, on a laptop (i5-1135G7):

| | Words right | Words made up (after PageTurner left out the guesses) | Time for each part: processor (3 threads), graphics chip |
| --- | --- | --- | --- |
| **GLM-OCR** (used unless you choose) | about 88% | 39 | 7 s, 3 s |
| **Qwen3-VL 2B** | about 85% | 55 | 12 s, 7 to 10 s |

GLM-OCR sometimes leaves out handwriting beside print, without a sign of it. This is a small test, so your own experience may be different. Try both
on a few pages you know (choose the other one, then More, **Read the text again**) and keep the one that suits them.

## Better models

PageTurner is made to run on an ordinary laptop, without the internet and without sending your photos anywhere. So its models are light ones:
RapidOCR for reading, GLM-OCR or Qwen3-VL 2B for the deep read, small ones for names, outlines and translation. **There are models that read much better**,
above all handwriting: larger ones for a computer with a strong graphics card, and online services. It may be possible to connect one. There is
no setting for it (other than DeepL for translation), so it takes some programming:

- **The deep read** is the easiest to change. `deep_read.py` talks to llama.cpp over the common "chat completions" interface. Another model
  in llama.cpp's format needs an entry in `MODELS` (and in `deep_install.py`, to be downloaded), and is then in Settings too; another program or service with that interface needs its address in `Server.read`,
  and usually a key. Raise `VERSION` afterwards, so that pages read earlier are offered again. What is left out as made up goes by how sure the
  model was of each word, which not every service tells, and was tuned on the present models: test it on pages you know.
- **The fast reader** is `ocr.py`. Another one must give each line's text, its place on the page and how sure it was.

An online service gets a copy of your pages, may keep it, and usually costs money for each page. Check first that the archive's rules,
copyright and data protection allow it. A better model still makes mistakes, so go on checking against the photo.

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
version of the `rapidocr` package. **Crop and read again**, in the settings menu, then offers the older pages.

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

Choose both under **Word list and file list** in the settings menu at the top right. The arrow of the Piece box (while there is no file list), the … beside
**Page text** and the **Ready to start?** card go there too.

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
| `_waiting\` | notes of photos that are still only on the phone (gone once they are saved) |
| `_replaced\` | the original photos of pages you have taken again |
| `_redetect_undo\` | only while PageTurner is open: pages as they were before the last "Crop and read again", to undo it with |
| `_export\` | the PDF and its summary |
| `_findings\` | your findings, one file for each subject, with a copy of each to read in any program (`.md`); in the save folder too |
| `_notes\`, `notes.csv` | notes, tags, pins, items and corrections to the text (in the save folder, not the piece's folder) |
| `_ocr\`, `ocr_pages.csv`, `matches.csv` | the text read from each page, and every word-list match (`_ocr\_matches.json` only makes starting faster and can be deleted) |
| `_deep\` | the deep read of each page's hard parts |
| `_names\` | the names found on each page, and your corrections to them (in the save folder) |
| `_translations\` | the translations you have made (in the save folder) |
| `capture_log.csv` | one line for every photo taken. While it is open in Excel, new lines wait in `capture_log_waiting.csv` |

With a backup folder set, the pages, photos, notes, corrections and translations are copied there too. Errors are written to
`%LOCALAPPDATA%\PageTurner\pageturner.log` (**Show the log of errors**, at the bottom of the help); it never holds the text of your pages.

## Running the tests

```bat
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q -n 3
```

`-n 3` runs three at a time. If pytest does not know `-n`, run the first line: it installs what the tests need. Some tests use the example photos in `.examples\` and are
skipped if that folder is missing. GitHub runs them for every push and pull request (`.github/workflows/tests.yml`).

## Project layout

| File | Purpose |
| --- | --- |
| `app.py` | entry point |
| `engine.py` | capture loop: watches the live view and takes and saves photos |
| `waiting.py` | photos taken but not saved yet, so that none is forgotten |
| `leftovers.py` | removes old copies of processed pages |
| `phone.py`, `phone_banner.py` | phone control over adb, and the optional status banner on the phone (Tasker) |
| `page_detect.py`, `adjust.py`, `image_checks.py` | finding page edges, flattening, and photo quality checks |
| `ocr.py`, `deep_read.py` | the fast reader and the background deep reader |
| `wordlist.py`, `search.py`, `results.py` | word-list matching, search, and stored results |
| `notes.py`, `geometry.py` | notes, tags, pins and items; mapping pins between the original photo and the page |
| `covers.py` | suggesting which pages start a new item |
| `textfix.py` | your corrections to the text: laid over what was read, and found again when a page is read again |
| `backup.py`, `leaving_check.py` | what belongs in the backup and copying it; the "before you leave" check |
| `applog.py` | the log of errors |
| `findings.py` | your findings on a person, place or period: write-ups, the table, their copies to read and for Excel |
| `mdtext.py` | which parts of what you type are Markdown, so that nothing else is changed or left out |
| `own_files.py` | keeping the files of your own work safe: held files, earlier copies, the backup |
| `dates.py` | finding dates on pages for the date index |
| `when.py`, `where.py` | the date and place of a finding, rough or exact, for the table, timeline and map |
| `ner.py`, `places.py`, `entities.py`, `name_index.py` | finding names, where places are, putting spellings together and the network, and doing it in the background |
| `translate.py`, `secret.py` | translation on this computer or by DeepL, and keeping the DeepL key encrypted |
| `sheets.py` | which one sheet of an open file is the page |
| `rename_page.py` | giving a page another number: 3 becomes 3_1 when its photo is split |
| `deep_install.py` | downloading the deep reader |
| `language_models.py` | what the name finder, translation and `sheets.py` need, and downloading it |
| `citation.py` | the reference copied for the pages you are looking at |
| `export_pdf.py` | PDF export |
| `settings.py` | default settings and the app version |
| `ui/` | the Qt (PySide6) interface |
| `ui/controller.py`, `ui/control/` | joins the engine and the window. The controller is one object in parts: pages, what is left to review in other pieces, reading, deep read, capturing, changing, notes, words, downloads |
| `ui/guide.py` | the two illustrated guides, also used for this page |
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
