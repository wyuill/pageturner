"""The controller's part for fetching what is not there from the start: language models, the deep reader and the graphics chip's files."""
import datetime
import threading

from pageturner import deep_install
from pageturner import deep_read
from pageturner import language_models
from pageturner import phone_tool
from pageturner import sheets
from pageturner import updates
from pageturner.settings import VERSION, save_cfg


class Downloads:
    """Mixed into Controller."""

    def update(self):
        """The newer version that there is, or "" """
        found = self.cfg.get("update_found", "")
        wanted = self.cfg.get("look_for_updates", True) and found != self.cfg.get("update_skipped")
        return found if wanted and updates.newer(found, VERSION) else ""

    def look_for_update(self):
        """Ask whether there is a newer version, once a day. Without the internet nothing is said, and it is asked again next time."""
        today = datetime.date.today().isoformat()
        if self.demo or not self.cfg.get("look_for_updates", True) or self.cfg.get("update_looked") == today:
            return

        def go():
            try:
                found = updates.latest()
            except (OSError, ValueError):
                return

            def heard():
                self.cfg.update(update_looked=today, update_found=found)
                save_cfg(self.cfg)
                self.update_found.emit()
            self.ev.put({"type": "call", "fn": heard})
        threading.Thread(target=go, daemon=True).start()

    def install_models(self, parts):
        """Download language models in the background."""
        if self.installing:
            return
        self.installing = True

        def go():
            error = ""
            try:
                language_models.install(self.cfg, parts, lambda text, done, total: self.ev.put(
                    {"type": "busy", "text": text, "done": done, "total": total}))
            except Exception as e:
                error = str(e)

            def finished():
                self.installing = False
                self.busy.emit("", 0, 0)
                if "sheets" in parts:
                    self.cfg["crop_sheet"] = sheets.installed(self.cfg)
                    save_cfg(self.cfg)
                    done = "New pages will be cropped to the one sheet with the writing on it."
                else:
                    done = "Language models installed."
                self._log(f"The download did not finish: {error}" if error else done, "check" if error else "ok", stay=bool(error))
                self.names.reload_tools()
                self.models_changed.emit(error)
            self.ev.put({"type": "call", "fn": finished})
        threading.Thread(target=go, daemon=True).start()

    def install_deep(self, model=None):
        """Download the deep reader in the background, with the model chosen in Settings unless another is named. If it is cut short, it carries on from there the next time."""
        if self.installing:
            self._log("Another download is still going on. Try again when it has finished.", "check")
            return
        self.installing = True
        model = model or deep_read.chosen_model(self.cfg)
        name = deep_read.MODELS[model]["name"]
        self._log(f"Downloading the deep reader {name} ({deep_read.MODELS[model]['mb'] / 1000:.1f} GB). You can go on working. If you close PageTurner, start it again from "
                  "Settings: it carries on where it stopped.")

        def go():
            error = ""
            try:
                deep_install.install(self.cfg, lambda text, done, total: self._stop_download() or self.ev.put(
                    {"type": "busy", "text": text, "done": done, "total": total}), model)
            except Exception as e:
                error = str(e) or type(e).__name__

            def finished():
                self.installing, self._deep_found_at, self._deep_there = False, 0.0, False
                self.busy.emit("", 0, 0)
                self._log(f"{name} is not installed yet: {error}" if error else f"{name} is installed. " + (
                    "Pages are deep read with it from now on, when the fast reader has nothing to do." if deep_read.chosen_model(self.cfg) == model else
                    "Choose it in Settings, Reading the text, to use it."), "check" if error else "ok")
                self.models_changed.emit(error)
                if not error:
                    self.deep_backlog()
                if self.cfg.get("deep_read_graphics") and not deep_read.graphics_server(self.cfg):
                    self.install_graphics()                  # chosen at the same time: one download after the other
            self.ev.put({"type": "call", "fn": finished})
        threading.Thread(target=go, daemon=True).start()

    def install_phone_tool(self):
        """Download adb from Google in the background, then look for the phone."""
        if self.installing:
            self._log("Another download is still going on. Try again when it has finished.", "check")
            return
        self.installing = True

        def go():
            error = ""
            try:
                phone_tool.install(lambda text, done, total: self._stop_download() or self.ev.put({"type": "busy", "text": text, "done": done, "total": total}))
            except Exception as e:
                error = str(e) or type(e).__name__

            def finished():
                self.installing = False
                self.busy.emit("", 0, 0)
                self._log(f"The phone tool is not installed yet: {error}" if error else "The phone tool is installed. Now connect the phone.", "check" if error else "ok")
            self.ev.put({"type": "call", "fn": finished})
            if not error:
                self.eng.preflight()
        threading.Thread(target=go, daemon=True).start()

    def _stop_download(self):
        if self._stopping:
            raise OSError("PageTurner was closed")

    def install_graphics(self):
        """Download what the deep read needs to use the graphics chip, in the background; the option goes off again if it cannot."""
        if self.installing:
            self._log("Another download is still going on. Turn the graphics chip on again when it has finished.", "check")
            self.cfg["deep_read_graphics"] = False
            return
        self.installing = True

        def go():
            error = ""
            try:
                language_models.install_graphics(self.cfg, lambda text, done, total: self.ev.put(
                    {"type": "busy", "text": text, "done": done, "total": total}))
            except Exception as e:
                error = str(e) or type(e).__name__

            def finished():
                self.installing = False
                self.busy.emit("", 0, 0)
                if error:
                    self.cfg["deep_read_graphics"] = False
                    save_cfg(self.cfg)
                self._log(f"The deep read cannot use the graphics chip: {error}. It goes on using the processor." if error else
                          "The deep read will use the graphics chip from the next page.", "check" if error else "ok")
            self.ev.put({"type": "call", "fn": finished})
        threading.Thread(target=go, daemon=True).start()
