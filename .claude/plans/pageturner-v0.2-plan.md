# PageTurner 0.2: options and plan

For Claude Code. Written against `main` at `112a592` (v0.1), from a code read and three screenshots of piece WO 170/7140. The app was not run, and the causes given for detection failures are hypotheses to test on real photos.

You can find a good set of test images here: C:\Users\willy\OneDrive\Desktop\national_archives\WO_170-692

## 0. Ground rules

- Everything stays local. No page images or text leave the machine.
- Never modify or delete original photos.
- Existing piece folders from 0.1 must open unchanged.
- User data (notes, tags, decisions) must survive retake, re-crop, rotate, re-read and re-detection.
- Plain-English UI wording, as now. Update `ui/help.py` and `README.md` with each feature.
- Add tests with each phase. Run `python -m pytest -q`.

## 1. What the screenshots and code show

| Observation | Where | Implication |
|---|---|---|
| 104 of 127 pages marked "to retake" | screenshot 1 | The warnings have stopped being useful. This is the top priority. |
| Page 127 says something is covering it, but no hand is visible | screenshots 1 and 2 | `covered = solidity < 0.94`. Irregular sheets, pages underneath, tags or slips may dent the outline. |
| Page is found from `V - 1.5*S` plus Otsu | `page_detect.paper_mask` | Coloured paper is penalised by design, so blue or brown covers on a brown table are likely to fail. |
| Crop and warp run whenever any outline is found | `engine.process` | `find.confident` is calculated but not used here. A bad outline gives a bad warp. |
| Cut-off means the outline touches the frame edge | `find_page` | Pages underneath that reach the edge can trigger it. |
| Mirrored text appears in the page text (`onibig.dooW`) | screenshot 2 | Show-through or a mirrored heading is being read as text. |
| Pop-up has no text-outline toggle | `PageDialog` | The toggle exists only on `PagePanel`. Matches are always drawn. |
| "Phone is not connected" banner fills Review and Analysis | screenshots 2 and 3 | Shrink it to the header chip outside Capture. |
| "Image", "Retake" and the status line are clipped | screenshots 1 and 2 | Fix the layout at this window size and scaling. |

## 2. Data model (do this first)

`engine.process` rebuilds the `_meta` sidecar on every retake or re-crop, keeping only a few named fields. Notes stored there would be lost. Page numbers can also be reused after a discard.

**Options**

- **A. Separate JSON per piece** (`_notes/<piece>.json`). Simple, readable, easy to back up. **Recommended.**
- B. Extra fields in `_meta`. Small change, but fragile for the reasons above.
- C. SQLite. Better for search across many pieces, but more migration work. Revisit later.

```json
{
  "version": 1,
  "pages": {
    "<page_uid>": {
      "n": 12,
      "note": "free text",
      "tags": ["war diary", "follow up"],
      "pins": [{"id": "p1", "x": 0.42, "y": 0.31, "note": "initials in margin"}],
      "needs_review": false
    }
  },
  "items": [{"id": "i1", "title": "War Diary, March 1945", "start_uid": "<page_uid>"}]
}
```

- Give each page a `page_uid` in `_meta`, carried over on retake and re-crop.
- **Pin positions:** store them in original-photo pixels and map them to the displayed page through the crop quad, split side and rotation. Positions stored on the cropped page would drift after a re-crop.
- After a retake, keep the pins and set `needs_review`, because the new photo may not line up.
- Discard and undo must take the page's notes with them. A new page reusing a number must not inherit them.
- Save atomically (as `save_meta` does) and copy to the backup folder.

## 3. Page notes, tags and pins

**Where notes go**

- **A. A "Notes" tab beside "Page text"**, in Review and the pop-up. **Recommended.**
- B. A panel always visible under the text. Quicker to see, but space is tight.

**Page notes:** a text box that saves automatically. A marker on the thumbnail shows that a page has notes.

**Tags**

- Free typing with autocomplete from tags already used. **Recommended**, plus a few starters (cover, war diary, nominal roll, follow up).
- A fixed list is tidier but slows you down in the reading room.
- Add a tag filter to the page list, and allow tagging several selected pages at once.

**Pins**

- "Add pin" mode, then click the photo. A numbered marker appears, with a matching numbered entry in Notes.
- Clicking either one highlights the other. Markers can be dragged or deleted, and numbers follow list order.
- Points only for now. Boxes and arrows can come later.
- `ImageView` already treats a click and a drag differently. Pin mode must not break zoom and pan.

**Output:** include notes and tags in search. Add `notes.csv`. In the PDF, offer numbered markers on the image with a notes page after it (optional, off by default). The originals are never drawn on.

## 4. Text highlighting and search

**Turning highlighting off** (pop-up, Review and Capture alike)

- One control with three states: **All** (read, unread, matches), **Matches only**, **None**. **Recommended.**
- Include a keyboard shortcut (`H`) and remember the choice.
- Should "None" also remove highlighting from the text panel? Suggested: no, photo only.

**Search box**

- A box in the pop-up and Review (`Ctrl+F`) that outlines hits on the photo and in the text.
- "3 of 7" with next and previous, moving across pages.
- A scope switch: this page or this piece.
- Reuse `search.search_pages`. Its boxes cover a whole line, so narrow them to the word as `match_page` does.
- Include deep-read text and notes. The current search covers only the fast reader's lines, so check this.

