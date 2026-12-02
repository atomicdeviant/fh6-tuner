"""Observed FH6 vinyl-editor workflow, with a fresh screen check at each step."""
import ctypes as C
import json
import re
import threading
import time

from .ocr import WindowsOCR
from .windows_control import WindowsGame, ControlError, INPUT, KEYBDINPUT, MOUSEINPUT


def capacity(required):
    if type(required) is not int or not 1 <= required <= 2048:
        raise ValueError('Automatic preparation supports up to 2,048 layers. Use an existing template for larger designs.')
    return max(8, 1 << (required - 1).bit_length())


def layer_count(text):
    matches = re.findall(r'(?<!\d)(\d{1,4})\s*/\s*3[ ,]?000(?!\d)', text)
    values = {int(n) for n in matches}
    if len(values) != 1 or not 0 <= next(iter(values)) <= 3000:
        raise ControlError('Cannot confidently read the vinyl layer count.')
    return values.pop()


def normalized(text):
    return re.sub(r'[^a-z0-9]', '', text.lower())


def catalog_title(raw, lower_row=False):
    top,bottom = (.56,.60) if lower_row else (.25,.30)
    return ' '.join(w['text'] for line in raw['lines'] for w in line['words']
                    if .20 < w['x']/raw['width'] < .37 and top < w['y']/raw['height'] < bottom)


class VinylGame(WindowsGame):
    def tap(self, key, expected, stop):
        self.guard(expected)
        if stop.is_set():
            raise InterruptedError('Template preparation cancelled. Existing layers remain in the editor.')
        self.wait_modifiers(stop)
        vk = {'enter':13, 'escape':27, 'backspace':8, 'up':38, 'down':40, 'right':39,
              'left':37}.get(key, ord(key.upper()) if len(key) == 1 else 0)
        if not vk:
            raise ValueError('Unsupported vinyl key.')
        scan = self.user.MapVirtualKeyW(vk, 0)
        flags = 8 | (1 if key in ('up','down','left','right') else 0)
        down = INPUT(type=1, ki=KEYBDINPUT(0, scan, flags, 0, 0))
        up = INPUT(type=1, ki=KEYBDINPUT(0, scan, flags | 2, 0, 0))
        if self.user.SendInput(1, C.byref(down), C.sizeof(INPUT)) != 1:
            raise ControlError('Windows rejected the game key.')
        try:
            stop.wait(.045)
        finally:
            self.user.SendInput(1, C.byref(up), C.sizeof(INPUT))

    def click_at(self, x, y, expected, stop):
        self.guard(expected)
        self.wait_modifiers(stop)
        if stop.is_set():
            raise InterruptedError('Template preparation cancelled.')
        if not (0 <= x < expected['width'] and 0 <= y < expected['height']):
            raise ControlError('Vinyl control outside the game window.')
        self.user.SetCursorPos(expected['x'] + int(x), expected['y'] + int(y))
        stop.wait(.15)
        self.guard(expected)
        if stop.is_set():
            raise InterruptedError('Template preparation cancelled.')
        down = INPUT(type=0, mi=MOUSEINPUT(0,0,0,2,0,0))
        up = INPUT(type=0, mi=MOUSEINPUT(0,0,0,4,0,0))
        if self.user.SendInput(1,C.byref(down),C.sizeof(INPUT)) != 1:
            raise ControlError('Windows rejected the game click.')
        try:
            stop.wait(.045)
        finally:
            self.user.SendInput(1,C.byref(up),C.sizeof(INPUT))


