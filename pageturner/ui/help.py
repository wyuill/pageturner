"""What the help says (F1 or the ? button; help_dialog.py shows it). One short page for each thing you may want to do, then pages with more detail,
which the short ones link to with <a href='#key'>. Keep the short ones short: what to press, in order, and one link for the rest."""
from pageturner.ui import theme
from pageturner.ui.widgets.phone_steps import ONCE

DO, MORE = "How do I\u2026", "In more detail"
DOTS = "<b>&middot;&middot;&middot;</b>"

STYLE = """<style>
h1 { font-size: 21pt; margin-bottom: 4px; } h2 { font-size: 15pt; margin-top: 16px; margin-bottom: 2px; }
p, li, td { font-size: 12.5pt; line-height: 140%; } li { margin-bottom: 5px; } td { padding: 4px 8px 4px 0; vertical-align: top; }
</style>"""


def _tag(level, text):
    col, tint = theme.level_color(level), theme.level_tint(level)
    fg = "#005a30" if level in ("ok", "hit") else theme.TEXT
    if level == "maybe":
        tint, fg = col, theme.on(level)
    return f"<span style='background:{tint}; color:{fg}; font-weight:700'>&nbsp;{text}&nbsp;</span>"


def _table(*rows):
    return "<table>" + "".join(f"<tr><td width='32%'>{a if a.startswith('<') else f'<b>{a}</b>'}</td><td>{b}</td></tr>" for a, b in rows) + "</table>"


