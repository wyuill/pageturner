# PageTurner

PageTurner is a free Windows app for photographing archive documents and books with an Android phone. You turn the
pages; it takes the photos, checks them, reads the text and tells you which pages mention what you are looking for.

![The Take photos screen, with the page just taken and a banner saying what to do next](assets/guide/app-2-follow.png)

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
Once a day it asks GitHub whether there is a newer version. You can turn that off in Settings.

![The Check photos screen, with words from your word list marked on the page](assets/guide/app-3-review.png)

![The Explore the text screen, searching for a name across the pages](assets/guide/app-5-search.png)

Reading is not perfect, especially with handwriting. **Finding nothing does not mean nothing is there**, so check the
photo before you quote or rule anything out.

## What you need

- A Windows 10 or 11 computer
- An Android phone and its USB cable
- A stand that holds the phone level above the table

## Installing

You only do this once.

1. **Download PageTurner.** On the [download page](https://github.com/wyuill/pageturner/releases/latest), choose the file
   ending in `-windows.zip`.
2. **Unzip it.** Right-click the file, choose **Extract All**, and put the folder somewhere you will keep it.
3. **Start it.** Open the folder and double-click **PageTurner**. Windows may say that it protected your PC, because the
   program is not signed: choose **More info**, then **Run anyway**. To find it easily next time, right-click its icon in
   the taskbar and pin it.
4. **Connect the phone.** Choose **Take photos**, and follow the steps where the camera's picture will be. The first time you
   download a small program from Google that lets PageTurner talk to the phone.
5. **Prepare the phone.** In its Settings, open *About phone* and tap *Build number* seven times. Then, under
   *System → Developer options*, turn on **USB debugging**. (The names differ a little between phones.) When you plug it
   into the computer, allow the connection on the phone.

PageTurner says so on its Home screen when there is a new version. Download and unzip it in the same way. Your photos and settings are kept.

### If Windows won't let you run it

Right-click the zip file you downloaded, choose **Properties**, tick **Unblock** and press **OK**. Then extract it again. If
that doesn't help, you can [install it from the source](TECHNICAL.md#installing-from-the-source) instead: you paste four
commands, and there is no program for Windows to block.

## Your first pages

1. Plug in the phone, unlock it and open the camera app.
2. Start **PageTurner**.
3. Press **Take photos**, type a reference for what you are photographing (for example `ABC 12/345`) and press **Next**.
4. Press **Start capturing**. Turn a page, hold still, and turn again when the banner turns green.
5. Press **I've finished**. It checks that every photo is saved and tells you which pages to take again, and it can make a PDF.

One tip makes the most difference: slide a plain sheet of another colour under the page you are photographing.

<img src="assets/guide/2-paper-under.svg" alt="A plain sheet slid between the page and the ones below" width="480">

## More help

- [User guide](GUIDE.md): every screen in pictures, how to take good photos, and what to be careful about
- **F1** in the app: the full help
- [Technical notes](TECHNICAL.md): for developers, with credits for the fonts, models and map data
- [MIT licence](LICENSE)