class Preparation:
    def __init__(self, job, report, game=None, ocr=None):
        self.job, self.report = job, report
        self.game, self.ocr = game or VinylGame(), ocr or WindowsOCR()
        self.stop = threading.Event()
        self.window = None
        self.raw = None
        self.sequence = 0

    def cancel_check(self):
        if (self.job / 'cancel.request').exists():
            self.stop.set()
            raise InterruptedError('Preparation cancelled. The current template is retained; no artwork was imported.')

    def observe(self):
        self.cancel_check()
        path = self.job / 'prepare-screen.png'
        self.window = self.game.capture(path, self.window)
        if abs(self.window['width'] / self.window['height'] - 16/9) > .025:
            raise ControlError('Template preparation currently requires a 16:9 game window.')
        self.raw = self.ocr.read(path, scale=1)
        self.text = '\n'.join(line['text'] for line in self.raw['lines'])
        (self.job / 'prepare-screen.json').write_text(json.dumps(self.raw), encoding='utf-8')
        self.observed_at = time.monotonic()
        return self.text

    def wait(self, predicate, description, seconds=15):
        deadline = time.monotonic() + seconds
        while True:
            self.observe()
            if predicate():
                return
            if time.monotonic() >= deadline:
                raise ControlError('Stopped waiting for ' + description + '. See prepare-screen.png.')
            self.cancel_check()
            self.stop.wait(.35)

    def has(self, phrase):
        return normalized(phrase) in normalized(self.text)

    def count(self):
        # Restrict the count to the editor footer, not gallery cards or shape numbers.
        lines = []
        for line in self.raw['lines']:
            words = [w for w in line['words'] if w['x']/self.raw['width'] < .16
                     and .77 < w['y']/self.raw['height'] < .86]
            if words:
                lines.append(' '.join(w['text'] for w in words))
        try:
            return layer_count(' '.join(lines))
        except ControlError:
            # Controller hints can merge the counter with Options in full-frame OCR.
            counter = self.ocr.read(self.job/'prepare-screen.png', region=[.06,.79,.07,.045], scale=3)
            text = ' '.join(line['text'] for line in counter['lines'])
            # The narrow slash in this font is sometimes recognized as "1".
            # Only repair an exact, isolated counter, never arbitrary full-screen text.
            match = re.fullmatch(r'\s*(\d{1,4})\s*1\s*3000\s*', text)
            return layer_count(match[1]+'/3000' if match else text)

    def editor(self, count):
        if not self.has('Toggle Background') or not self.has('Select/Unselect Layer') or self.has('Highlight All Layers'):
            return False
        try:
            return self.count() == count
        except ControlError:
            return False

    def fresh(self):
        self.cancel_check()
        if time.monotonic() - self.observed_at > 2:
            raise ControlError('Screen observation expired before input.')
        self.game.guard(self.window)

    def key(self, key):
        self.fresh()
        self.game.tap(key, self.window, self.stop)
        self.stop.wait(.35)

    def point(self, x, y):
        self.fresh()
        self.game.click_at(x*self.window['width']/2560, y*self.window['height']/1440, self.window, self.stop)
        self.stop.wait(.35)

    def label(self, name):
        matches = [line for line in self.raw['lines'] if normalized(line['text']) == normalized(name)]
        if len(matches) != 1 or not matches[0]['words']:
            raise ControlError('Cannot uniquely locate ' + name)
        words = matches[0]['words']
        x = min(w['x'] for w in words)
        y = min(w['y'] for w in words)
        right = max(w['x']+w['w'] for w in words)
        bottom = max(w['y']+w['h'] for w in words)
        self.fresh()
        self.game.click_at((x+right)/2, (y+bottom)/2, self.window, self.stop)
        self.stop.wait(.35)

    def menu(self):
        self.key('enter')
        self.wait(lambda: self.has('Highlight All Layers') and self.has('Delete All Layers') and self.has('Select'), 'layer menu')

    def grow(self, target):
        self.wait(lambda: self.editor(0), 'an empty Create Vinyl Group editor')
        self.key('enter')
        self.wait(lambda: self.has('Create Layer') and self.has('Apply a Vinyl Shape'), 'Create Layer')
        self.label('Apply a Vinyl Shape')
        self.wait(lambda: self.has('Vinyl Select') and self.has('Primitives'), 'primitive picker')
        # Only the observed first primitive page is supported. Both reference glyphs must be present.
        self.require_white(295,430)
        self.require_white(295,649)
        self.point(295,649)
        self.wait(lambda: self.has('Vinyl Select'), 'selected circle')
        self.key('enter')
        self.wait(lambda: self.has('Normal Colors') and self.has('Current'), 'circle color palette')
        self.require_white(130,405)
        self.point(130,405)
        self.wait(lambda: self.has('Move') and self.has('Stamp'), 'circle positioning')
        self.key('enter')
        self.wait(lambda: self.editor(1), 'one circle')
        current = 1
        while current < target:
            self.report('preparing', f'Preparing circles: {current} / {target}', prepared_count=current, template_count=target)
            self.menu()
            self.label('Highlight All Layers')
            self.wait(lambda: self.editor(current), 'highlighted layers')
            self.menu()
            self.point(550,480)  # Copy, never Cut.
            self.wait(lambda: self.editor(current) and self.has('Clipboard'), 'copied batch')
            # For the 3,000 ceiling, freeze a smaller batch instead of overflowing.
            if current * 2 > target:
                raise ControlError('The requested capacity cannot be reached by doubling.')
            self.key('y')
            current *= 2
            self.wait(lambda: self.editor(current), f'{current} layers')
        return current

    def require_white(self, x, y):
        def visible():
            width,height = self.game.size
            offset = (int(y*height/1440)*width+int(x*width/2560))*4
            return min(self.game.pixels[offset:offset+3]) >= 235
        self.wait(visible, 'the expected primitive/color layout')

    def save_reopen(self, count, name):
        self.report('preparing', 'Saving the reusable template privately...', template_count=count)
        self.key('backspace')
        self.wait(lambda: self.has('Save Vinyl Group') and not self.has('Name Save File'), 'new save slot')
        # A new name prompt must follow; overwrite dialogs are never confirmed.
        self.key('enter')
        self.wait(lambda: self.has('Name Save File'), 'new template name')
        # FH6 uses physical keys, not clipboard/Unicode injection, for this field.
        for key in ['backspace']*64 + list(name):
            self.cancel_check()
            self.game.guard(self.window)
            self.game.tap(key, self.window, self.stop)
            self.stop.wait(.035)
        self.wait(lambda: self.has('Name Save File') and self.has(name), 'typed template name')
        self.key('enter')
        self.wait(lambda: self.has('Keyword 1') and self.has('Share'), 'private save completion', seconds=60)
        self.key('escape')
        self.wait(lambda: self.editor(count), 'saved editor')
        self.key('escape')
        self.wait(lambda: self.has('Designs and Paints') and self.has('My Vinyl Groups'), 'Designs and Paints')
        self.label('My Vinyl Groups')
        self.wait(lambda: self.has('My Vinyl Groups') and self.has('Downloads'), 'template catalog')
        # Selection remains in the first visible card; walk both rows, checking the title each time.
        found = False
        for column in range(100):
            for key in (None, 'down', 'up'):
                if key:
                    self.key(key)
                    self.wait(lambda: self.has('My Vinyl Groups') and self.has('Downloads'), 'catalog selection')
                title = catalog_title(self.raw, lower_row=key=='down')
                if normalized(title) == normalized(name):
                    found = True
                    break
            if found:
                break
            self.key('right')
            self.wait(lambda: self.has('My Vinyl Groups') and self.has('Downloads'), 'next catalog column')
        if not found:
            raise ControlError('Saved template could not be found in the catalog: ' + name)
        self.key('enter')
        self.wait(lambda: self.has('File Options') and self.has(name) and self.has('Load Vinyl Group'), 'saved template options')
        self.label('Load Vinyl Group')
        self.wait(lambda: self.editor(count), 'reloaded template', seconds=60)
        self.menu()
        self.label('Ungroup')
        self.wait(lambda: self.editor(count), 'ungrouped template')


def prepare(job, report, count):
    operation = Preparation(job, report)
    try:
        report('preparing', 'Switch to the empty FH6 Vinyl Group Editor. Starting in 8 seconds...')
        for _ in range(80):
            operation.cancel_check()
            operation.stop.wait(.1)
        report('preparing', 'Checking the empty editor and creating the first circle...', template_count=count)
        operation.grow(count)
        # Letter-only names avoid the game's font making b/6, 0/o and 1/l ambiguous to OCR.
        name = 'apex' + ''.join('acdefhkmnprstuvw'[int(c,16)] for c in job.name[:10])
        operation.save_reopen(count, name)
        (job/'template.json').write_text(json.dumps({'name':name,'count':count}), encoding='utf-8')
    finally:
        operation.ocr.close()