def pages():
    """[(group, key, title, html)], in the order of the list."""
    L = theme.LEVELS
    red, amber, green = (f"<b style='color:{L[k][0]}'>{w}</b>" for k, w in (("problem", "red"), ("check", "amber"), ("ok", "green")))
    blue, unread = f"<b style='color:{theme.READ_C}'>blue</b>", f"<b style='color:{theme.UNREAD_C}'>red</b>"
    out = []

    def page(group, key, title, body, guide=""):
        """guide: which of the two guides (guide.py), and the picture to begin with."""
        shown = f"<p><a href='guide:{guide}'><b>Show me with pictures</b></a></p>" if guide else ""
        out.append((group, key, title, f"{STYLE}<h1>{title}</h1>{shown}{body}"))

    # ================================================================ how do I...
    page(DO, "start", "Take photos of a piece", f"""
<p>A <i>piece</i> is what you order from the archive, such as <b>ABC 12/345</b>.</p>
<ol>
<li>On <b>Home</b>, press <b>Take photos</b>. Type the reference of the piece and press <b>Next</b>.</li>
<li><a href='#phone'>Connect the phone</a>. The screen shows the steps, and the yellow bar goes away when it is ready.</li>
<li>Press the green button, <b>Start capturing</b>.</li>
<li>Put a page under the phone and hold still. The photo is taken by itself.</li>
<li>When the bar at the top turns {green}, turn the page.</li>
<li>If the bar turns {red}, do what it says and press <b>Retake</b>. If the page is fine, press <b>Keep anyway</b>.</li>
<li>Press <b>I've finished</b> before you leave: see <a href='#finish'>Finish and leave</a>.</li>
</ol>
<p>The green button always shows what to do next. To rest, press <b>Pause</b>.</p>
<h2>To take each photo yourself</h2>
<p>Turn <b>Auto</b> off, beside the green button. A photo is then only taken when you press that button or the space bar.</p>
<h2>To go on another day</h2>
<p>Press <b>Carry on</b> on Home, or choose the piece in the <b>Piece</b> box at the top.</p>
<p>More: <a href='#photos'>Take better photos</a> &middot; <a href='#capture'>The Take photos screen</a> &middot; <a href='#two'>Two pages in one photo</a></p>""", guide="app/app-1-start.png")

    page(DO, "phone", "Connect the phone", f"""
<ol>
<li>Plug the phone into the computer with its USB cable, and unlock it.</li>
<li>If the phone asks about USB debugging, tick <b>Always allow from this computer</b> and tap <b>Allow</b>.</li>
<li>Open the camera app on the phone.</li>
</ol>
<p>The Take photos screen shows which step you are at, and goes on by itself.</p>
<p><b>Nothing happening?</b> Try another cable, as some only charge. Then unplug the phone and plug it in again.</p>
{ONCE}
<p>You can also show the coloured bar on the phone: see <a href='#phonebanner'>Phone banner</a>.</p>""")

    page(DO, "photos", "Take better photos", """
<ul>
<li><b>Slide a plain sheet of paper under the page</b>, on top of the ones below, and move it on with each page. This helps most. Use one that is bigger than the page and
another colour: dark under white paper, light under brown or blue.</li>
<li><b>Put the phone on a stand</b>, level, straight above the table.</li>
<li><b>Use even light</b>: no shadow of the phone or your hands, and no lamp shining in the page.</li>
<li><b>Cover the page beside it</b> with another plain sheet, unless you want both.</li>
<li><b>Lay pages the right way up.</b></li>
</ul>
<p>Ask the reading room staff first what is allowed. Never force a page that is bound or fastened.</p>""", guide="photos/1-table.svg")

    page(DO, "colours", "See why a page is red or amber", f"""
<p>A {green} page is fine. An {amber} one is worth a look. A {red} one has to be taken again. The words are under the photo; hover over them for more.</p>
{_table(
    (_tag('problem', 'Cut off'), "Part of the page is outside the photo. Move the page the way the arrow shows, and retake it."),
    (_tag('problem', 'Something on the page'), "Probably your hand. Move it away and retake."),
    (_tag('problem', 'Only on the phone'), "The photo was not copied. Check the cable, then press <b>Copy it again</b>."),
    (_tag('check', 'Blurry'), "Hold still and retake, or keep it if you can read it."),
    (_tag('check', 'Same as the page before?'), "Did the page turn? If it did, keep it."),
    (_tag('check', 'Reaches the edge'), "Often fine. Check that nothing is missing."),
    (_tag('check', 'Ragged outline'), "Check that nothing is lying over the page."),
    (_tag('check', 'Edges not found'), "The whole photo was kept. You can <a href='#crop'>set the corners</a> yourself."),
    (_tag('check', 'Two pages?'), "<a href='#two'>Split it</a>, or say that it is one page."),
    (_tag('check', '30% text read'), "Most of the writing could not be read. Retake it if it is blurry or dark. Old handwriting often reads badly from any photo."),
    (_tag('maybe', '? Maybe match'), "A word that looks like one you are <a href='#lists'>looking for</a>. Nothing is wrong with the page."),
    (_tag('hit', '★ Match'), "The page has a word you are looking for."))}
<p><b>Is the page fine as it is?</b> Select it and press <b>Keep</b> (or K). The warning goes.</p>
<p><b>To go from one to the next</b>, press <b>to retake</b> or <b>to check</b> above the pages on Take photos, or N.</p>""")

    page(DO, "finish", "Finish and leave", """
<ol>
<li>On Take photos, press <b>I've finished</b>. PageTurner checks every photo of every piece.</li>
<li>If pages have to be taken again, it lists them. Press one to go to it. Do this while you still have the documents.</li>
<li>Press <b>Copy to the backup</b> if it is offered. If you have no backup folder yet, you can choose one there, for example on a USB stick.</li>
<li>If you want a PDF, press <b>Export PDF</b>.</li>
</ol>
<p><b>Don't delete photos from the phone until it says that your photos are saved.</b></p>
<h2>Photos still on the phone</h2>
<p>If the cable came loose, a photo may not have been copied. Its page is red and keeps its number. Plug the phone in and unlock it, and it is copied by itself, also after a restart.
For all of them at once, press <b>I've finished</b>, then <b>Copy from the phone</b>.</p>
<h2>What the backup holds</h2>
<p>Every page, the photos as taken, and your notes, corrections and findings. Each file is compared with its copy. A copy that differs is renamed and kept, never overwritten. A page you discard is moved to <i>_discarded</i> there too.</p>
<p>If you ever need it: <a href='#restore'>Get my work back from the backup</a>.</p>""")

    page(DO, "review", "Check my photos", """
<p>Open <b>Check photos</b>.</p>
<ol>
<li>Press the green button above the pages, such as <b>3 to review &rarr;</b>. It goes to the next page that needs a look.</li>
<li>Decide: <b>Retake</b> takes it again, <b>Keep</b> says that it is fine.</li>
<li>Go on until the green button is gone.</li>
</ol>
<p>To look closely, scroll to zoom in, and drag to move. To see only some of the pages, open the list beside <b>Pages</b>.</p>
<h2>Under the photo</h2>
""" + _table(
        ("Original", "The photo as it was taken."),
        ("Turn", "A quarter turn. The text is read again the right way up."),
        ("Image", "Makes faint or stained pages easier to read. The photo itself is not changed."),
        ("Crop", "<a href='#crop'>Set the corners</a> of the page yourself."),
        ("Read area", "Drag a box round writing that was missed, to have it <a href='#text'>read</a>."),
        (DOTS, "Split the page, read its text again, or discard it.")) + """
<p>If you discard a page, or press Delete, you can undo it. Later, it is still in the piece's <i>_discarded</i> folder.</p>
<p><b>Summary of all pieces</b>, at the bottom, opens a table of every piece. Press a number in it to go to such a page.</p>
<p>More: <a href='#colours'>See why a page is red or amber</a> &middot; <a href='#correct'>Correct the text</a> &middot; <a href='#notes'>Add notes and tags</a></p>""", guide="app/app-3-review.png")

    page(DO, "two", "Two pages in one photo", f"""
<p><b>Every photo shows two pages?</b> On Take photos, press <b>2 pages</b>, then <b>Side by side</b> (like an open book) or <b>Top and bottom</b>. Each photo is then split in two.
<b>% overlap</b> is how much of the middle goes on both pages.</p>
<p><b>Only one photo does?</b> In Check photos, answer <b>Split it</b> when you are asked, or press {DOTS} under the photo, then <b>Split into two pages&hellip;</b></p>
<p><b>Split by mistake?</b> Press {DOTS}, then <b>Make it one page again</b>. Its notes and tags are kept.</p>
<h2>Page numbers</h2>
<p>If you split page 3 later, it becomes <b>3_1</b> and <b>3_2</b>. No other page changes its number, so what you wrote down stays right.</p>
<h2>Doing it for many pages</h2>
<ul>
<li>In Check photos, <b>&middot;&middot;&middot;</b> above the pages, <b>Split pages that look like two&hellip;</b></li>
<li>To have it done for you, choose <b>Split them for me</b> in Settings, Saving. A <b>1 or 2</b> button then joins the page buttons; pressing another one says it yourself.</li>
</ul>
<p>PageTurner only sees that there are two once the page has been read, and if there is print on both. So it misses some, above all handwriting.</p>""")

    page(DO, "lists", "Look for names and words", f"""
<p>PageTurner can look for the names and words that matter to you on every page, and tell you as soon as one turns up.</p>
<ol>
<li>Open the settings menu at the top right (the cog) and choose <b>Word list and file list</b>.</li>
<li>Type the words, one on each line, and press <b>Save</b>.</li>
</ol>
<p>Pages you already have are looked through too. A page with one of them is marked {_tag('hit', '★ Match')}. In Explore the text, <b>Matches</b> lists them all.</p>
<p>From the text of a page: select a word, right-click it, and choose <i>Add to the word list</i>, or <i>Highlight on this piece</i> for this piece only.</p>
<h2>Maybe matches</h2>
<p>{_tag('maybe', '? Maybe')} is a word that is nearly the same, perhaps because a letter was read wrongly. In Check photos you are asked about each one, above the page text: press
<b>Match</b> or <b>Not a match</b>. You can undo it.</p>
<h2>A long list of your own</h2>
<p>In the same place, press <b>Save blank lists to fill in</b>, fill in the word list with Excel, and choose it with <b>Browse</b>. There you can also give other spellings, and words
that should count for less. It is used instead of the words you typed.</p>
<h2>A list of the pieces</h2>
<p>The <b>file list</b> is a spreadsheet with the pieces you plan to photograph. They then appear in the <b>Piece</b> box, with a tick once you have started.</p>""")

    page(DO, "search", "Search the text", """
<p>Open <b>Explore the text</b>, type a name, number or word, and click a result to see its page. Your notes, tags and titles are searched too.</p>
""" + _table(
        ("Similar spellings", "Also finds words that were read a little wrongly or sound alike, such as Smith and Smyth."),
        ("All pieces", "Looks in everything you have photographed, not just the open piece."),
        ("Any date", "Choose a year, or before, after, on or between dates."),
        ("More", "<b>Search by meaning</b>: <i>Apulia</i> also finds Bari, and <i>March 1945</i> also finds 12.3.45. The sliders make it wider.")) + """
<p><b>Nothing found?</b> The word may have been read wrongly, or not at all. Try part of it, or another spelling. Finding nothing does not mean that nothing is there.</p>
<h2>Dates</h2>
<p>Leave the box empty to see every date on the pages, in order. You can type a day, a month or a year: 6 June 1944, 6/6/44, June 1944 or 1944. The day comes before the month.
<b>Include uncertain</b> also counts dates that give only a month.</p>
<h2>In one piece</h2>
<p>In Check photos, press Ctrl+F or the magnifying glass above the text. It goes from one place to the next.</p>
<p>More: <a href='#explore'>The other tabs of Explore the text</a></p>""", guide="app/app-5-search.png")

    page(DO, "correct", "Correct the text", """
<ol>
<li>In Check photos, press the pencil above the page text.</li>
<li>Type over a mistake, delete a line, or press Enter to add one. The line you are on is outlined on the photo.</li>
<li>Press <b>Save</b>. Esc leaves it as it was.</li>
</ol>
<p>For just one line, right-click it: <i>Correct this line</i> or <i>Remove this line</i>.</p>
<p>Search, lists, translation and the PDF then use your version. What was read is kept: <b>Put back what was read</b> brings it back.</p>
<p>If a page is read again, your corrections go back on the same lines. Any that no longer fit are listed under the text.</p>
<h2>Pages that cannot be read</h2>
<p>Choose <b>Hard to read</b> in the list beside <b>Pages</b>. When you have done what you can with a page, press <b>Save as final</b> below its text, and it leaves that list.</p>""", guide="app/app-4-text.png")

    page(DO, "notes", "Add notes and tags", """
<ol>
<li>In Check photos, press the <b>Notes</b> tab beside <b>Page text</b>.</li>
<li>Type a note, and tags with commas between them. They save by themselves.</li>
</ol>
<p>You can find a page by its notes and tags in Explore the text.</p>
<p><b>Pins</b> mark a place on the photo. Press <b>Add pin</b>, click the photo, and write what it is.</p>
<p><b>To tag several pages</b>, hold Ctrl and click them, then press <b>Tag</b>.</p>
<p>Notes stay with the page when it is retaken, turned or cropped again. To have them in the PDF, turn that on in Settings, Notes, citations and PDF.</p>
<h2>Bold, headings and lists</h2>
<p>The button in the corner of the box has bold, headings, lists and links. You can also type them as Markdown: <b># </b>heading, <b>**bold**</b>, <i>*italic*</i>, <b>- </b>list,
<b>[words](https://&hellip;)</b>.</p>
<p>More: <a href='#items'>Items and covers</a></p>""", guide="app/app-4-text.png")

    page(DO, "findings", "Write up what I find", """
<ol>
<li>Beside the text of a page, press <b>Add to findings</b> (select words first to quote them).</li>
<li>Choose who or what it is about, or make a new subject.</li>
<li>Check the date and the reference that are filled in, and save.</li>
</ol>
<p>The <b>Findings</b> tab of Explore the text has a page for each subject: a person, a place, a period or anything else. It has two parts:</p>
<ul>
<li><b>Write-up</b>: what you know, in your own words.</li>
<li><b>Findings</b>: a table with the date, place and source of each. Click a source to see its page. Double-click a finding to change it.</li>
</ul>
<p>Rough dates are fine: <i>c. 1944</i>, <i>early 1944</i>, <i>before June 1944</i>, <i>between 6 and 8 June 1944</i>.</p>
<p><b>From a book or website:</b> press <b>Add finding</b> in the tab, and type the source.</p>
<p><b>Not used yet</b> lists pages that mention the subject and are not in your findings, once you have linked it to a name or tag. Names are sometimes missed, so there may be more.</p>
<p>The <b>&middot;&middot;&middot;</b> button saves the table for Excel, opens a copy you can read in Word, or deletes the subject. Make changes in PageTurner, as the copy is replaced.</p>
<p>More: <a href='#timeline'>Timeline and map</a></p>""", guide="app/app-7-findings.png")

    page(DO, "pdf", "Make a PDF, or cite a page", """
<p><b>A PDF of the piece:</b> in Check photos, press <b>&middot;&middot;&middot;</b> above the pages, then <b>Export PDF</b>. <b>I've finished</b> has it too, or press Ctrl+E.
Its text can be searched. It is saved in the piece's folder, in <b>_export</b>.</p>
<p><b>To cite a page</b>, press the quotation mark above its text, then paste. It gives, for example, <i>TNA, ABC 12/345, War Diary, images 4&ndash;6</i>. Select several pages first to cite them together.</p>
<p>Set the name of the archive and the layout in Settings, Notes, citations and PDF. The numbers are PageTurner's image numbers, not the folio numbers on the documents.</p>""")

    page(DO, "add", "Add photos I already have", """
<p>On <b>Home</b>, press <b>Add photos that are already on this computer</b>, and choose them. On Take photos, <b>Add photos</b> is at the bottom. They become new pages of the piece you choose, and are cropped and read like the others.</p>
<p>The photos are copied. The files themselves are not touched.</p>""")

    page(DO, "restore", "Get my work back from the backup", """
<p>For when a computer is lost or broken, or you move to a new one.</p>
<ol>
<li>Start PageTurner on the computer you want to use.</li>
<li>In Windows, make a new folder, and <b>copy everything</b> in your backup folder into it. Leave the backup itself as it is.</li>
<li>In Settings, Saving, choose the new folder at <b>Save pages in</b>, and press Save.</li>
<li>Choose your backup folder again at <b>Backup copy in</b>.</li>
</ol>
<p><b>What comes back:</b> your pages, the photos as taken, notes, tags, corrections, translations and findings.</p>
<p><b>What does not:</b></p>
<ul>
<li>The text that was read. To have it read again, open a piece in Check photos, press """ + DOTS + """ above the pages, then <b>Read text on unread pages</b>. It does every piece, which can take a while.</li>
<li>Your settings, and a word list or file list of your own. Keep a copy of those files too.</li>
<li>Pages you turned or kept since the backup was last brought up to date. <b>I've finished</b> and <b>Back up now</b>, in Settings, do that.</li>
</ul>
<p>Pages you discarded with version 0.3.2 or earlier can come back too. Discard them again.</p>""")

    page(DO, "update_app", "Get a new version", """
<p>When there is a newer PageTurner, <b>Home</b> says so. Press <b>See what's new</b>.</p>
<ol>
<li>On the page that opens, download the file ending in <b>-windows.zip</b>.</li>
<li>Right-click it, choose <b>Extract All</b>, and put the folder somewhere you will keep it.</li>
<li>Close PageTurner, then start the new one from that folder.</li>
</ol>
<p>Your photos and settings are kept.</p>
<p>Press <b>Not now</b> to hear nothing more about this version. PageTurner asks GitHub once a day, and sends nothing about you or your pages. You can switch it off in Settings, Saving,
More options.</p>""")

    page(DO, "trouble", "Put right something that goes wrong", _table(
        ("The phone is not connected", "Check the cable, unlock the phone, and tap <b>Allow</b> if it asks. See <a href='#phone'>Connect the phone</a>."),
        ("No photos are taken in Auto", "Hold the page still until the outline is green, with the whole page in view. Or press the space bar to take one anyway."),
        ("It paused by itself", "A page needs you, and the bar says which. If it says no photo came three times in a row, check that the camera app is open and in front, then press <b>Resume</b>."),
        ("Good pages are called cut off", "Press <b>Keep</b>. If it happens often, leave more space round the page."),
        ("The computer is slow", "On Take photos, press <b>Quick read</b> instead of <b>Deep read</b>. See <a href='#text'>How pages are read</a>."),
        ("Little of the text is read", "Use more even light and hold still. For faint pages, try <b>Image</b> in Check photos. Handwriting is often hard to read whatever you do."),
        ("A page is read sideways", "Press the turn button until it is the right way up. It is then read again."),
        ("Reading the text stopped", "It starts again by itself. If it keeps stopping, restart PageTurner. Pages not read yet are read then."),
        ("I discarded a page by mistake", "Press <b>Undo</b>. Later, <a href='#add'>add it again</a> from the piece's <i>_discarded</i> folder."),
        ("The computer is lost", "<a href='#restore'>Use the backup</a>."),
        ("&ldquo;capture_log.csv cannot be written to&rdquo;", "It is open in Excel. Close it. Your pages are saved as usual."),
        ("&ldquo;Something went wrong&rdquo;", "PageTurner carries on where it can. If you report it, press <b>Show the log of errors</b> below and send its last lines. It has error messages "
         "and file names, not the text of your pages, and is not sent anywhere by itself.")))

    # ================================================================ in more detail
    page(MORE, "capture", "The Take photos screen", f"""
<h2>The camera</h2>
<p>The outline is green when the whole page is in view, red when part is cut off, and amber when the page has not been turned. The words under it are about this picture only: whether it is
still, whether the light is good, and a quick test of whether the text can be read.</p>
<p>&ldquo;42% like page 12&rdquo; says how alike this page is to the last one. If it is the same page, Auto waits up to 8 seconds before it takes it again.</p>
<h2>The page just taken</h2>
<p>Click it to see it big, beside its text and your notes. The pen (H) chooses what is outlined on it. The buttons under it are for this page only:</p>
{_table(
    ("Retake", "Takes it again. The old photo is kept in the <i>_replaced</i> folder."),
    ("Keep", "Clears its warning."),
    ("Crop", "<a href='#crop'>Set the corners</a> yourself, or use the whole photo."),
    ("Split", "Makes two pages of it. On a page that was split it says <b>Join</b>."))}
<h2>This piece so far</h2>
<p>Every page. Click one to show it, or right-click it for everything you can do with it. The counts above go to the next page to retake, to check, or with a match or a maybe match.</p>
<h2>The buttons at the bottom</h2>
{_table(
    ("Auto, Space", "Photos by themselves, or only when you press the space bar."),
    ("1 page, 2 pages", "How many pages are in each photo: see <a href='#two'>Two pages in one photo</a>."),
    ("Don't read, Quick read, Deep read", "How pages are read: see <a href='#text'>How pages are read</a>."),
    ("Add photos", "Puts photos that are already on this computer in this piece."),
    ("I've finished", "Checks that everything is saved: see <a href='#finish'>Finish and leave</a>."))}
<h2>Activity</h2>
<p>At the bottom right is what has happened, newest last. Scroll it to look back, or click a message to read all of it. A warning that is about no page, such as a backup that failed,
stays at the top until you press <b>OK</b>.</p>
<h2>The five signs at the top right</h2>
<p>Cropping, reading, deep read, finding names and translating. One with a dot is busy. Hover over them, or click one, to see how much is left. There is a switch there to pause the deep read from any screen.</p>""")

    page(MORE, "text", "How pages are read", f"""
<p>At the bottom of Take photos you choose how:</p>
{_table(
    ("Don't read", "Pages are not read. You cannot search them, and PageTurner cannot tell you that writing is hard to read."),
    ("Quick read", "Each page is read within seconds. Good with print and typing."),
    ("Deep read", "The hard parts, mostly handwriting, are then read again by a slower reader. It works in the background and keeps the computer busy, so choose Quick read if that is a nuisance."))}
<p>It all happens on this computer. Nothing is sent anywhere.</p>
<h2>What you see</h2>
<p><b>% text read</b> is how much of what looks like writing was read with confidence, not how much is right. Below 50% the page is marked to check.</p>
<p>On the photo, {blue} outlines were read and {unread} ones were not. {green} boxes are words you are looking for. Click a line on the photo to find it in the text, or select words in the
text to see where they are. The place can be a little off.</p>
<h2>Was something missed?</h2>
<p>In Check photos, press <b>Read area</b> and drag a box round the writing. It is read next, even with the deep read off.</p>
<p>Writing that shows through from the back of thin paper is left out. Now and then real writing is left out with it: use <b>Read area</b> then.</p>
<h2>When a page is read again</h2>
<p>By itself, when you crop it, turn it or change its image. Otherwise: in Check photos, press {DOTS} under the photo, then <b>Read the text again</b>.</p>
<p>More: <a href='#deep'>The deep read</a> &middot; <a href='#limits'>What to be careful about</a></p>""")

    page(MORE, "deep", "The deep read", """
<p>Its text has a grey background and begins with &#9670;. Hover over it to see what the quick reader made of the same words.</p>
<p><b>Always check it against the photo.</b> This kind of reader works out which words are likely to come next. Where the writing is hard to see it can write a name or a date that looks right
and is not there.</p>
<h2>Text that was left out</h2>
<p>PageTurner leaves out what the reader was only guessing at, and what cannot be of the time, such as websites. It catches most of it, not all. Under the page text, <b>Left out</b> can show
these lines and put back any that are right. You can turn this off in Settings, Reading the text, More options.</p>
<h2>How long it takes</h2>
<p>Hover over the &#9670; at the top right to see how far it is. It falls behind while you take photos, and catches up when you stop. The open piece goes first, then the others. <b>Deep read now</b>, under a
photo that is waiting, puts that page first. A small window tells you when it finds a word you are looking for.</p>
<p>In Settings, Reading the text, More options, you can:</p>
<ul>
<li>let it use the graphics chip, which is often about twice as fast</li>
<li>choose how much of the computer it uses, if the computer stutters</li>
<li>have it leave other pieces alone.</li>
</ul>
<h2>Which reader?</h2>
<p>There are two, in Settings, Reading the text. In a small test on 35 hard parts of pages, <b>GLM-OCR</b> was about twice as fast as <b>Qwen3-VL 2B</b> and made up about a third less, but
sometimes left out handwriting beside print. Your pages may differ, so try both on a few you know.</p>
<h2>Better readers</h2>
<p>These are light ones, made to run on an ordinary laptop. Larger ones and online services read handwriting much better. Connecting one takes some programming: see TECHNICAL.md, which comes
with PageTurner. An online service gets a copy of your pages, so check that the archive's rules allow it.</p>""")

    page(MORE, "crop", "Cropping", """
<h2>To set the corners yourself</h2>
<p>In Check photos, press <b>Crop</b>, drag the four round handles onto the corners of the page, and press <b>Apply</b>. The photo as taken is always kept, so you can do it again.</p>
<h2>How it is done by itself</h2>
<p>A page is only straightened when its edges are clear. Otherwise more of the photo is kept. Once a page has been read, it is turned so that the lines are level; you can switch that off in
Settings, Saving, More options.</p>
<h2>For one piece only</h2>
<p>Choose <b>This piece&hellip;</b> in the settings menu. <b>Loose sheets</b> turns off warnings about edges, and you can choose how to crop and which warnings are fine.</p>
<h2>One sheet of an open file</h2>
<p>Settings, Saving, More options, <b>In an open file, crop to the one sheet with the writing on it</b> leaves out the papers turned over above the page and the bigger sheet under it. It needs one
download (40 MB). If another sheet may matter too, the whole file is kept, which is quite often. If it leaves out too much, press <b>&middot;&middot;&middot;</b> under the photo
in Check photos, then <b>Crop to the whole open file</b>.</p>
<p>More: <a href='#update'>Crop and read many pages again</a></p>""")

    page(MORE, "update", "Crop and read many pages again", """
<p>PageTurner gets better at cropping and reading, but pages you already have stay as they were. To do them again:</p>
<ol>
<li>In the settings menu, choose <b>Crop and read again&hellip;</b></li>
<li>Choose this piece or all pieces, and all pages or only those done by an older version.</li>
<li>Tick what to do, and press <b>Start</b>. <b>See before and after</b> shows the new crops first.</li>
</ol>
<p><b>It can take hours</b> if you have many pages. You cannot take photos or change piece while pages are cropped. While they are read, you can work on. <b>Stop</b> ends it after the page it is on;
<b>Hide</b> puts the window away.</p>
<p><b>What is kept:</b> notes, tags, pins, corrections, match decisions and crops you made by hand, unless you tick that those are to be replaced.</p>
<p><b>Undo the last cropping</b>, in the same window, works until you close PageTurner. Reading again cannot be undone.</p>
<p>If the computer runs out of memory, it waits and tries again. Pages it could not do are named in the activity list, and offered here the next time.</p>""")

    page(MORE, "items", "Items and covers", """
<p>A piece often holds several items, such as a diary for each month. On the first page of an item, press <b>Start item here</b> in the <b>Notes</b> tab (or I).</p>
<p>Its title then shows on the page, you can show the pages of that item only, and the PDF has a bookmark for it.</p>
<p>When a page looks like a cover, Check photos asks whether a new item starts there. It is only a guess: answer <b>Yes</b> or <b>Not a cover</b>.</p>""")

    page(MORE, "explore", "The tabs of Explore the text", _table(
        ("Search", "<a href='#search'>Find a word or a date</a>."),
        ("Matches", "Every word you are <a href='#lists'>looking for</a>, in its sentence."),
        ("Full text", "All the text of the piece. You can save it as a text file."),
        ("Entities", "The people, places, organisations and dates named: see <a href='#entities'>Entities</a>."),
        ("Network", "A picture of which documents those names join: see <a href='#network'>Network</a>."),
        ("Translation", "A page beside its English: see <a href='#translation'>Translation</a>."),
        ("Findings", "<a href='#findings'>What you found out</a>, by subject."),
        ("Timeline and map", "Your findings, <a href='#timeline'>by date and place</a>.")) + """
<p>Under each page in these lists you can copy its text, tag it, cite it or add it to your findings. Click the page to see it big.</p>""", guide="app/app-6-lists.png")

    page(MORE, "entities", "Entities: the names on the pages", """
<p>Names are looked for in the background, about a second a page. Press <b>Download</b> at the top of the tab once (about 130 MB). Without it, only ranks, unit numbers and the words you are looking for
are used. It all runs on this computer.</p>
<p><b>Some names are missed, and some are wrong.</b> Use the list to find pages, then check the photo.</p>
<ul>
<li><b>Click a name</b> to see where it is.</li>
<li><b>Right-click it</b> to say that it is a place, a person or an organisation, or not a name at all.</li>
<li><b>The same thing under two names?</b> Hold Ctrl, click both, and press <b>Combine&hellip;</b> They then count as one everywhere.</li>
<li><b>Corrections&hellip;</b> lists what you changed, so that you can take it back.</li>
</ul>
<p>Your tags are listed too. A tag stays apart from a name with the same spelling until you combine them.</p>
<p>Names that only the deep read saw are left out, as it can make them up. Tick <b>Include deep-read only</b> to see them.</p>""")

    page(MORE, "network", "Network: how documents are joined", """
<p>White pages are documents. The other shapes are names: circles are people, diamonds places, squares organisations, triangles dates, and labels your tags. A bigger shape is mentioned more often,
and a thicker line means more often in that document.</p>
<p>Click a shape to see what it joins. Scroll to zoom, and drag to move.</p>
""" + _table(
        ("Places, Dates", "How near two must be to count as the same. At <i>Region</i>, Bari and Brindisi are both Apulia. Today's borders are used."),
        ("By", "What counts as one document: a piece, an item, or a page."),
        ("Joined to each other", "Lines go from name to name. A thicker one means more pages with both."),
        ("Only names in 2 or more documents", "Untick it to see names that join nothing.")))

    page(MORE, "translation", "Translation", """
<p>In Check photos, press the <b>Translation</b> tab beside the page text, or use the one in Explore the text.</p>
<p><b>French and German</b> are translated on this computer, after one download (about 225 MB). In Settings, Entities and translation, you can have it done by itself.</p>
<p><b>Other languages</b> need a key for DeepL, a website with a free allowance: Settings, Entities and translation, More options. When you press <b>Send to DeepL</b>, <b>the text of that page is
sent to them</b>, and with a free key they may keep it. Nothing is sent unless you press that button, and photos never are.</p>
<p>It gives you the gist. Don't quote it: words that were read wrongly are translated wrongly. If you correct the text, translate it again to do only the sentences that changed.</p>""")

    page(MORE, "timeline", "Timeline and map", """
<p>This tab shows your <a href='#findings'>findings</a> by date and place. Give a finding a place such as <i>Bari</i>, <i>near Foggia</i>, <i>Apulia</i> or <i>between Bari and Foggia</i>. The map needs one
download (17 MB), offered in the tab, and uses today's borders.</p>
<ul>
<li><b>Map:</b> a dot is a town and a dashed circle a region. A hollow dot is not certain.</li>
<li><b>Timeline:</b> a bar covers all the days a date can mean. A rough one is paler, with a dashed edge.</li>
<li><b>Play</b> shows the findings in order of date. Drag the ends of the slider to look at one stretch of time. <b>One date at a time</b> shows only what was so on that date.</li>
<li>Click a mark to read the finding, change it or open its page. Drag to move, zoom with <b>+</b> and <b>&minus;</b>, and press <b>Show all</b> to fit it all in again.</li>
</ul>""", guide="app/app-9-timeline.png")

    page(MORE, "phonebanner", "Phone banner", """
<p>The coloured bar can also show on the phone, just under the camera picture. It needs the app <b>Tasker</b> (6.7 or later), set up once.</p>
<ol>
<li><b>Scene:</b> in the SCENES tab press +, name it <b>PageTurner</b>, choose <b>Modern (V2)</b> and <b>Simple Layout</b>.
  <ul>
  <li>The outer <b>Column</b>: add the style <b>Background</b> with colour <code>%pt_bg</code>.</li>
  <li>The <b>Text</b>: ID <code>status</code>, text <code>%pt_text</code>, color <code>%pt_fg</code>, size about 24, centred, with some <b>Padding</b>.</li>
  </ul></li>
<li><b>Task:</b> in the TASKS tab press +, name it <b>PageTurner banner</b>, with these three actions:
  <ol>
  <li>Scene v2 &rarr; <b>Dismiss Scene v2</b>: Screen ID <code>pageturner</code>, <i>Continue after error</i> on.</li>
  <li>Task &rarr; <b>Stop</b>, with the condition <code>%pt_hide</code> = <code>1</code>.</li>
  <li>Scene v2 &rarr; <b>Show Scene v2</b>: Name <b>PageTurner</b>, Screen ID <code>pageturner</code>, Display mode <b>Overlay</b>, X <code>50%</code>, Y <code>75%</code>, width <code>100%</code>,
      <i>Blocking overlay</i> off, no show / dismiss animation, Auto dismiss blank, <i>Show over everything</i> on, <i>Long click root to dismiss</i> on, <i>Drag off screen</i> off,
      <i>Continue after error</i> on.</li>
  </ol>
  In the task's settings (&#9881;) set <b>Collision Handling</b> to <b>Abort Existing Task</b>.</li>
<li><b>Profile:</b> in the PROFILES tab press +, choose Event &rarr; System &rarr; <b>Intent Received</b>, set Action to <code>net.pageturner.STATUS</code>, go back and pick the task
    <b>PageTurner banner</b>.</li>
<li>If Tasker asks to <b>display over other apps</b>, allow it.</li>
<li>In PageTurner, tick Settings, Phone and camera, More options, <i>Show the status banner on the phone too</i>, and restart PageTurner.</li>
</ol>
<p><b>Keep it below the camera picture</b>, or it looks like movement. If it covers the picture, make Y bigger; if it is off the screen, smaller. To clear it by hand, press and hold it.</p>
<p><b>Nothing shows?</b> In Tasker, open &#8942; &rarr; Monitoring &rarr; <b>Run Log</b>. Each message should run <i>PageTurner banner</i>. An action marked <i>skipped, condition not met</i> has a
condition it should not have: only Stop has one.</p>""")

    page(MORE, "keys", "Keyboard shortcuts", _table(
        ("Space", "Take a photo now, or resume"), ("P", "Pause or resume"), ("R", "Retake the selected page (again to cancel)"), ("K", "Keep the selected page as it is"),
        ("Delete", "Discard the selected page (you can undo it)"), ("N", "The next page that needs a look"), ("&larr; &rarr;", "The page before or after"),
        ("H", "What is outlined on the photo: all, matches or nothing"), ("I", "Start an item on this page"),
        ("Ctrl+0", "Home"), ("Ctrl+1, 2, 3", "Take photos, Check photos, Explore the text"), ("Ctrl+F", "Find, wherever you are"), ("Ctrl+E", "Export PDF"),
        ("Ctrl+Shift+C", "Copy a citation for the page, or the pages selected"), ("Ctrl+S, Esc", "While you correct the text: save it, or leave it as it was"),
        ("Tab", "The next button or box; a yellow edge shows where you are"), ("F1", "This help")) + """
<p>Those for a page or the camera work in Take photos and Check photos only.</p>""")

    page(MORE, "touch", "Tablets and touch screens", """
<ul>
<li><b>Swipe</b> up or down anywhere on a list or a text to scroll it.</li>
<li><b>Press and hold</b> a button or tag for a second to see what it does, without pressing it.</li>
<li><b>Tap &middot;&middot;&middot;</b> under the photo in Check photos for what else you can do with a page.</li>
<li><b>Tap the &#9432; signs</b> for more about a part of the screen.</li>
</ul>""")

    page(MORE, "files", "Where things are saved", """
<p>In the folder set in Settings, Saving. <b>Open the folder with your photos</b> on Home shows it. Each piece has its own folder:</p>
""" + _table(
        ("PIECE_0001.jpg", "The page, straightened and cropped."),
        ("PIECE_0003_1.jpg, _2.jpg", "The two pages of a photo that was split later."),
        ("_originals, _spreads", "The photos as they were taken. Those of two pages are in _spreads."),
        ("_replaced", "The photos of pages you took again."),
        ("_discarded", "The pages you discarded."),
        ("_waiting", "Notes of photos that are still only on the phone."),
        ("_export", "The PDF and its summary."),
        ("_redetect_undo", "To undo the last <i>Crop and read again</i>. Only there while PageTurner is open.")) + """
<p>Beside them, for all pieces together:</p>
""" + _table(
        ("_notes, notes.csv", "Your notes, tags, pins, items, corrections and the words you typed in to look for. In the backup too."),
        ("_findings", "Your findings, and a copy of each to read (.md). In the backup too, without the copies."),
        ("_ocr, ocr_pages.csv, matches.csv", "The text of each page, and every match. The .csv files open in Excel."),
        ("_deep", "What the deep read made of each page."),
        ("_names", "The names found, and your corrections to them. Those are in the backup too."),
        ("_translations", "Your translations. In the backup too."),
        ("capture_log.csv", "A line for every photo taken.")) + """
<p>In <b>_notes</b> and <b>_findings</b>, the folder <b>_earlier</b> has each file as it was before the last 10 days on which you changed it. <b>_deleted</b> has the subjects you deleted.</p>""")

    page(MORE, "limits", "What to be careful about", """
<p>PageTurner helps you find things. It does not replace looking at the photo. <b>Finding nothing does not mean nothing is there</b>, so check the photo before you quote, cite or rule anything out.</p>
""" + _table(
        ("Reading", "Good with clear print and typing. Poor with handwriting, faint copies, stains and tables. It can be sure and wrong, above all with numbers and names."),
        ("Deep read", "Better with handwriting, but it guesses, and can write names and dates that are not on the page."),
        ("Matches and search", "They look in the text that was read, so a misread name can be missed."),
        ("Photo checks and cropping", "They go by rules of thumb. A green page can still have a fault. The whole photo is always kept."),
        ("Entities", "Two people with the same name are put together, and unusual spellings stay apart until you combine them."),
        ("Places", "Only towns and villages of about 500 people or more are known, not farms, hills or rivers. Where several share a name, a big one, or one in the country your documents mention most, "
         "is chosen. Areas have today's borders."),
        ("Dates", "Read as day before month. A date without a year gets the year of its page, if the page has only one."),
        ("Translation", "For the gist, not for quoting."),
        ("Citations", "Image numbers, not folio numbers. Check the layout your archive asks for.")))
    return out

