# PageTurner

PageTurner is a free Windows app for photographing archive documents and books with an Android phone. You turn the
pages; it takes the photos, checks them, reads the text and tells you which pages mention what you are looking for.

![The Capture screen, with the page just taken and a banner saying what to do next](assets/guide/app-2-follow.png)

## Why

Time in an archive reading room is short. It is easy to come home with hundreds of photos, only to find that some are
blurred or cut off, a page is missing, and the one name you need is somewhere among them. PageTurner is meant to stop
that:

- **Faster.** It takes the photo when a new page is still, so your hands stay on the documents.
- **Safer.** It warns you about a bad page while it is still in front of you, and checks before you leave that
  everything is saved.
- **Easier to use afterwards.** You get a clean PDF, text you can search, and a place to note what you find, with a
  timeline and map.

It runs on your own computer. No pages or text are sent anywhere, unless you set up DeepL translation and ask for it.

![The Review screen, with words from your word list marked on the page](assets/guide/app-3-review.png)

![The Analysis screen, searching for a name across the pages](assets/guide/app-5-search.png)

Reading is not perfect, especially with handwriting. **Finding nothing does not mean nothing is there**, so check the
photo before you quote or rule anything out.

## What you need

- A Windows 10 or 11 computer
- An Android phone and its USB cable
- A stand that holds the phone level above the table

## Installing

This takes a few steps, but you only do them once.

1. **Install Python.** From [python.org](https://www.python.org/downloads/windows/), download the *Windows installer
   (64-bit)* for Python 3.13 and run it, keeping the suggested choices.
2. **Get PageTurner.** On [its GitHub page](https://github.com/wyuill/pageturner), press the green **Code** button, then
   **Download ZIP**. Right-click the downloaded file, choose **Extract All**, and put the folder somewhere you will
   keep it.
3. **Set it up.** Open that folder until you can see `app.py`. Click the address bar at the top of the window, type
   `cmd` and press Enter. In the black window, paste these lines one at a time, pressing Enter after each and waiting
   for it to finish:

   ```bat
   py -3.13 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   .venv\Scripts\python tools\make_shortcut.py
   ```

4. **Get the phone tool.** Download [Android platform tools](https://developer.android.com/tools/releases/platform-tools)
   for Windows and **Extract All** in your Downloads folder. PageTurner finds it there.
5. **Prepare the phone.** In Settings, open *About phone* and tap *Build number* seven times. Then, under
   *System → Developer options*, turn on **USB debugging**. (The names differ a little between phones.) When you plug it
   into the computer, allow the connection on the phone.

## Your first pages

1. Plug in the phone, unlock it and open the camera app.
2. Double-click the **PageTurner** icon on the desktop.
3. Type a reference for what you are photographing (for example `ABC 12/345`) and press Enter.
4. Press **Start capturing**. Turn a page, hold still, and turn again when the banner turns green.
5. When you have finished, press **Export PDF**.

One tip makes the most difference: slide a plain sheet of another colour under the page you are photographing.

<img src="assets/guide/2-paper-under.svg" alt="A plain sheet slid between the page and the ones below" width="480">

## More help

- [User guide](GUIDE.md): every screen in pictures, how to take good photos, and what to be careful about
- **F1** in the app: the full help
- [Technical notes](TECHNICAL.md): for developers, with credits for the fonts, models and map data
- [MIT licence](LICENSE)
