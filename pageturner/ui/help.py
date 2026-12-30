"""The help page (F1 or the ? button)."""
from pageturner.settings import VERSION
from pageturner.ui import theme


def _tag(level, text):
    col, tint = theme.level_color(level), theme.level_tint(level)
    fg = "#005a30" if level in ("ok", "hit") else theme.TEXT
    if level == "maybe":
        tint, fg = col, theme.on(level)
    return f"<span style='background:{tint}; color:{fg}; font-weight:700'>&nbsp;{text}&nbsp;</span>"


def help_html():
    L = theme.LEVELS
    red, amber, green, star = (f"<b style='color:{L[k][0]}'>{L[k][2]} {w}</b>" for k, w in
                               (("problem", "Red"), ("check", "Amber"), ("ok", "Green"), ("hit", "Green star")))
    maybe = _tag("maybe", "? Yellow")
    blue = f"<b style='color:{theme.READ_C}'>blue</b>"
    redt = f"<b style='color:{theme.UNREAD_C}'>red</b>"
    muted = theme.MUTED
    return f"""
<style>
h2 {{ margin-top: 18px; }} h3 {{ margin-top: 12px; }} td {{ padding: 3px 6px; vertical-align: top; }}
p, li {{ font-size: 12.5pt; line-height: 140%; }}
</style>
<h1>PageTurner help <span style="font-size:small; font-weight:normal">version {VERSION}</span></h1>
<p><a href='#start'>Getting started</a> &middot; <a href='#photos'>Taking better photos</a> &middot; <a href='#capture'>The Take photos screen</a> &middot;
<a href='#bar'>The buttons under the pictures</a> &middot; <a href='#colours'>Colours and warnings</a> &middot;
<a href='#text'>Reading the text</a> &middot; <a href='#correct'>Correcting the text</a> &middot; <a href='#review'>Check photos</a> &middot; <a href='#notes'>Notes, tags and pins</a> &middot;
<a href='#find'>Find and highlight</a> &middot; <a href='#items'>Items and covers</a> &middot; <a href='#loose'>Loose sheets and cropping</a> &middot; <a href='#two'>Two pages in one photo</a> &middot;
<a href='#update'>Cropping and reading again</a> &middot; <a href='#analysis'>Explore the text</a> &middot; <a href='#findings'>Findings</a> &middot; <a href='#timeline'>Timeline and map</a> &middot;
<a href='#lists'>Word list and file list</a> &middot; <a href='#phonebanner'>Phone banner</a> &middot; <a href='#keys'>Keys</a> &middot; <a href='#touch'>Tablets and touch screens</a> &middot;
<a href='#files'>Where things are saved</a> &middot; <a href='#limits'>What to be careful about</a> &middot; <a href='#leaving'>Before you leave</a> &middot; <a href='#trouble'>If something goes wrong</a></p>

<a name='start'></a><h2>Getting started</h2>
<ol>
<li>PageTurner opens on <b>Home</b>. Press <b>Take photos</b>, type the reference of the piece and press <b>Next</b>. A <i>piece</i> is what you order from the archive,
    e.g. <b>ABC 12/345</b>; the documents inside it are its items. To go on with one you started before, pick it from the list, or press <b>Carry on</b> on Home.</li>
<li><b>Connect the phone</b> with the USB cable, unlock it and open the camera app. The banner on the Take photos screen says when it is ready.</li>
<li>For the next piece, type its reference in the <i>Piece</i> box at the top and press Enter (or pick it from the list if you have added
    a file list), or go back to Home.</li>
<li>Optional: <b>add a word list</b>, the names and words to look for on every page, and <b>a file list</b>, the pieces to pick from in the <i>Piece</i> box.
    You can type the words in. Both are under <b>Word list and file list</b> in the settings menu at the top right: see <a href='#lists'>Word list and file list</a>.</li>
<li>In the bar under the pictures choose <b>Auto</b> (a photo is taken by itself) or <b>Space</b> (you press Space), and how
    many pages are in each photo: one page, two side by side (an open book) or two stacked.</li>
<li>Press the big <b>Start capturing</b> button.</li>
<li><b>Turn a page and hold still.</b> The photo is taken when the page is still and the outline in the live picture is green. While the banner is
    <b>grey</b> the photo is being taken: don't touch the page. When it turns <b style='color:{L['ok'][0]}'>green</b> (&ldquo;Page 12 saved &mdash; turn the page&rdquo;), turn to the next.</li>
<li>If the banner turns {red}, do what it says, then press <b>Retake</b> &mdash; or <b>Keep anyway</b> if the page is fine. If it says the photo is still on the phone, see <a href='#lost'>below</a>.</li>
<li>Press <b>I've finished</b>: it checks that everything is saved, and can make a PDF.</li>
</ol>
<p><b>Did the page turn?</b> Under the live picture, &ldquo;42% like page 12&rdquo; says how alike the page in view is to the last one photographed. If it is
still the same page the outline turns <b style='color:{L['check'][0]}'>amber</b>, and Auto waits up to 8 seconds before it takes it again. Both can be changed in Settings, Automatic photos, More options.</p>
<a name='lost'></a><h3>Photos that are still on the phone</h3>
<p>Every photo is noted down as soon as it is taken, and copied from the phone a moment later. If that goes wrong, because the cable came loose, the disk is full or PageTurner
was closed, its page is <b>red</b> and keeps its number, also after a restart. Plug the phone in and unlock it: the photos are then copied by themselves. Or press <b>Copy it again</b>, or for all of them <b>&middot;&middot;&middot; More</b>, <b>Copy photos not saved yet</b>.
<b>Don't delete photos from the phone until <a href='#leaving'>Before you leave</a> says that all are saved.</b></p>
<p><b>Closing.</b> If photos are still being copied, PageTurner asks whether to save them first. If you close anyway, they are copied the next time.</p>
<p><b>Photos you already have</b>, from another camera or from before, can be added as new pages: <b>Add photos that are already on this computer</b> on Home, or <b>&middot;&middot;&middot; More</b> on the Take photos screen, <b>Add photos from this computer&hellip;</b> They are copied; the files
themselves are not touched.</p>

<a name='photos'></a><h2>Taking better photos</h2>
<p>Press <b>How to take good photos</b> at the top of this window for eight steps with pictures (<b>How to use PageTurner</b> does the same for the app). In short:</p>
<ul>
<li><b>Phone on a stand</b>, level, straight above the table.</li>
<li><b>Plain paper between the page and the ones below.</b> In a folder, slide a plain sheet directly under the page you are photographing, and move it on with each page.
It hides the writing on the pages below, the folder and the table, and makes the edges easy to find, so it helps most of all. It should be bigger than the page and
another colour: dark under white paper, light under brown or blue.</li>
<li><b>Cover the pages beside it</b> with another plain sheet, unless you want both. If time is short, do it for thin paper and loose sheets.</li>
<li><b>Right way up.</b> Turned pages are put right by themselves, but that is slower and now and then goes wrong.</li>
<li><b>Even light</b>: no shadow of the phone or your hands, no lamp reflected in the page.</li>
</ul>
<p>Ask the reading room staff first what is allowed, and never force a page that is bound or fastened.</p>

<a name='capture'></a><h2>The Take photos screen</h2>
<table>
<tr><td><b>Live camera</b></td><td>What the phone sees now. The outline is green when the whole page is in view, red when part is cut
off (follow the arrow). The line underneath is about the live picture only: {_tag('ok', 'STILL')} or moving, whether the light is
good ({_tag('check', 'TOO DARK')}, {_tag('check', 'GLARE')}), and a quick <b>text test</b> &mdash; every few seconds, when the
reader is not busy, the live picture is read to check the text will come out ({_tag('ok', 'TEXT READS 90%')}) and to spot
word-list words before you take the photo ({_tag('hit', 'FOUND')}). The test uses the phone's screen, so the real photo reads better.</td></tr>
<tr><td><b>Last page</b></td><td>The page just saved, flattened and cropped. The tags underneath show each check, so you can see
<b>why</b> a page is red, amber or green (hover over or tap them for details). Buttons: the pen (<b>highlight</b>: what is outlined, key H),
<b>Original</b> the photo as taken, &#8635; rotate, &#10530; bigger. Click the page to open it big, next to its text and your notes.</td></tr>
<tr><td><b>Bottom right</b></td><td>What has happened, newest at the bottom. Scroll or swipe it to look back, click a message to see all of it and to show its page, or drag the gap above it to
see more. A warning that isn't about a page, such as a backup that failed or a phone that is nearly full, stays at the top of it until you press <b>OK</b>.</td></tr>
<tr><td><b>The pages so far</b></td><td>In a column at the right. Click one to show it. The coloured buttons above them go to
the next page <b>to retake</b>, <b>to check</b>, or with a word from your list (<b>matches</b>).</td></tr>
</table>

<a name='bar'></a><h2>The buttons under the photos</h2>
<p>The buttons stay in the same place; any that can't be used right now are greyed out with a dashed edge.</p>
<table>
<tr><td><b>Big green button</b></td><td>Always the next thing to do: Choose a piece, Start capturing, Pause, Resume, Retake page 12&hellip;</td></tr>
<tr><td><b>Take photo</b></td><td>Take a photo now, without waiting for the page to be still (Space).</td></tr>
<tr><td><b>Retake</b></td><td>Take the selected page again. The old photo is kept in the <i>_replaced</i> folder (R).</td></tr>
<tr><td><b>Keep</b></td><td>The warning on the selected page is wrong or doesn't matter: clear it (K).</td></tr>
<tr><td><b>&middot;&middot;&middot; More</b></td><td>Adjust the crop, use the whole photo if the crop cut something off (and crop it again), find the edges again, split into two pages or make one page of them again, read the text again. To turn the page use the button above it; to discard it, Del or a right-click on it in the strip. Also for the piece: add photos you already have, and copy those not saved yet.</td></tr>
<tr><td><b>Auto / Space</b></td><td>Take photos by themselves when the page is still, or only when you press Space.</td></tr>
<tr><td><b>1 page, 2 L/R, 2 T/B</b></td><td>One page per photo, two pages side by side (an open book, split into left and right), or two
pages stacked (split into top and bottom). If you chose <b>Split them for me</b> in Settings there is also <b>1 or 2</b>: see <a href='#two'>Two pages in one photo</a>.</td></tr>
<tr><td><b>% overlap</b></td><td>Only there for two pages per photo: how much of the middle goes on both pages, so text near the fold isn't lost.
Press &minus; and + to change it, or type a number.</td></tr>
<tr><td><b>Off, Quick, Deep</b><br>(under the pages)</td><td>How pages are read, with how far that has got beside it. <b>Quick</b>: each page is read as it is saved, and checked against the word list. <b>Deep</b>: then the hard parts (handwriting) are read again, slowly, in the background; it keeps the computer busy, so choose Quick if that is a nuisance. <b>Off</b>: pages are not read, so PageTurner cannot search them, or tell you that writing is hard to read or that a photo holds two pages.</td></tr>
<tr><td><b>Finishing</b></td><td>Press <b>I've finished</b>: see <a href='#leaving'>Before you leave</a>. For a break, press <b>Pause</b> (P); Resume carries on with the next page number.</td></tr>
</table>

<a name='colours'></a><h2>Colours and warnings</h2>
<p>{green} saved and fine &nbsp; {amber} a warning, worth a look &nbsp; {red} take it again &nbsp; {star} a word-list match &nbsp; {maybe} a possible match (nothing to fix, just have a look). On the strip of pages the reason is written in a coloured bar across the picture.
Colour is always shown with a sign and a word.</p>
<table>
<tr><td>{_tag('problem', 'Cut off')}</td><td>Part of the page runs off the photo. Move the page the way the arrow shows and retake.</td></tr>
<tr><td>{_tag('problem', 'Something on the page')}</td><td>A hand is over the page. Move it away and retake.</td></tr>
<tr><td>{_tag('check', 'At edge')}</td><td>The page reaches the edge of the photo there. Often fine; check nothing is missing.</td></tr>
<tr><td>{_tag('check', 'Ragged')}</td><td>The page outline is very uneven. Check nothing is lying over it.</td></tr>
<tr><td>{_tag('problem', 'The photo is still only on the phone')}</td><td>It couldn't be copied. Check the cable and press <b>Copy it again</b>: see <a href='#lost'>Photos that are still on the phone</a>.</td></tr>
<tr><td>{_tag('check', 'Blurry')}</td><td>The text looks soft. Hold still (or check the focus) and retake &mdash; or keep it if it reads fine.</td></tr>
<tr><td>{_tag('check', 'Same as the page before?')}</td><td>Did the page turn? Retake, or keep it if it really is a new page.</td></tr>
<tr><td>{_tag('check', 'Edges not found')}</td><td>The whole photo was kept. Use <b>Crop</b> in Check photos to set the corners. If it happens often,
slide <a href='#photos'>plain paper of another colour</a> under the page.</td></tr>
<tr><td>{_tag('check', 'Two pages?')}</td><td>One page was expected, but the photo looks like two. <a href='#two'>Split it</a>, or keep it.</td></tr>
<tr><td>{_tag('check', '30% text read')}</td><td>Most of the writing couldn't be read. Look at the red outlines on the photo; retake if
it's blurry or in shadow. Old handwriting often reads poorly however good the photo.</td></tr>
<tr><td>{_tag('maybe', 'Maybe: ...')}</td><td>A weaker or uncertain word-list match. Have a look at the page.</td></tr>
</table>
<p>When the banner is {red}, automatic capture waits until you choose Retake or Keep, so nothing is missed.</p>

<a name='text'></a><h2>Reading the text</h2>
<p><b>% read</b>: of the parts of the page that look like writing, how much was read confidently. Drawings, ruled lines, photos
and the edge of the book are not counted. Below 50% the page is marked amber to check.</p>
<p>On the photo, with the highlight set to <b>All</b>: {blue} outlines are text that was read, {redt} outlines are text that couldn't be read,
and <b style='color:{L['hit'][0]}'>green</b> boxes (always shown, drawn strongest) are word-list matches. The match you jumped to
from a pill is outlined in yellow.</p>
<p><b>Which words are these?</b> Select words in the page text and they are marked in <b style='color:{theme.PICK_C}'>purple</b> on the photo. It works the
other way too: in Check photos and in the big view, click a line on the photo, or drag over some words, and they are selected in the text (in the deep read, where there is one), ready to copy. When you have zoomed
in, dragging moves the photo: hold Shift to select. Where a word is within its line is worked out from the length of the line, so it can be a little off. The deep read does not know exactly where its lines are: where the fast
reader did not see the same words, the mark is only roughly right.</p>
<p><b>Writing that shows through the paper.</b> On thin paper the reader also picks up the writing on the back, which is backwards. When an area reads well only once it
is flipped, it is left out: it is not outlined, not deep read and does not lower the % read. Hover over the % read to see how many areas were left out. Very faint scraps
on the same page are left out too, so now and then real writing can be missed. If so, use <b>Read area</b>.</p>
<p><b>Read area.</b> To have a part of a page read that was missed, press <b>Read area</b> above the photo in Check photos (or its sign in the big view) and drag a box round the
writing. The deep reader reads it next, also when the deep read is switched off, and the text is put in its place in the page text. Areas you choose are kept when the page's text
is read again, but not when the page is cropped again or retaken.</p>
<p>Text is read in the background, a page at a time, without slowing the camera. If the reader ever stops, it is restarted and
nothing is lost; pages that were missed are picked up automatically.</p>
<p><b>&#9670; Deep read.</b> The fast reader is good with print but poor with handwriting and with entries written on forms.
So the parts it struggled with (the {redt} and faint outlines) are read again by a second, slower reader that is much better
at handwriting (a small AI model that runs on this computer; <a href='#readers'>there are two to choose from</a> &mdash; nothing is sent anywhere). It works in the
background only while the fast reader has nothing to do, at the lowest priority and with a capped share of the computer
(Settings, Reading the text, More options), so it falls behind during a long session and catches up when you pause or stop.
The same settings show how fast it has been on this computer, and can let it <b>use the graphics chip</b> (a 31 MB download the first
time), which is often about twice as fast. If the computer stutters while it reads, lower <b>Graphics chip use</b> there: the reader
then pauses many times a second to let other programs draw, and takes longer.</p>
<p><a name='readers'></a><b>Which deep reader?</b> These readers work by <b>predicting</b>. From the picture, and the words they have written so far, they work out which words are
likely to come next. So all of them make mistakes, above all where the writing is hard to see, and a wrong name, number or date can look quite right. Each makes different
mistakes, and how well one does depends on the handwriting, the paper and the photo. On 35 hard parts of pages we compared by eye, <b>GLM-OCR</b> (used unless you choose
another) got slightly more words right than <b>Qwen3-VL 2B</b>, made up about a third fewer, and was about twice as fast; but it sometimes left out handwriting beside print, without a sign of it.
That is a small test, and <b>your own pages may give a different answer</b>. To try the other one, choose it in Settings, Reading the text, download it, and
then read a few pages you know again (More, <i>Read the text again</i>, with the deep read on). Pages read before keep their text until they are read again. Hover over the
deep read's sign under a page to see which reader it was.</p>
<p><b>Changing piece.</b> The open piece always goes first. When you switch, pages still waiting from the last piece stay in the
queue behind it, and when the open piece has nothing left the deep read carries on with other pieces, the most recently
photographed first. It can find word-list terms there too; the pop-up names the piece. Turn this off in Settings, Reading the text, More options, if you would
rather it only did the open piece.</p>
<p><b>Possible matches.</b> A {_tag('maybe', '? Maybe')} match is a word close to a term on your list (a letter or two
different, or without its context words). The deep read always re-reads the lines these are on. If it finds the word itself,
it counts as a match and you are not asked; otherwise hover over the word to see what it made of it. In Check photos, a line above the page text asks about each one (it is only there when there is something to decide): <b>Match</b> makes it a definite
match (green, and counted in Explore the text, the CSV files and the PDF summary), <b>Not a match</b> removes it from the page, and
<b>Undo</b> puts it back. The arrows go to the possible match before or after it, also on other pages. Click a ? pill to pick which word; <b>Maybe</b>, under <b>More</b> above the pages, lists the pages still to
decide. Your decisions are kept if the page is re-cropped, read again or retaken.</p>
<p><b>How far reading has got.</b> The bar beside <b>Off, Quick, Deep</b>, under the pages on Take photos, shows
how many pages each reader has finished and roughly how long is left, e.g. <i>Deep read: 63/126 (approx 4hr 30min)</i>. Under the photo, a line says where that page is in the queue (for example &ldquo;&#9670; 6th in line &middot; about
5 min&rdquo; for the deep read). <b>Priority read</b> beside it moves that page to the front of the deep-read
queue. A page already being read pauses after the area it is on and carries on afterwards. The times are estimates. They
are learnt from the pages read on this computer, for each processor setting, and remembered, so they improve as you go. They can still be
well out for a page unlike the last few, or when the computer is busy or hot.</p>
<p><b>The five signs at the top right</b> show what is going on in the background on every screen: cropping again, reading, the deep read, finding
names, and translating. A sign with a dot is working; a dim one has nothing to do or is switched off. Hover over them for how
much is left and roughly how long, or click them for the same in a window that stays. Saving has no sign, as it is done in a moment.</p>
<p><b>When PageTurner starts</b>, the piece you have open is loaded first, then the others. Until a photo or a page's text is ready,
a loading bar shows in its place. You can carry on working meanwhile.</p>
<p>The deep read's text takes the place of what the fast reader made of the same part of the page. It has a grey background and begins with &#9670;. <b>Hover over it</b> to see
what the fast reader made of the same part, as the deep read can be the one that is wrong. A line of the fast reader with a match or a search result that the deep read does not have
is shown as well, in [brackets]. Copying and saving the text give the same. Matches it finds are in the pills (&#9670; =
found only by the deep read), on the photo, and in Explore the text. <b>When it finds a word-list term the fast reader missed, a small
window pops up</b> listing the page; press Show to see it. It doesn't take the keyboard, so you can keep capturing. This model
can guess plausibly but wrongly (e.g. a place name), so always check a deep-read find against the photo.</p>
<p><b>Made-up text.</b> Where the writing is too small, too faint or upside down, this kind of reader does not stop: it writes something
that looks right. PageTurner keeps how sure it was of each word, and <b>leaves out</b> what it was only guessing at, and what cannot be of the time
(websites, much later years). Left-out text is not searched or matched. Under the page text, &ldquo;Left out: 3 lines&rdquo; can <b>Show</b> them and
<b>put back</b> any that are right. This catches most of it, <b>not all</b>: check the photo, and <a href='#correct'>correct or remove</a> what is wrong.
You can turn leaving out off in Settings, Reading the text, More options.</p>
<p>Pages deep read by an older version of PageTurner, which sent the writing in too small, are deep read again by themselves when there is nothing else
to read. Until then their old text stays, with the plainly impossible lines left out.</p>

<p><a name='models'></a><b>Better models.</b> PageTurner is made to run on an ordinary laptop, without the internet and without sending your photos anywhere, so the models
it reads with are light ones. Others read much better, above all handwriting: larger ones for a computer with a strong graphics card, and online services. It may be
possible to connect one. There is no setting for that, so it takes some programming; the TECHNICAL.md file that comes with PageTurner says where to start. An online service gets
a copy of your pages, so check first that the archive's rules allow it.</p>

<a name='correct'></a><h2>Correcting the text</h2>
<p>Press <b>Correct</b> (the pencil) above the page text. Each line in the box is a line on the page, and the one you are on is outlined on the photo.</p>
<ul>
<li><b>Type over</b> a mistake, <b>delete</b> a line that should not be there, or press Enter to <b>add</b> one that was missed.</li>
<li>The deep read's text has a box of its own. <b>Remove it all</b> takes out everything it wrote for the page.</li>
<li><b>Save</b> (Ctrl+S) uses the corrected text; <b>Cancel</b> (Esc) leaves it as it was. Going to another page saves too.</li>
<li>For a single line, <b>right-click</b> it in the page text: <i>Correct this line</i> or <i>Remove this line</i>.</li>
</ul>
<p>The corrected text is used everywhere: search, word-list matches, dates, entities, translation, the CSV files and the PDF summary. Corrected lines are marked &#9998;, and
the page gets a <i>Text corrected</i> tag.</p>
<p>What the reader read is kept, so nothing is lost: <b>Undo</b> takes back the last change, and <b>Put back what was read</b>, then Save, takes back all of them on that page. If the
page is read again, your corrections are put on the same lines. Any that no longer fit are listed under the text, never put in the wrong place.</p>
<p><b>Unread</b>, under <b>More</b> above the pages in Check photos, lists the pages with much text that could not be read. When you have done what you can with one, press
<b>Save as final</b> below the text: it leaves that list, and what could not be read stays marked on the photo.</p>

<a name='review'></a><h2>Check photos</h2>
<p>Look at any page closely: scroll to zoom, drag to move, double-click to zoom in and out. Which page it is, is in the corner of the photo. The row above it
is about <b>all pieces</b> together: how many pages there are, how many have been read and deep read, and how many are to retake, to check, may have a match or have one.
Press one of those numbers to see the pieces they are in and go to one. Under the photo are the page's
status, a tag for every check, and the word-list terms found; click a term to go to it. <b>Crop</b> lets you drag the four corners onto the page; <b>Original</b> shows the
photo as taken. The filters above the pages show only pages to retake, to check or with matches, and under <b>More</b> those unread or with possible matches; below them you can show
one tag or one item. <b>Ctrl</b> or <b>Shift</b> + click selects several pages, to <b>Keep</b> or <b>Tag</b> them together. To discard a page,
right-click it, or press Delete.</p>
<p>Above the page text here and in the big page viewer are buttons to copy the page's text, copy a reference for it, and <b>Add to findings</b>
(see <a href='#findings'>Findings</a>).</p>
<p><b>Image</b> shows sliders for <b>Brightness</b> and <b>Contrast</b>, and a <b>Clean background</b> switch that turns
yellowed, stained or shadowed paper white so the writing stands out. The page changes as you move them; a moment after you stop,
the text is read again with the new settings (watch the % read). They are also used in the PDF. The photo file itself is never
changed: <b>Normal</b> puts the page back as it was taken.</p>
<p><b>What is read again?</b> A page that has been read is always read again by itself, a few seconds after your last change or when you go to another page, when you change its <b>crop</b>, its <b>Image</b> settings or its <b>rotation</b>, even if
automatic reading is switched off. If the deep read is on, or the page had been deep read before, its hard parts are then deep read again too. To read a page again
without changing it: More, <b>Read the text again</b>.</p>

<a name='notes'></a><h2>Notes, tags and pins</h2>
<p>Beside <b>Page text</b> (in Check photos and the big page viewer) is a <b>Notes</b> tab. Type a note and tags (separated by commas);
they save by themselves. As you type a tag, ones you have used before in any piece are suggested. A &#9998; on the page's picture shows it has a note or pins.</p>
<p><b>Markdown.</b> A note is shown formatted; click it to edit what you typed. Press the button in the corner of the box for buttons that make words bold or italic
(Ctrl+B, Ctrl+I) or a link (Ctrl+K), and lines into a heading or a list; press again to undo that. Or type it: <b># </b> for a heading, <b>**bold**</b>, <i>*italic*</i>,
<b>- </b> or <b>1. </b> for lists, <b>[words](https://&hellip;)</b> for a link, and <b>|</b> between the cells of a table with a line of <b>|---|---|</b> under its
first row. Pins can have bold, italics and links. Anything that is not plainly Markdown, such as &ldquo;12. Smith&rdquo; or &ldquo;5*6&rdquo;, is shown as
you typed it. The PDF, notes.csv and Search have the text as typed.</p>
<p><b>Pins:</b> press <b>Add pin</b>, then click the photo. Write what it marks in the list; drag the marker to move it. Pins stay
on the same spot of the photo when the page is re-cropped or rotated. After a retake you are asked to check them.</p>
<p>Notes stay with the page through retake, rotate, and cropping again. Discarding a page takes them with it, and Undo brings
them back. <b>Explore the text</b> looks through them too, and they are listed in <b>notes.csv</b>. To put them in the PDF, turn that on in Settings.</p>

<a name='find'></a><h2>Find and highlight</h2>
<p>The <b>highlight</b> button (a pen; key <b>H</b>) has three settings: <b>all</b> (text read, not read, and matches), <b>matches</b> only, and
<b>none</b> (just the photo).</p>
<p><b>Find</b> (Ctrl+F in Take photos, Check photos and the big viewer, or the magnifying glass in the corner of the text) outlines every hit on the photo and in the text, shows &ldquo;3 of 7&rdquo;,
and steps through them with the arrows or Enter, across the whole piece or one page. The <b>&middot;&middot;&middot;</b> button beside it chooses this page or the whole piece, and similar spellings or exactly what you type. The big viewer starts with the page you opened. <b>Similar spellings</b> also finds words read with
small mistakes or that sound alike (Smith / Smyth); turn it off for exact words only.</p>
<p><b>New words:</b> select a word in the page text and right-click. <i>Highlight on this piece</i> marks it on every page of the
piece; <i>Add to the word list</i> looks for it in every piece, from now on. If you have a word list of your own, it is written in there (close it in Excel first).</p>

<a name='items'></a><h2>Items and covers</h2>
<p>A piece often holds several items, such as monthly diaries. On an item's first page press <b>Start item here</b> (Notes tab,
right-click on the page, or key <b>I</b>). The title then shows on that page, you can filter the pages by item, and the PDF gets
a bookmark for each. When a page <i>looks</i> like a cover, you are asked in Check photos: &ldquo;Looks like a cover. Start a new item here?&rdquo;
It is only a guess: answer <b>Yes</b> or <b>Not a cover</b>.</p>

<a name='loose'></a><h2>Loose sheets and cropping</h2>
<p>A page is only straightened (perspective corrected) when its edges are clearly found. Otherwise it is cropped loosely or left
whole. Where one side of the outline looks like a fold rather than the paper's edge, everything beyond it is kept.
Thin or see-through paper can still be cropped wrongly: the photo is kept, so use <b>Crop</b> in Check photos. From the &#9881; menu, <b>This piece&hellip;</b> sets, for the current piece only: <b>Loose
sheets</b> (no cut-off, edge or ragged warnings; real problems still pause), how to crop, and warnings that are fine for the whole piece.</p>
<p><b>One sheet of an open file.</b> Turn on <b>In an open file, crop to the one sheet with the writing on it</b> in Settings, Saving, More options (a
40 MB download the first time; it runs on this computer). Once a page has been read, the papers turned over above it are left out, and
so is the bigger sheet that a small one lies on. It takes some seconds in the background, and the page is then read again. When another
sheet may matter too, the whole file is kept: that is quite often, for example with writing on both sheets, or a page of handwriting that the
fast reader cannot read. If it leaves out something you need, use More, <b>Crop to the whole open file</b>, or set it for the whole piece
in <b>This piece&hellip;</b>.</p>
<p><b>Level lines.</b> Writing is often not square to its paper. Once a page has been read it is turned so that the lines are level (if
they all slope the same way). This can be turned off in Settings, Saving, More options. Corners you set by hand are left exactly as you set them.</p>
<p>To crop all pages again from the photos as they were taken, see <a href='#update'>Cropping and reading again</a>.</p>

<a name='two'></a><h2>Two pages in one photo</h2>
<p>When every photo shows two pages, choose <b>2 L/R</b> or <b>2 T/B</b> on the Take photos screen and each is split as it is taken. If you forget, or only some do:</p>
<ul>
<li><b>PageTurner tells you.</b> When a photo taken as one page turns out to hold two, it gets an amber warning, and you are asked in Check photos. <b>Split it</b> cuts it where
the pages meet; <b>Choose where&hellip;</b> lets you drag the line; <b>It is one page</b> stops it asking. To do all of them at once: the <b>&middot;&middot;&middot;</b> beside <b>Pages</b>, <b>Split pages that look
like two&hellip;</b> Pages from before this was added are looked at when you open the piece.</li>
<li><b>Or it splits them itself.</b> Choose <b>Split them for me</b> in Settings (Two pages in one photo). The page buttons then start with <b>1 or 2</b>: PageTurner
tells. Pressing <b>1 page</b>, <b>2 L/R</b> or <b>2 T/B</b> overrules it for the photos that follow. A photo is split
soon after it has been read, while you carry on.</li>
<li><b>Any page, by hand:</b> More (or right-click a page), <b>Split into two pages&hellip;</b> <b>Make it one page again</b> undoes it, now or later, and puts the notes and
tags of both on the one page.</li>
</ul>
<p>It can only tell once the page has been read, and needs a clear fold and print it can read on both sides. So it misses pages of handwriting, and pages that lie
different ways up. In a trial on 98 photos it noticed 15 of the 20 that had writing on two pages, and was never wrong about the others.</p>
<p><b>Page numbers:</b> page 3 becomes <b>3_1</b> and <b>3_2</b>, also in the names of the files. No other page changes its number, so what you have cited or
written down stays right. If you cited page 3 itself, say which half you meant. (With <b>2 L/R</b> or <b>2 T/B</b> pressed the two pages simply get the next two numbers.)</p>

<a name='update'></a><h2>Cropping and reading again</h2>
<p>To do pages again, in this piece or in all of them, choose <b>Crop and read again&hellip;</b> in the settings menu at the top right.</p>
<ol>
<li>Choose <b>This piece</b> or <b>All pieces</b>, and <b>All pages</b> or <b>Only pages done by an older version</b>. PageTurner gets better at cropping and
    reading, but pages you saved before stay as they were; the activity list says so when you open such a piece.</li>
<li>Tick what to do. Pages that are cropped again are also read again, and pages that are read again are also deep read again, so those are ticked with it.
If deep read is off, you can switch it on (or off) there. It is then on for new pages too.</li>
<li>If the computer runs out of memory, PageTurner makes room, waits a moment and tries again, up to three times. Pages that still could not be done are named in the activity
list with their piece, and are offered here the next time: <i>Only the pages that could not be cropped</i>.</li>
<li>With <b>All pages</b>, pages that have no text yet are read too, and first. If there are any that are not waiting to be read already, for example because you stopped it,
you can also choose <i>Only the pages with no text</i>.</li>
<li>Press <b>Start</b>.</li>
</ol>
<p><b>See before and after</b> shows how the pages of this piece would be cropped, before anything is changed.</p>
<p>Your notes, tags, pins, rotation, picture settings, corrections and match decisions are kept, and the old text stays until the new is there.
<b>Crops you made by hand</b> (corners you set, or the whole photo or whole open file you chose) are left as they are, unless you tick <i>Also replace crops you made by hand</i>.
<b>Undo the last cropping</b>, in the same window, puts the pages back until you close PageTurner (pages you have changed since are left as they are). Reading again
cannot be undone.</p>
<p><b>Cropping can take hours</b> if you have many pages, and the pages as they were are kept until you close PageTurner, which takes room: the window says how much. You cannot
take photos or open another piece until the cropping is done; after that you can work on while the pages are read again, and new photos are read first. The deep read waits
until all is done.</p>
<p><b>While it is going on</b> a window shows how far it is. <b>Stop</b> ends it after the page it is on, and the pages not done yet stay as they are. If the computer is slow, lower
the number of <b>processor threads</b> there. <b>Hide</b> puts the window away; to see it again, choose <b>Crop and read again&hellip;</b> in the settings menu and there, while pages are being read, <b>See progress</b>.
While pages are being read you can choose more: they are added to those waiting, so there is no need to stop it first.</p>

<a name='analysis'></a><h2>Explore the text</h2>
<table>
<tr><td><b>Search</b></td><td>Find a name, number or word in the text (Ctrl+F). <i>Similar spellings</i> also finds words read with
small mistakes or that sound alike (Smith / Smyth). <i>All pieces</i> searches everything in the save folder.
Your notes, tags, pin notes and item titles are searched too: a blue label (<b>In your note</b>, <b>Your tag</b>) shows when the
words are yours and not on the page.
<i>Also search by meaning</i>, under <b>More options</b>, uses the names and dates found on the pages, so you need not think of every way of writing something:
<b>Apulia</b> also finds Bari, <b>March 1945</b> also finds 12.3.45, <b>Leghorn</b> also finds Livorno. The two sliders widen it:
with <i>Places</i> at Region, <b>Bari</b> finds everywhere in Apulia; with <i>Dates</i> at <i>within a month</i>, <b>12 March 1945</b> finds
9 February to 12 April.</td></tr>
<tr><td><b>Search</b>: dates</td><td>With no word typed, Search lists every date written on the pages, in date order. Beside the box, change <b>Any date</b> to a year, or
<i>On</i>, <i>Before</i>, <i>On or before</i>, <i>After</i>, <i>On or after</i>, <i>Between</i> or <i>Around</i>, and type a day, a month or a year (6 June 1944,
6/6/44, June 1944, 1944). Type a word as well to find it only on pages with a date in that time.
A month or year counts as all of it, <i>Between</i> includes both ends, and either end can be left empty. A page that says only
&ldquo;June 1944&rdquo; may or may not be before 6 June: tick <b>Include uncertain</b> to count those too.
Day before month. A date without a year (12 Mar) is counted
only where the page gives exactly one year elsewhere, and is marked as assumed; so a date missing here may still be in the diary. Read errors happen, so check against the photo.</td></tr>
<tr><td><b>Matches</b></td><td>Every word-list match, shown in the sentence it was found in, with a picture of the page. Press <b>All terms</b> to tick just
the ones you want to see.</td></tr>
<tr><td><b>Full text</b></td><td>All the text of the piece, page by page. <i>Save as text file</i> writes it to one file.</td></tr>
<tr><td><b>Entities</b></td><td>The people, places, organisations and dates found on the pages, with their different spellings put
together, and your tags. Click one to see every mention.</td></tr>
<tr><td><b>Network</b></td><td>Which names join which documents, as a picture.</td></tr>
<tr><td><b>Translation</b></td><td>A page's text beside its English translation.</td></tr>
<tr><td><b>Findings</b></td><td>What you have found out: a write-up and a table of findings for each person, place, period or anything else. See
<a href='#findings'>Findings</a>.</td></tr>
</table>
<p>Every page in these lists has <b>Copy text</b>, <b>Tag&hellip;</b>, <b>Cite</b> and <b>Add to findings&hellip;</b> under it.</p>
<p>Click a page picture or name to open it big, with its text beside it. Use <b>Previous</b> / <b>Next</b> (or &larr; &rarr;) to move
through the list, and <b>Open in Check photos</b> to fix it.</p>

<h3>Entities</h3>
<p>Names are looked for in the background when nothing is waiting to be read, about a second a page. A small language model finds
them, helped by ranks (<i>Lt. Col. Smith</i>), unit numbers and your word list, and places are looked up in a list of the world's
towns. For this, press <b>Download</b> at the top of the tab once (about 130 MB); it all runs on this computer. Without it, only
ranks, unit numbers and your word list are used.</p>
<p>It works from text that is often misread, so <b>names are missed, and some are wrong</b>. Use it to find pages, then check the
photo. <b>Right-click a name</b> to say it is really a place (or person, or organisation), or is not a name at all.</p>
<p><b>Combining.</b> When two or more names are the same thing under different spellings, or different words, select them (hold Ctrl to choose several)
and press <b>Combine&hellip;</b>, then choose what to call them. With one selected, you choose or type what it is the same as. They then
count as one in Entities, Network and searching by meaning, also on pages you add later. If just one word is different
(<i>Laibach Garrison</i>, <i>Ljubljana Garrison</i>), you can tick a box to treat that word as the other in every name too.</p>
<p><b>Your tags</b> are listed as a kind of their own, on every page you gave them to, read or not. A tag stays separate from a name found on
the pages, even with the same spelling, until you combine them: combine the tag <i>Tito</i> with the person <i>Tito</i>, and the pages you
tagged count as mentions. The tag on the page is not changed.</p>
<p><b>Corrections&hellip;</b> lists what you have changed, and any of it can be taken back. You can also add words that mean the same there. This changes names, not the text of the pages; to change that, see
<a href='#correct'>Correcting the text</a>.</p>
<p>The deep read makes up names and dates where it cannot read a page. Names that only it has seen are left out unless you tick
<b>Include deep-read only</b>.</p>
<h3>Network</h3>
<p>White pages are documents. Each kind of name has its own colour and shape: people are circles, places diamonds, organisations
squares, dates triangles, your tags luggage labels. All your tags are shown, then the names mentioned most. A <b>bigger</b> shape is mentioned more often, and a <b>thicker</b> line means more mentions in that
document. Click a shape to see what it joins and every mention of it. Scroll to zoom, drag to move.</p>
<ul>
<li><b>Places</b> and <b>Dates</b> sliders: how near two must be to count as the same. At <i>Region</i>, Bari and Brindisi are
both Apulia; at <i>Wider region</i>, both are Southern Europe. Today's borders are used, so Split is in Croatia, and meets
Yugoslavia at <i>Wider region</i>. Dates go from <i>same day</i>
to within a week, a month, 3 months and a year. This is the time between them, not the calendar: at <i>within a month</i>, 20 December
1944 and 5 January 1945 go together, and no group covers more than a month. The dates it covers are its name.</li>
<li><b>By</b>: what counts as one document: pieces, the items you marked in Check photos, or single pages.</li>
<li><b>Joined to each other</b>: a thicker line means more pages with both names on them.</li>
<li><b>Only names in 2 or more documents</b>: untick it to see names that join nothing. Your tags always show, even in one document.</li>
</ul>
<h3>Translation</h3>
<p>Translate a page where you read it, in the <b>Translation</b> tab beside its text in Check photos, or here with the two languages side by side. In Settings, Entities and
translation, you can have French and German pages translated <b>by themselves</b>, in the background, once they have been read and deep read.</p>
<p>French and German are translated <b>on this computer</b>, after one download (about 225 MB). For other languages, add a <b>DeepL</b>
key in Settings, Entities and translation, More options. DeepL is a website with a free allowance: when you press <b>Send to DeepL</b>, <b>the
text of that page is sent to them</b>, and with a free key they may keep it. Nothing is sent unless you press that button, and photos never are.
Misread words give odd translations, so check anything you rely on. If you then correct the page's text, the sentences you did not touch keep their translation; the others
say <i>changed since</i>, and translating again does (or sends) only those.</p>

<a name='findings'></a><h2>Findings</h2>
<p>The last tab of Explore the text is for what you find out, from these pages or from anywhere else. <b>Find in findings</b> looks through all of it. Each <b>subject</b> is a person, place, organisation,
period, tag or anything you like. Press <b>New subject</b>, or right-click a name in Entities and choose <b>Write up findings on this</b>.</p>
<ul>
<li><b>Write-up:</b> what you know, in your own words. Click it to edit; you can use <a href='#notes'>Markdown</a>. It saves by itself.</li>
<li><b>Findings:</b> a table with the date, what you found, the place, where it is from, and tags. It is in date order. Type dates as you like, also rough ones:
<i>6/6/44</i>, <i>June 1944</i>, <i>c. 1944</i>, <i>early 1944</i>, <i>summer 1944</i>, <i>6 June 1944?</i>, <i>before June 1944</i> or <i>between 6 and 8 June 1944</i>.
The table writes them all the same way; hover over one to see what you typed. One with no year PageTurner can make out goes at the end. Double-click a finding to change it. Click its source to
see the page, or a tag for the other pages and subjects that have it.</li>
<li><b>Not used yet:</b> once the subject is linked to a name found on the pages, or to a tag, this lists the pages that mention it and are not in your findings.
Press <b>Leave out</b> for one that does not matter. Names are found automatically and some are missed, so an empty list does not mean there is nothing more.</li>
</ul>
<p><b>Adding a finding.</b> Press <b>Add to findings</b> beside a page's text, or under a page in any list in Explore the text. Select words in the text first to quote them. The
reference is filled in, and the date if there is one: check it against the photo, which you can still open while the window is there. For a book, or a
file that is not in PageTurner, press <b>Add finding</b> in the tab and type the source.</p>
<p>The <b>&middot;&middot;&middot;</b> button saves the table for Excel, opens the folder with the copies to read, or deletes the subject. A copy (<b>.md</b>) opens
in Word, Obsidian or any text editor. It is replaced when you change something, so make your changes in PageTurner.</p>

<a name='timeline'></a><h2>Timeline and map</h2>
<p>The tab after Findings shows your findings on a map and on a timeline, of all subjects or one. Type the <b>Place</b> of a finding as a town, county, region or country:
<i>Bari</i>, <i>near Foggia</i>, <i>Apulia</i>, <i>Vasto, Italy</i>, <i>between Bari and Foggia</i>, or latitude, longitude. It needs the list of places (17 MB, offered
in the tab), and uses today's borders.</p>
<ul>
<li><b>Map:</b> a town is a dot; a region or country is a dashed circle about as big as it is. A <b>hollow</b> dot is not certain (&ldquo;near&rdquo;, &ldquo;?&rdquo;, &ldquo;between&rdquo;).</li>
<li><b>Timeline:</b> rows for tags, subjects or places. A finding with several tags is in each of their rows, with small dots for the others. A bar covers all the days
its date can mean; it is paler with a dashed edge when rough, and fades out for &ldquo;before&rdquo; and &ldquo;after&rdquo;. Findings without a place are in rows at the bottom.</li>
<li><b>Time:</b> <b>Play</b> shows the findings appearing in order of date. Drag the two handles of the slider to look at one stretch of time only, or drag between
them to move it along. <b>One date at a time</b> shows what was so on each date instead of everything up to it.</li>
<li>A finding without a date is only on the map. Drag to move either one. Zoom with <b>+</b> and <b>&minus;</b>, or by pinching. The wheel zooms the map; on the timeline it
goes down the rows, and zooms with Ctrl or over the dates. <b>Show all</b> shows all the dates and fits everything in again. Click a mark or bar to read the finding,
change it, or open its page.</li>
</ul>

<a name='lists'></a><h2>Word list and file list</h2>
<p>Choose <b>Word list and file list</b> in the settings menu at the top right (or under &middot;&middot;&middot; beside Page text, or with the arrow of the Piece box while
there is no file list). Both are optional.</p>
<ul>
<li><b>Words to look for</b>: type them in, one on each line, and press <b>Save</b>. Every page is checked for them, also the ones you have already.</li>
<li><b>A word list of your own</b> (CSV), for long lists or finer choices: press <b>Save blank lists to fill in</b>, fill in the word list with Excel, choose it with <b>Browse</b>
    and press <b>Save</b>. It is used instead of the words typed in, until you empty its box. <i>Strong</i> terms are {_tag('hit', 'Found')} matches; <i>weaker</i>
    or slightly misspelt ones are {_tag('maybe', 'Maybe')}. Loading a new list re-checks every page at once, without reading them again.</li>
<li><b>File list</b> (Excel): the pieces you plan to photograph, in order. It comes with the blank lists too. They appear in the Piece box with a &#10003; once started.</li>
</ul>

<a name='phonebanner'></a><h2>Phone banner</h2>
<p>The banner can also show on the phone, as a coloured strip just under the camera picture (blue = ready / waiting,
white = taking the photo, green = turn the page, amber / red = look at the computer, with the same countdown). It uses <b>Tasker</b> (version 6.7
or later, for Modern scenes). Set Tasker up once as below, then tick, in Settings, Phone and camera, More options, <i>Show the status
banner on the phone too</i> and restart PageTurner.</p>
<ol>
<li><b>Scene:</b> in Tasker's SCENES tab press +, name it <b>PageTurner</b>, choose <b>Modern (V2)</b> and <b>Simple
    Layout</b>.
  <ul>
  <li>The outer <b>Column</b>: add the styles <b>Background</b> with colour <code>%pt_bg</code>.</li>
  <li>The <b>Text</b>: ID <code>status</code>text <code>%pt_text</code>, color <code>%pt_fg</code>, size about 24, and centred
      and some <b>Padding</b>.</li>
  </ul></li>
<li><b>Task:</b> in the TASKS tab press +, name it <b>PageTurner banner</b>, with just these three actions:
  <ol>
  <li>Scene v2 &rarr; <b>Dismiss Scene v2</b>: Screen ID <code>pageturner</code>, <i>Continue after error</i> on.</li>
  <li>Task &rarr; <b>Stop</b>, with the condition <code>%pt_hide</code> = <code>1</code>.</li>
  <li>Scene v2 &rarr; <b>Show Scene v2</b>, Name <b>PageTurner</b>, Screen ID <code>pageturner</code>,
      Display mode <b>Overlay</b>, X <code>50%</code>, Y <code>75%</code>, width
      <code>100%</code> (a full-width strip three-quarters of the way down, below the camera picture), <i>Blocking overlay</i> off, no show / dismiss animation, Auto dismiss blank,
      <i>Show over everything</i> on, <i>Long click root to dismiss</i> on, <i>Drag off screen</i> off,
      <i>Continue after error</i> on.</li>
  </ol>
  In the task's settings (&#9881;) set <b>Collision Handling</b> to <b>Abort Existing Task</b>, so only the newest
  message is shown.</li>
<li><b>Profile:</b> in the PROFILES tab press +, choose Event &rarr; System &rarr; <b>Intent Received</b>, set Action to
    <code>net.pageturner.STATUS</code>, go back and pick the task <b>PageTurner banner</b>.</li>
<li>If Tasker asks to <b>display over other apps</b>, allow it.</li>
</ol>
<p><b>Keep the strip below the camera picture</b>, over the camera's buttons: PageTurner watches the picture itself, so a
strip over it would look like movement. (PageTurner takes the photos, so the camera's own shutter button isn't needed.)
If the strip lands on the picture, make Y a bigger percentage; if it is off the screen, a smaller one. The strip appears once PageTurner has
found the camera picture and goes when PageTurner closes; to clear one by hand, long-press it.</p>
<p><b>If nothing shows:</b> open Tasker &#8942; &rarr; Monitoring &rarr; <b>Run Log</b>. Each message from PageTurner
should run <i>PageTurner banner</i>; an action marked <i>skipped, condition not met</i> has a condition it shouldn't
(only Stop has one).</p>

<a name='keys'></a><h2>Keys</h2>
<table>
<tr><td colspan='2'>Those for a page or the camera work in Take photos and Check photos, not on Home or in Explore the text.</td></tr>
<tr><td><b>Space</b></td><td>Take a photo now / resume</td></tr>
<tr><td><b>P</b></td><td>Pause or resume</td></tr>
<tr><td><b>R</b></td><td>Retake the selected page (again to cancel)</td></tr>
<tr><td><b>K</b></td><td>Keep the selected page as it is</td></tr>
<tr><td><b>Delete</b></td><td>Discard the selected page (can be undone)</td></tr>
<tr><td><b>N</b></td><td>Go to the next page that needs attention</td></tr>
<tr><td><b>&larr; &rarr;</b></td><td>Previous / next page</td></tr>
<tr><td><b>Ctrl+0</b></td><td>Home</td></tr>
<tr><td><b>Ctrl+1, 2, 3</b></td><td>Take photos, Check photos, Explore the text</td></tr>
<tr><td><b>Ctrl+F</b></td><td>Find in Take photos, Check photos or the big viewer, in this help and in Settings; in Explore the text, search</td></tr>
<tr><td><b>H</b></td><td>Highlight: all / matches / none</td></tr>
<tr><td><b>I</b></td><td>Start an item on this page</td></tr>
<tr><td><b>Ctrl+E</b></td><td>Export PDF</td></tr>
<tr><td><b>Ctrl+S</b>, <b>Esc</b></td><td>While correcting the text: save, or leave it as it was</td></tr>
<tr><td><b>Tab</b></td><td>To the next button or box; a yellow edge shows where you are</td></tr>
<tr><td><b>Ctrl+Shift+C</b></td><td>Copy a citation for the page (or the pages selected in Check photos), like <b>Cite</b> under a page in Explore the text, e.g. &ldquo;TNA, ABC 12/345,
War Diary, images 4&ndash;6&rdquo;. Type the reference with its slash (WO 170/692) once, or load a file list, so
it is quoted properly. The numbers are PageTurner's image numbers, not folio numbers on the documents. Set the
archive name and layout in Settings.</td></tr>
<tr><td><b>F1</b></td><td>This help</td></tr>
</table>

<a name='touch'></a><h2>Tablets and touch screens</h2>
<p><b>Swipe</b> up or down anywhere on a list, the page text, Settings or this help to scroll it.</p>
<ul>
<li><b>Press and hold</b> any button or tag for a second to see what it does. Holding shows the help without pressing the button.</li>
<li><b>Tap the &#9432; signs</b> next to panel titles for more help.</li>
<li>In the big page viewer, pinch or use the zoom buttons of your device; drag to move around.</li>
</ul>

<a name='files'></a><h2>Where things are saved</h2>
<p>In the save folder (set in Settings, Saving), one folder per piece:</p>
<table>
<tr><td><b>PIECE_0001.jpg</b></td><td>the flattened, cropped page</td></tr>
<tr><td><b>PIECE_0003_1.jpg</b>, <b>PIECE_0003_2.jpg</b></td><td>the two pages of a photo that was <a href='#two'>split</a> after it was taken</td></tr>
<tr><td><b>_originals</b></td><td>the photos as taken, so a crop can always be redone</td></tr>
<tr><td><b>_waiting</b></td><td>notes of photos that are still only on the phone</td></tr>
<tr><td><b>_replaced</b></td><td>the original photos of pages you have taken again</td></tr>
<tr><td><b>_redetect_undo</b></td><td>only while PageTurner is open: pages as they were before the last <i>Crop and read again</i>, to undo it with</td></tr>
<tr><td><b>_export</b></td><td>the PDF and its summary</td></tr>
<tr><td><b>_ocr</b>, <b>ocr_pages.csv</b>, <b>matches.csv</b></td><td>the text read from each page, and every word-list match (open in Excel)</td></tr>
<tr><td><b>_deep</b></td><td>the deep read of each page's hard parts (matches.csv marks its finds "deep read")</td></tr>
<tr><td><b>_names</b></td><td>the names found on each page, and your corrections to them (corrections are also copied to the backup)</td></tr>
<tr><td><b>_translations</b></td><td>the translations you have made</td></tr>
<tr><td><b>capture_log.csv</b></td><td>a line for every photo taken</td></tr>
<tr><td><b>_findings</b></td><td>your findings, one file for each subject, and a copy of each to read in any program (<b>.md</b>). The files, not the copies, are also in the backup.
<b>_earlier</b> inside it has each as it was before the last 10 days you changed it, and <b>_deleted</b> the subjects you deleted</td></tr>
<tr><td><b>_notes</b>, <b>notes.csv</b></td><td>your notes, tags, pins, items and corrections to the text (also copied to the backup). <b>_earlier</b> inside it has the file as it was before each of the last 10 days you changed it</td></tr>
</table>
<p>In the lists that open in Excel, <b>ocr_pages.csv</b> also says which terms only the deep read found, and how many lines you have corrected.</p>

<a name='limits'></a><h2>What to be careful about</h2>
<p>PageTurner helps you find things. It does not replace looking at the photo, and <b>finding nothing does not mean nothing is there</b>.
Check the photo before you quote, cite or rule anything out.</p>
<table>
<tr><td><b>Reading the text</b></td><td>The fast reader is good with clear print and typing, and poor with handwriting, faint carbon copies, stains and
tables. <a href='#models'>Better models</a> exist. <i>% read</i> says how sure the reader was, not how much is right: it can be sure and wrong, above all with numbers and names.</td></tr>
<tr><td><b>Deep read</b></td><td>Better with handwriting, but it guesses. It can write fluent words, names and dates that are not on the page. Most of that is
noticed and left out, not all of it; and now and then a line that was right is left out too. It is stopped
when it starts repeating itself, so its text of a hard area can end early.</td></tr>
<tr><td><b>Matches and search</b></td><td>They look in the text that was read, so a misread name can be missed. <i>Maybe</i> and <i>Fuzzy</i> find
more, with more false finds.</td></tr>
<tr><td><b>Photo checks and cropping</b></td><td>Page edges, blur, glare, hands and pages not turned are judged by rules of thumb. Paper much like
the desk, thin or torn paper, folds and dark margins can be cropped wrongly. Forms that look alike can be taken for the same page.
A green page can still have a fault. The whole photo is always kept.</td></tr>
<tr><td><b>Two pages in one photo</b></td><td>Only noticed when there is print on both pages, so some are missed.</td></tr>
<tr><td><b>Entities</b></td><td>Some names are missed, some are wrong, and two people with the same name are put together. Unusual spellings may stay apart until you
combine them.</td></tr>
<tr><td><b>Places</b></td><td>Only towns and villages of about 500 people or more are known, not farms, hills, rivers or map references. Where several
places share a name, a big one, or one in the country these documents mention most, is chosen. Areas are <b>today's</b>
boundaries, not those of the time. County, Region and so on are those areas, not distances: two villages a mile apart across a
border are only together at a wider setting. Some countries have no counties in the list, so the next size up is used.</td></tr>
<tr><td><b>Dates</b></td><td>Read as day before month. A date without a year is given the page's only year. Misread figures give wrong dates.</td></tr>
<tr><td><b>Translation</b></td><td>For getting the gist, not for quoting. It is done a sentence at a time by a small model, and misread words
are translated as they stand. The language is guessed from common words, so short pages may not be recognised.</td></tr>
<tr><td><b>Covers</b></td><td>&ldquo;Looks like a cover&rdquo; is only a suggestion.</td></tr>
<tr><td><b>Citations</b></td><td>The numbers are PageTurner's image numbers, not the archive's folio numbers. Check the layout your archive asks for.</td></tr>
</table>

<a name='leaving'></a><h2>Before you leave</h2>
<p><b>I've finished</b>, on the Take photos screen, checks your work while you can still photograph pages again. Every
page, original photo, note, correction and translation of <b>every piece</b> is compared, byte for byte, with the backup copy. It also lists photos
of any piece that are still only on the phone. It names the red and amber pages of every piece: press one to go to it. It also says if files are missing from the computer, if pages have not been read yet, and if there are gaps in the
page numbers of the open piece.
<b>Copy to the backup</b> copies what is missing or different; a backup copy that differs is renamed and kept, never
overwritten.</p>

<a name='trouble'></a><h2>If something goes wrong</h2>
<table>
<tr><td><b>Phone not connected</b></td><td>Check the cable, unlock the phone, and tap <i>Allow</i> on the USB debugging question.
The Take photos screen shows whether it is connected; press the big button there to check again.</td></tr>
<tr><td><b>No photos in Auto</b></td><td>Hold the page still until the outline is green. If the live line says the page is cut off,
the camera waits for the whole page &mdash; move the page or the phone. Or press Space to take one anyway.</td></tr>
<tr><td><b>It paused by itself</b></td><td>Either a page needs you (it says which), or the camera took no photo three times in a row. Then check that the camera app
is open, unlocked and in front, and press Resume.</td></tr>
<tr><td><b>&ldquo;capture_log.csv cannot be written to&rdquo;</b></td><td>It is open in Excel. Pages are saved as usual; close it and the log catches up.</td></tr>
<tr><td><b>Pages flagged as cut off but fine</b></td><td>Press <b>Keep</b>. If it happens a lot, leave a little more space round
the page.</td></tr>
<tr><td><b>Text reading stopped</b></td><td>The activity list says so. It restarts by itself; if it keeps failing, restart PageTurner &mdash;
unread pages are read then.</td></tr>
<tr><td><b>Low % read</b></td><td>Look at the red outlines: blurry, in shadow or very faint writing reads badly. More even light
and holding still help; handwriting is often hard to read whatever you do. For faint or stained pages, try
<b>Image</b> in Check photos.</td></tr>
<tr><td><b>The text is wrong</b></td><td><a href='#correct'>Correct it</a>.</td></tr>
<tr><td><b>&ldquo;Something went wrong&rdquo;</b></td><td>PageTurner carries on where it can. What happened is written in a log: <b>Show the log of errors</b>, at the bottom of this window
(<i>pageturner.log</i> in <code>%LOCALAPPDATA%\\PageTurner</code>). It holds error messages and file names, not the text of your pages, and is not sent
anywhere. If you report a problem, the last lines of it help most.</td></tr>
<tr><td><b>Page read sideways or upside down</b></td><td>The reader turns pages it finds sideways or upside down by itself.
If it gets one wrong, press <b>Rotate</b> until the page is the right way up; it is read again that way.</td></tr>
</table>
<p style='color:{muted}'>Hover over (or press and hold) any button, and the &#9432; signs, for help on that part of the screen.</p>
"""
