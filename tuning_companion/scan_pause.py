"""Retain screenshot operations when Windows focus changes.

Only typed pre-input focus or modifier failures are retryable. Interrupted slider bursts
must return to readback. No worker survives a helper restart.
"""
from .windows_control import FocusLost, ModifierHeld, RecheckAfterPause


class ScanPauseGame:
    def __init__(self, game, controller):
        self.raw = game
        self.controller = controller

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def call(self, action):
        while True:
            try:
                return action()
            except (FocusLost, ModifierHeld) as exc:
                if self.controller._checking_resume:
                    raise
                self.controller._wait_for_continue(self.raw, reason=exc)

    def wait_modifiers(self, stop):
        return self.call(lambda: self.raw.wait_modifiers(stop))

    def guard(self, expected):
        return self.call(lambda: self.raw.guard(self.controller.window if expected is not None else expected))

    def capture(self, path, expected=None):
        return self.call(lambda: self.raw.capture(path, self.controller.window if expected is not None else expected))

    def observe(self):
        # Fixture adapters expose parsed pages; WindowsGame uses capture/OCR.
        page = self.call(self.raw.observe)
        self.controller._remember_surface('tune', page)
        return page

    def key(self, key, expected=None, stop=None):
        def send():
            if key in ('left', 'right') and self.controller._resume_read_required:
                raise RecheckAfterPause('Read the interrupted slider before continuing.')
            return self.raw.key(key, self.controller.window if expected is not None else expected, stop or self.controller.stop_event)
        result = self.call(send)
        # Navigation already happened. Its existing reader verifies the next
        # screen. Never resend a successful Enter/Escape after focus returns.
        self.controller._scan_pending_input = True
        self.controller._pending_keys.append(key)
        return result
