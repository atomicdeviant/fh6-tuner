"""Bounded, read-only traversal of FH6's upgrade menus."""
from copy import deepcopy
import time

from .screen_reader import clean
from .car_identity import same_screen_car
from .windows_control import ControlError
from .game_data import reference


class BuildCapture:
    def __init__(self, observe, press, guard, stop, save_part, progress):
        self.observe, self.press, self.guard, self.stop = observe, press, guard, stop
        self.save_part, self.progress = save_part, progress
        self.car = None
        self.steps = 0
        self.result = {"complete": False, "parts": [], "unknown": [], "stats": {}, "menus": []}
        self.conflicts = set()

    def check(self):
        if self.stop.is_set(): raise ControlError("Stopped by you.")
        self.guard()

    def read(self):
        previous = None
        error = None
        attempts = []
        for _ in range(16):
            self.check()
            try:
                page = self.observe()
            except ControlError as exc:
                error = exc
                attempts.append({"error": str(exc)})
                previous = None
                if self.stop.wait(.15): self.check()
                continue
            keys = ("kind", "heading", "caption", "installed", "stats", "stats_mode", "selection", "empty_basket")
            attempts.append({k: page[k] for k in (*keys, "car_name", "pi", "width", "height")})
            expected = self.car or previous
            if expected is not None and not same_screen_car(expected, page):
                self.result['read_diagnostics'] = attempts
                self.result['expected_car'] = {k: expected[k] for k in ('car_name', 'pi', 'width', 'height')}
                raise ControlError("The car or game layout changed during build recording.")
            if previous and all(previous[k] == page[k] for k in keys):
                if self.car is None:
                    self.car = {k: page[k] for k in ('car_name', 'pi', 'width', 'height')}
                return page
            previous = page
        self.result["read_diagnostics"] = attempts
        raise ControlError(str(error) if error else "The upgrade screen did not settle. Record again.")

    def key(self, key):
        self.check()
        self.steps += 1
        if self.steps > 700: raise ControlError("Build scan reached its navigation limit. The partial recording was kept.")
        self.press(key)
        if key in ("enter", "escape") and self.stop.wait(.4): self.check()

    def enter(self, page):
        if page["kind"] not in ("menu", "hub"):
            raise ControlError("Recording cannot install a part.")
        if page["kind"] == "hub" and clean(page["caption"]) not in ("custom upgrade", "custom tuning"):
            raise ControlError("Recording only opens Custom Upgrade or Custom Tuning.")
        self.key("enter")
        return self.read()

    def move(self, page, direction):
        # Retry a dropped menu key, but never repeat Enter or Escape blindly.
        for _ in range(3):
            self.key(direction)
            next_page = self.read()
            if (next_page["heading"], next_page["kind"]) != (page["heading"], page["kind"]):
                raise ControlError("The upgrade menu changed unexpectedly.")
            if next_page["caption"] != page["caption"]: return next_page
        return next_page

    def first(self, page):
        visited = {page["caption"]}
        for _ in range(40):
            previous, page = page, self.move(page, "left")
            if page["caption"] == previous["caption"] or page["caption"] in visited: return page
            visited.add(page["caption"])
        raise ControlError("This upgrade menu has too many entries to verify.")

    def walk(self, page, path=()):
        if len(path) > 4 or len(self.result["parts"]) > 128:
            raise ControlError("This build exceeds the current scanner's coverage. Partial results were kept.")
        if page["kind"] == "part":
            if not page["installed"]:
                self.result["unknown"].append({"category": " / ".join(path), "reason": "Installed selection not verified"})
                return page
            # Y only changes the displayed statistics, and is never Install.
            if not page["stats_mode"] and "power" not in self.result["stats"]:
                self.key("toggle")
                toggled = self.read()
                if not toggled["installed"] or toggled["caption"] != page["caption"]:
                    raise ControlError("The installed part changed while reading its statistics.")
                page = toggled
            item = {"category": " / ".join(path), "name": page["caption"], "verified": True,
                    "image": self.save_part(page, len(self.result["parts"]))}
            type_id = reference.upgrade_type(path[-1]) if path else None
            if type_id is not None:
                item['game_upgrade_type_id'] = type_id
            name_ids=reference.part_name_ids(page['caption'])
            if name_ids:
                item['game_upgrade_name_ids']=name_ids
            self.result["parts"].append(item)
            for key, value in page["stats"].items():
                if key in self.conflicts: continue
                if key in self.result["stats"] and self.result["stats"][key] != value:
                    self.conflicts.add(key)
                    self.result["stats"].pop(key)
                else: self.result["stats"][key] = value
            self.progress(self.result, item["category"])
            return page
        if page["kind"] != "menu": raise ControlError("Expected an upgrade category.")
        page = self.first(page)
        visited = []
        for _ in range(40):
            if page["caption"] in visited: break
            visited.append(page["caption"])
            self.progress(self.result, " / ".join((*path, page["caption"])))
            child = self.enter(page)
            # Some bold headings OCR poorly (Twin -> Wiin). The independent
            # selected part caption can corroborate the exact category words.
            category = clean(page["caption"])
            # A recognized preview is safe to leave unread. Its caption can
            # identify the category even when the heading names the parent menu.
            corroborated = child["kind"] == "part" and category in clean(child["caption"])
            # FH6's separate front/rear stock-rim views retain the parent
            # heading and omit the axle from the installed part's caption.
            if (child["kind"] == "part" and category in ("front rim style", "rear rim style")
                    and clean(page["heading"]) == clean(child["heading"]) == "tires and rims"
                    and clean(child["caption"]) == "stock rim style"):
                corroborated = True
            if clean(child["heading"]) != category and not corroborated:
                raise ControlError("FH6 opened a different upgrade category. No part was selected.")
            self.walk(child, (*path, page["caption"]))
            self.key("escape")
            returned = self.read()
            if (returned["kind"], returned["heading"], returned["caption"]) != ("menu", page["heading"], page["caption"]):
                raise ControlError("Could not verify the return to the upgrade category.")
            page = self.move(returned, "right")
            if page["caption"] in visited: break
        else: raise ControlError("The category scan exceeded its limit. Partial results were kept.")
        self.result["menus"].append({"name": " / ".join(path) or page["heading"], "categories": visited})
        # Escape returns to the parent category regardless of the child tile.
        # Do not traverse the completed menu a second time just to reposition it.
        return page

    def scan(self, identity=None, resolve_identity=None):
        start = self.read()
        if start["kind"] == "hub" and clean(start["caption"]) == "custom upgrade": start = self.enter(start)
        if start["kind"] != "menu" or clean(start["heading"]) != "upgrade shop":
            raise ControlError("Open the main Custom Upgrade grid to record your installed parts.")
        if resolve_identity:
            identity = resolve_identity(start, identity)
        self.result.update(car_name=start["car_name"], pi=start["pi"], identity=identity, scanned_at=time.time())
        if identity and start["pi"] != identity[2]:
            raise ControlError("Screenshot PI does not match telemetry. Briefly drive, then record again.")
        self.walk(start)
        self.result["complete"] = True
        self.result["scanned_at"] = time.time()
        return deepcopy(self.result)

    def open_tuning(self):
        self.key("escape")
        hub = self.read()
        if hub["kind"] != "hub": raise ControlError("Parts saved. Open Custom Tuning and press Record to capture settings.")
        for _ in range(9):
            if clean(hub["caption"]) == "custom tuning":
                # The tuning reader verifies the next screen before any keys.
                self.key("enter")
                return
            hub = self.move(hub, "down")
        raise ControlError("Parts saved. Open Custom Tuning and press Record to capture settings.")