**Highlighting new words**

This assumes "new words" means adding terms while working.

- Select text in the panel, then "Highlight this word" or "Add to word list".
- Option A: a session or piece list stored by the app. Safe.
- Option B: append to your CSV. Permanent, but must preserve its encoding and layout and cope with Excel holding it open.
- **Recommended:** A, with an explicit "Save to word list" button. `Results.rematch` already updates matches without re-reading.

If you meant "show which matches are new since the word list changed", that is a separate, smaller feature.

## 5. Page detection

### 5.1 Build a test set first

Put example photos in `.examples/` (gitignored, so copy them onto the machine running Claude Code). Aim for 40 or more, including:

- thin or irregular paper with other pages showing
- pages that will not open flat
- blue, brown and buff covers on the brown table
- tags, string, slips and weights
- crops or deskews that made things worse
- good pages that were wrongly flagged, and real problems that should be flagged

For each, record the four correct corners, the warnings that should appear, and whether it is a cover. Build a small corner-marking tool and extend `tools/process_examples.py` to report a score (corner overlap, false warnings, missed warnings). Change no detection code without a before and after figure. The `_originals` folder from WO 170/7140 is a ready source.

### 5.2 Safe fallbacks (cheap, do regardless)

- Only warp when the outline is confident. Otherwise keep a loose rectangular crop or the whole photo.
- Reject implausible corrections: large corner-angle deviation, strong keystone, or a big jump from the piece's usual outline.
- Treat the camera-to-table geometry as roughly fixed within a piece, but do not assume page dimensions are.
- Downgrade "covered" and "cut off" to amber unless there is strong evidence, such as skin colour over the page or text touching the edge.
- Add per-piece settings for "loose sheets" mode (relaxed outline checks, no auto-pause) and crop off or rotate only.
- Add "Keep all" for a selection, and "these warnings are fine" for the whole piece.

### 5.3 Better detection

| Option | What it is | For | Against |
|---|---|---|---|
| A. Tune the current method | Thresholds, edges as a second signal | Small change | Likely to stay brittle |
| B. Table reference | Photograph the empty table once, find what differs from it | Should handle coloured covers, little compute | Needs a fixed camera and stable light; brown on brown may still be weak |
| C. Colour model of the table | Sample the frame border on each shot | No setup step | Fails when pages fill the frame |
| D. Small segmentation model (ONNX) | Trained or fine-tuned document outline finder | Most promising for irregular and stacked paper | Needs labelled examples and a licence check; speed to be measured |

**Recommendation:** 5.2 first, then try B with A as a baseline on the test set. Move to D if they fall short. `onnxruntime` is already a dependency. The live view must stay responsive.

### 5.4 Reprocess without re-photographing

Originals are kept, so add "Re-detect all pages" for a piece, with a before and after preview and undo. It must keep notes, tags, pins, rotation, adjustments, verdicts and manual crops.

## 6. Covers and items within a piece

A piece can hold several items, such as monthly war diaries.

**Detection options**

- **A. Signals combined into a score:** little text, different paper colour from neighbouring pages, large lettering, words such as "War Diary", "Intelligence Summary", a month and year, or C.2118. **Recommended first.**
- B. A small image classifier trained on your examples. Better for plain covers, needs labelled data.
- C. Ask the local Qwen3-VL model about likely candidates only. Handles handwriting, but is slow on CPU and must be checked for reliability.

The page outline has to work on covers first (section 5), or none of these will.

**Behaviour**

- Suggest, never decide: "Looks like a cover. Start a new item?" with accept or reject.
- A manual "Start item here" button and shortcut must work without any detection.
- Suggest a title from the text, editable.
- A cover with no readable text should not be flagged as a bad page.
- Show item groups in the page list, filter by item, and add PDF bookmarks. `img2pdf` does not add these as used here, so consider a `pypdf` post-processing step.

## 7. Phases

| Phase | Contents | Done when |
|---|---|---|
| 1. Quick wins | Highlight states in pop-up, banner and clipping fixes, warp only when confident, loose sheets mode, bulk keep | False warnings no longer pause capture in loose sheets mode |
| 2. Annotations | Data model, notes, tags, pins, export | They survive retake, re-crop, discard, undo and restart |
| 3. Search and words | Search box, add-word action | Hits are outlined and navigable across a piece |
| 4. Detection | Test set, scoring, improved method, batch re-detect | Agreed score beaten with no real problems newly missed |
| 5. Items and covers | Manual items, then suggestions, bookmarks | Covers on the test set are found or easily marked by hand |

Phase 4's example collection can start straight away. If you are going back to the archive soon, do the phase 1 and 4 work before annotations.

## 8. Questions for Will

Claude Code should ask these before the relevant phase. The defaults apply otherwise.

1. Does "highlight new words" mean adding terms as you go? (Default: yes.)
2. Should notes and pins appear in the exported PDF? (Default: optional, off.)
3. Are tags shared across all pieces? (Default: yes.)
4. Is the camera position fixed during a session? This decides whether option 5.3 B is viable.
5. Is the next archive visit before or after this version is built?

## 9. Suggested first prompt for Claude Code

> Read this plan and the repo. Confirm or correct the findings in section 1, using the photos in `.examples/`. Then implement phase 1 only, with tests, on a new branch. Stop and show me the results before phase 2.
