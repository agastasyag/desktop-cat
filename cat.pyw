"""Mochi - a little desktop cat for Windows.

Double-click this file (or run `pythonw cat.pyw`) to let the cat out.
Right-click the cat or its tray icon for options.
"""
import os, sys, math, random, time, json, ctypes
from ctypes import wintypes

# Work in physical pixels so Qt coordinates match Win32 window rectangles.
os.environ['QT_ENABLE_HIGHDPI_SCALING'] = '0'

from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import (QImage, QPainter, QTransform, QColor, QPainterPath, QFont, QPen,
                           QBrush, QCursor, QIcon, QAction, QActionGroup, QGuiApplication)
from PySide6.QtWidgets import QApplication, QWidget, QMenu, QSystemTrayIcon

HERE = os.path.dirname(os.path.abspath(__file__))
FRAMES = os.path.join(HERE, 'assets', 'frames')
SETTINGS_FILE = os.path.join(HERE, 'settings.json')
SOUNDS = os.path.join(HERE, 'assets', 'sounds')
DEBUG = '--debug' in sys.argv

# ============================================================================ Win32
user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi
kernel32 = ctypes.windll.kernel32

GWL_EXSTYLE = -20
GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_EX_TRANSPARENT = 0x20
WS_EX_TOOLWINDOW = 0x80
WS_EX_TOPMOST = 0x8
WS_EX_LAYERED = 0x80000
WS_EX_NOACTIVATE = 0x08000000
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x1, 0x2, 0x10, 0x200

user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_uint]
user32.GetForegroundWindow.restype = wintypes.HWND
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

SKIP_CLASSES = {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd',
                'Windows.UI.Core.CoreWindow', 'NotifyIconOverflowWindow', 'TopLevelWindowForOverflowXamlIsland',
                'XamlExplorerHostIslandWindow', 'ForegroundStaging', 'MultitaskingViewFrame'}


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.UINT), ('dwTime', wintypes.DWORD)]


def idle_seconds():
    li = LASTINPUTINFO(); li.cbSize = ctypes.sizeof(li)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    return ((kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


def frame_rect(hwnd):
    r = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def is_cloaked(hwnd):
    v = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(v), 4)
    return v.value != 0


def class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
    return buf.value


def window_pid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return pid.value


def set_exstyle(hwnd, add=0, remove=0):
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    new = (ex | add) & ~remove
    if new != ex:
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new)
    return new


def make_topmost(hwnd):
    user32.SetWindowPos(hwnd, wintypes.HWND(HWND_TOPMOST), 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)


shell32 = ctypes.windll.shell32


def notification_state():
    """3 = exclusive full-screen game (D3D), 4 = presentation mode; see SHQueryUserNotificationState."""
    v = ctypes.c_int(0)
    try:
        if shell32.SHQueryUserNotificationState(ctypes.byref(v)) == 0:
            return v.value
    except Exception:
        pass
    return 0


def mouse_button_down():
    vk = 0x02 if user32.GetSystemMetrics(23) else 0x01     # respect swapped mouse buttons
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def sgn(v):
    return 1 if v > 0 else -1 if v < 0 else 0


def log(*a):
    if DEBUG:
        print(f'[{time.strftime("%H:%M:%S")}]', *a, flush=True)


# ============================================================================ settings
DEFAULTS = {'size': 'medium', 'calm': False, 'climb': True, 'name': 'Mochi', 'sound': 'soft'}
VOLUMES = {'off': 0.0, 'soft': 0.45, 'normal': 0.85}
SIZES = {'tiny': 58, 'small': 72, 'medium': 86, 'large': 110}

# Energy (0-100). A lazy orange cat: it tires in about 10-25 minutes awake, then naps for a long time.
ENERGY_REFILL = 0.12          # per second asleep: tired (22%) to full in about 11 minutes
ENERGY_DRAIN_IDLE = 0.05      # per second awake and calm
ENERGY_DRAIN_PLAY = 0.45      # per second running, jumping or stalking
NAP_MINUTES = (5, 10)         # every nap lasts at least this long, and until it's fully rested
SNOOZE_CHANCE = 0.4           # chance it wants "five more minutes" once it's rested


def load_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            s.update(json.load(f))
    except Exception:
        pass
    return s


def save_settings(s):
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(s, f, indent=1)
    except Exception:
        pass


# ============================================================================ assets
NATIVE = {  # which way each pose faces in the artwork: -1 left, +1 right, 0 front
    'groom': 1, 'chase': -1, 'pounce': -1, 'sleepy': -1, 'scratch': -1, 'box': 0,
    'purr': 0, 'curious': 1, 'beg': -1, 'sleep': -1, 'butterfly': 0,
}


def group_of(name):
    if name.startswith('walk_'):
        return 'pounce'
    if name.startswith('run_'):
        return 'chase'
    if name.startswith('sleep_'):
        return 'sleep'
    return name.split('_')[0]


class Assets:
    REF_HEIGHT = 414.0  # visible height of the sitting cat in the source art

    def __init__(self, height_px):
        self.H = height_px
        self.scale = height_px / self.REF_HEIGHT
        self.img = {}
        self.anchor = {}
        raw = {}
        for fn in os.listdir(FRAMES):
            if fn.endswith('.png') and fn != 'icon.png':
                raw[fn[:-4]] = QImage(os.path.join(FRAMES, fn)).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        for name, im in raw.items():
            w = max(1, round(im.width() * self.scale)); h = max(1, round(im.height() * self.scale))
            # halve in steps first: a single big smooth downscale gets jaggy at small sizes
            while im.width() > w * 2:
                im = im.scaled(im.width() // 2, im.height() // 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            self.img[name] = im.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
        for g in set(group_of(n) for n in raw):
            base = raw.get(g) or raw.get(g + '_0')
            self.anchor[g] = self._anchor(base)

    def _anchor(self, im):
        w, h = im.width(), im.height()
        bottom = 0
        # scan alpha from the bottom: the feet
        for y in range(h - 1, -1, -1):
            if any(QColor.fromRgba(im.pixel(x, y)).alpha() > 128 for x in range(0, w, 2)):
                bottom = y
                break
        band = max(4, int(h * 0.10))
        xs = []
        for y in range(max(0, bottom - band), bottom + 1, 2):
            for x in range(0, w, 2):
                if QColor.fromRgba(im.pixel(x, y)).alpha() > 128:
                    xs.append(x)
        ax = sum(xs) / len(xs) if xs else w / 2
        return QPointF(ax * self.scale, (bottom + 1) * self.scale)

    def get(self, name):
        im = self.img.get(name)
        return im, self.anchor[group_of(name)], NATIVE.get(group_of(name), 0)


# ============================================================================ sound
class Meows:
    """Plays the little meow clips in assets/sounds (meow_<kind>.wav), quietly and never on top of each other."""

    def __init__(self, settings):
        self.settings = settings
        self.effects = {}
        self.last_play = 0.0
        self.last_name = None
        try:
            from PySide6.QtMultimedia import QSoundEffect
            from PySide6.QtCore import QUrl
            for fn in sorted(os.listdir(SOUNDS)):
                if fn.startswith('meow_') and fn.endswith('.wav'):
                    eff = QSoundEffect()
                    eff.setSource(QUrl.fromLocalFile(os.path.join(SOUNDS, fn)))
                    self.effects[fn[5:-4]] = eff
        except Exception as e:
            log('sound unavailable, falling back to winsound:', e)
            self.effects = {}
        self.files = {fn[5:-4]: os.path.join(SOUNDS, fn) for fn in os.listdir(SOUNDS)
                      if fn.startswith('meow_') and fn.endswith('.wav')} if os.path.isdir(SOUNDS) else {}

    def play(self, *kinds):
        vol = VOLUMES.get(self.settings.get('sound', 'soft'), VOLUMES['soft'])
        now = time.monotonic()
        if vol <= 0 or now - self.last_play < 0.35:
            return
        opts = [k for k in kinds if k in self.files] or list(self.files)
        if not opts:
            return
        if len(opts) > 1 and self.last_name in opts:
            opts.remove(self.last_name)          # don't repeat the same meow twice in a row
        name = random.choice(opts)
        self.last_play, self.last_name = now, name
        eff = self.effects.get(name)
        try:
            if eff is not None:
                eff.setVolume(vol)
                eff.play()
            else:
                import winsound
                winsound.PlaySound(self.files[name], winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception as e:
            log('sound error', e)


class Purr:
    """A looping purr (assets/sounds/purr_loop.wav) that fades in while the cat is petted and fades out after."""
    FADE_IN, FADE_OUT = 0.5, 0.9      # seconds

    def __init__(self, settings):
        self.settings = settings
        self.eff = None
        self.level = 0.0              # 0..1 fade position
        self.want = 0.0               # 0..1 target (scaled by the sound setting)
        fn = os.path.join(SOUNDS, 'purr_loop.wav')
        if os.path.exists(fn):
            try:
                from PySide6.QtMultimedia import QSoundEffect
                from PySide6.QtCore import QUrl
                self.eff = QSoundEffect()
                self.eff.setSource(QUrl.fromLocalFile(fn))
                self.eff.setLoopCount(-2)          # QSoundEffect.Infinite
                self.eff.setVolume(0.0)
            except Exception as e:
                log('purr unavailable:', e)
                self.eff = None

    def start(self, strength=1.0):
        self.want = max(self.want, strength)

    def stop(self):
        self.want = 0.0

    def silence(self):
        """Cut it right away (cat hidden, quitting)."""
        self.want = self.level = 0.0
        if self.eff is not None and self.eff.isPlaying():
            self.eff.stop()

    def update(self, dt):
        if self.eff is None:
            return
        vol = VOLUMES.get(self.settings.get('sound', 'soft'), VOLUMES['soft'])
        target = self.want if vol > 0 else 0.0
        if self.level < target:
            self.level = min(target, self.level + dt / self.FADE_IN)
        elif self.level > target:
            self.level = max(target, self.level - dt / self.FADE_OUT)
        if self.level <= 0.0:
            if self.eff.isPlaying():
                self.eff.stop()
            return
        try:
            self.eff.setVolume(vol * 0.9 * self.level ** 1.6)    # eased so it swells in gently
            if not self.eff.isPlaying():
                self.eff.play()
        except Exception as e:
            log('purr error', e)
            self.eff = None


# ============================================================================ physics helpers
class Spring:
    def __init__(self, x=0.0, k=220.0, zeta=0.5):
        self.x = x; self.v = 0.0; self.target = x
        self.k = k; self.d = 2 * math.sqrt(k) * zeta

    def step(self, dt):
        n = max(1, int(dt / 0.008) + 1)
        h = dt / n
        for _ in range(n):
            a = self.k * (self.target - self.x) - self.d * self.v
            self.v += a * h
            self.x += self.v * h
        return self.x


class Surface:
    __slots__ = ('id', 'y', 'x1', 'x2', 'hwnd', 'ref')

    def __init__(self, sid, y, x1, x2, hwnd=None, ref=None):
        self.id, self.y, self.x1, self.x2, self.hwnd, self.ref = sid, y, x1, x2, hwnd, ref

    def __repr__(self):
        return f'<{self.id} y={self.y} {self.x1}..{self.x2}>'


class World:
    """Floors (top of the taskbar on each monitor) and the top edges of visible windows."""

    def __init__(self, cat):
        self.cat = cat
        self.floors = []
        self.windows = []
        self.scan_t = 0.0
        self.mypid = os.getpid()
        self.bounds = (0, 0, 1920, 1080)
        self.update_screens()

    def update_screens(self):
        floors = []
        x1s, y1s, x2s, y2s = [], [], [], []
        for i, sc in enumerate(QGuiApplication.screens()):
            g = sc.geometry(); a = sc.availableGeometry()
            floors.append(Surface(f'floor{i}', a.y() + a.height(), g.x(), g.x() + g.width()))
            x1s.append(g.x()); y1s.append(g.y()); x2s.append(g.x() + g.width()); y2s.append(g.y() + g.height())
        if floors:
            self.floors = floors
            self.bounds = (min(x1s), min(y1s), max(x2s), max(y2s))
        self.screens = [(s.geometry().x(), s.geometry().y(), s.geometry().x() + s.geometry().width(),
                         s.geometry().y() + s.geometry().height()) for s in QGuiApplication.screens()]

    def screen_at(self, x, y=None):
        for i, (l, t, r, b) in enumerate(self.screens):
            if l <= x < r and (y is None or t <= y < b):
                return i
        best = min(range(len(self.screens)), key=lambda i: min(abs(x - self.screens[i][0]), abs(x - self.screens[i][2])))
        return best

    def floor_at(self, x, y=None):
        cands = [f for f in self.floors if f.x1 <= x < f.x2]
        if len(cands) <= 1:
            return cands[0] if cands else None
        if y is None:
            y = self.cat.y
        below = [f for f in cands if f.y >= y - 2]
        return min(below, key=lambda f: f.y) if below else max(cands, key=lambda f: f.y)

    def on_screen(self, x, y):
        return any(l <= x < r and t <= y < b for (l, t, r, b) in self.screens)

    def update(self, dt):
        self.scan_t -= dt
        if self.scan_t <= 0:
            self.scan_t = 0.25
            self.update_screens()
            if self.cat.settings['climb'] and not self.cat.settings['calm']:
                try:
                    self.scan_windows()
                except Exception as e:
                    log('scan error', e)
                    self.windows = []
            else:
                self.windows = []

    def scan_windows(self):
        wins = []
        H = self.cat.H

        def cb(hwnd, lp):
            try:
                if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                    return True
                if window_pid(hwnd) == self.mypid or is_cloaked(hwnd):
                    return True
                cls = class_name(hwnd)
                if cls in SKIP_CLASSES:
                    return True
                ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
                if (ex & WS_EX_TRANSPARENT) and (ex & WS_EX_LAYERED):
                    return True
                titled = user32.GetWindowTextLengthW(hwnd) > 0
                if not titled and (ex & WS_EX_TOOLWINDOW):
                    return True
                l, t, r, b = frame_rect(hwnd)
                if r - l < 60 or b - t < 40:
                    return True
                eligible = titled and not (ex & WS_EX_TOOLWINDOW) and (r - l) >= 2.2 * H and (b - t) >= 1.2 * H
                wins.append((int(hwnd), l, t, r, b, eligible))
            except Exception:
                pass
            return True

        proc = WNDENUMPROC(cb)
        user32.EnumWindows(proc, 0)

        surfaces = []
        for i, (hwnd, l, t, r, b, ok) in enumerate(wins):
            if not ok:
                continue
            si = self.screen_at((l + r) // 2, t + 2)
            sl, st, sr, sb = self.screens[si]
            fl = self.floor_at((l + r) // 2)
            if t - st < 1.15 * H:           # no headroom (e.g. maximised)
                continue
            if fl and t > fl.y - 0.6 * H:   # basically on the taskbar
                continue
            segs = [(max(l, sl), min(r, sr))]
            for (h2, l2, t2, r2, b2, _) in wins[:i]:
                if t2 <= t + 1 and b2 > t - 2:       # window above covers this edge
                    nxt = []
                    for (a, c) in segs:
                        if r2 <= a or l2 >= c:
                            nxt.append((a, c))
                        else:
                            if l2 > a:
                                nxt.append((a, l2))
                            if r2 < c:
                                nxt.append((r2, c))
                    segs = nxt
                    if not segs:
                        break
            for k, (a, c) in enumerate(segs):
                if c - a >= 1.6 * H:
                    surfaces.append(Surface(f'w{hwnd}:{k}', t, a + 6, c - 6, hwnd, (l, t)))
        self.windows = surfaces

    def all_surfaces(self):
        return self.floors + self.windows

    def refresh(self, s, x):
        """Find the current version of surface `s` (it may have moved or been re-scanned)."""
        if s is None:
            return None
        if s.hwnd is None:
            for f in self.floors:
                if f.id == s.id:
                    return f
            return self.floor_at(x)
        best = None
        for w in self.windows:
            if w.hwnd == s.hwnd:
                if w.x1 - 4 <= x <= w.x2 + 4:
                    return w
                if best is None or abs((w.x1 + w.x2) / 2 - x) < abs((best.x1 + best.x2) / 2 - x):
                    best = w
        return s if best is None and s in self.windows else best

    def landing(self, x, y0, y1, ignore_id=None):
        best = None
        for s in self.windows:
            if s.id == ignore_id:
                continue
            if y0 <= s.y + 0.5 and y1 >= s.y and s.x1 <= x <= s.x2:
                if best is None or s.y < best.y:
                    best = s
        if best:
            return best
        f = self.floor_at(x, y0)
        if f and y1 >= f.y:
            return f
        return None

    def surface_under(self, x, y):
        """Highest surface at x that is at or below y."""
        best = None
        for s in self.all_surfaces():
            if s.x1 <= x <= s.x2 and s.y >= y - 2:
                if best is None or s.y < best.y:
                    best = s
        return best or self.floor_at(x) or (self.floors[0] if self.floors else None)

    def fullscreen_rect(self):
        """Rectangle of the monitor taken over by a full-screen app, or None."""
        if notification_state() in (3, 4):          # exclusive full-screen game / presentation mode
            return self.bounds
        hwnd = user32.GetForegroundWindow()
        if not hwnd or window_pid(hwnd) == self.mypid:
            return None
        if class_name(hwnd) in ('Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'):
            return None
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        if user32.IsZoomed(hwnd) and (style & WS_CAPTION) == WS_CAPTION:
            return None                              # just a maximised window (e.g. auto-hide taskbar)
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        for (l, t, rr, b) in self.screens:
            if r.left <= l and r.top <= t and r.right >= rr and r.bottom >= b:
                return (l, t, rr, b)
        return None


# ============================================================================ particles
class Particle:
    __slots__ = ('kind', 'x', 'y', 'vx', 'vy', 'life', 'age', 'size', 'text', 'seed')

    def __init__(self, kind, x, y, vx=0.0, vy=0.0, life=1.5, size=1.0, text=''):
        self.kind, self.x, self.y, self.vx, self.vy = kind, x, y, vx, vy
        self.life, self.age, self.size, self.text = life, 0.0, size, text
        self.seed = random.random() * 10


OUTLINE = QColor(93, 46, 24)
CREAM = QColor(255, 244, 222)
PINK = QColor(244, 120, 140)


def heart_path(cx, cy, s):
    p = QPainterPath()
    p.moveTo(cx, cy + s * 0.35)
    p.cubicTo(cx - s * 0.9, cy - s * 0.25, cx - s * 0.45, cy - s * 0.85, cx, cy - s * 0.35)
    p.cubicTo(cx + s * 0.45, cy - s * 0.85, cx + s * 0.9, cy - s * 0.25, cx, cy + s * 0.35)
    return p


# ============================================================================ butterfly
class Butterfly(QWidget):
    def __init__(self, cat):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint |
                         Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.cat = cat
        self.size_px = int(cat.H * 0.75)
        self.resize(self.size_px, self.size_px)
        self.x = self.y = 0.0
        self.vx = self.vy = 0.0
        self.tx = self.ty = 0.0
        self.t = 0.0
        self.retarget = 0.0
        self.fleeing = False
        self.active = False
        self.dir = 1
        self.age = 0.0
        self.flee_t = 0.0

    def spawn(self, x, y):
        self.x, self.y = x, y
        self.vx = self.vy = 0
        self.fleeing = False
        self.active = True
        self.retarget = 0
        self.age = 0.0
        self.move(int(x - self.size_px / 2), int(y - self.size_px / 2))
        self.sync_visibility()

    def despawn(self):
        self.active = False
        self.fleeing = False
        self.hide()

    def sync_visibility(self):
        """Visible only while it is in play and the cat itself is on screen."""
        want = self.active and self.cat.shown() and not self.cat.in_fullscreen(self.x, self.y)
        if want and not self.isVisible():
            self.show()
            hwnd = int(self.winId())
            set_exstyle(hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT | WS_EX_LAYERED)
            make_topmost(hwnd)
        elif not want and self.isVisible():
            self.hide()

    def flee(self):
        if not self.active or self.fleeing:
            return
        self.fleeing = True
        self.flee_t = 0.0
        # aim well past the top corner of the screen so it really leaves
        l, t, r, b = self.cat.world.bounds
        side = random.choice((-1, 1))
        self.tx = self.x + side * self.cat.H * 6
        self.ty = t - self.size_px * 4

    def update_fly(self, dt):
        if not self.active:
            return
        self.t += dt
        self.age += dt
        H = self.cat.H
        if not self.fleeing and self.age > 50:          # never outstays its welcome
            self.flee()
        if self.fleeing:
            self.flee_t += dt
            if self.flee_t > 6:
                self.despawn()
                return
        self.retarget -= dt
        if not self.fleeing and (self.retarget <= 0 or math.hypot(self.tx - self.x, self.ty - self.y) < H * 0.3):
            # flutter around above the cat, sometimes swooping low
            self.retarget = random.uniform(0.8, 2.0)
            cx, cy = self.cat.x, self.cat.y
            self.tx = cx + random.uniform(-4.5, 4.5) * H
            self.ty = cy - random.uniform(0.6, 3.2) * H
            l, t, r, b = self.cat.world.bounds
            self.tx = clamp(self.tx, l + H, r - H)
            self.ty = max(t + H, self.ty)
        dx, dy = self.tx - self.x, self.ty - self.y
        d = math.hypot(dx, dy) + 1e-6
        speed = H * (4.0 if self.fleeing else 2.2)
        self.vx += (dx / d * speed - self.vx) * min(1, dt * 2.5)
        self.vy += (dy / d * speed - self.vy) * min(1, dt * 2.5)
        self.x += self.vx * dt
        self.y += self.vy * dt + math.sin(self.t * 9) * H * 0.9 * dt
        if abs(self.vx) > H * 0.2:
            self.dir = sgn(self.vx)
        self.move(int(self.x - self.size_px / 2), int(self.y - self.size_px / 2))
        if self.fleeing:
            l, t, r, b = self.cat.world.bounds
            if self.y < t - self.size_px or self.x < l - self.size_px or self.x > r + self.size_px:
                self.despawn()
                return
        self.sync_visibility()
        self.update()

    def paintEvent(self, e):
        im = self.cat.assets.img.get('butterfly')
        if im is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        s = self.size_px * 0.62 / max(im.width(), im.height())
        flap = 0.25 + 0.75 * abs(math.cos(self.t * 17))
        p.translate(self.size_px / 2, self.size_px / 2)
        p.rotate(self.vx / max(1, self.cat.H) * 6)
        p.scale(s * flap * self.dir, s)
        p.drawImage(QPointF(-im.width() / 2, -im.height() / 2), im)
        p.end()


# ============================================================================ the cat
class Cat(QWidget):
    def __init__(self, settings):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
                         Qt.WindowType.Tool | Qt.WindowType.NoDropShadowWindowHint |
                         Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setMouseTracking(True)
        self.settings = settings
        self.dpi = user32.GetDpiForSystem() / 96.0 if hasattr(user32, 'GetDpiForSystem') else 1.0
        self.build_assets()

        self.world = World(self)
        self.butterfly = Butterfly(self)
        self.meows = Meows(settings)
        self.purr = Purr(settings)
        self.particles = []

        # physical state (feet position in screen pixels)
        f = self.world.floors[0]
        self.x = f.x1 + (f.x2 - f.x1) * random.uniform(0.3, 0.7)
        self.y = f.y - self.H * 5     # drop in from above
        self.vx = self.vy = 0.0
        self.air = True
        self.on = None
        self.ignore_id = None
        self.facing = random.choice((-1, 1))

        # animation state
        self.anim = 'sit_purr'
        self.anim_t = 0.0
        self.cur_anim = None
        self.cur_anim_prev = None
        self.walk_phase = 0.0
        self.sx = Spring(1, 230, 0.68); self.sy = Spring(1, 230, 0.68)
        self.rot = Spring(0, 120, 0.8); self.oy = Spring(0, 200, 0.75)
        self.draw_facing = self.facing
        self.trans = None          # active pose transition
        self.prev_frame = None
        self.cur_frame = None
        self.blink_until = 0.0
        self.next_blink = 2.0
        self.rot_pivot = 0.0

        # mood
        self.energy = random.uniform(65, 90)
        self.now = 0.0
        self.behavior = None
        self.behavior_name = ''
        self.sleeping = False

        # input / interaction
        self.drag = False
        self.pressing = False
        self.press_pos = None
        self.drag_hist = []
        self.click_times = []
        self.cur_x, self.cur_y = QCursor.pos().x(), QCursor.pos().y()
        self.cur_speed = 0.0
        self.cursor_last_move = 0.0
        self.wiggle = 0.0
        self.pet_accum = 0.0
        self.last_rub = -10.0
        self.purr_until = 0.0
        self.chase_cooldown = 15.0
        self.pet_cooldown = 0.0
        self.click_through = None
        self.hidden_fs = False
        self.fs_rect = None
        self.user_hidden = False
        self.check_t = 0.0
        self.topmost_t = 0.0
        self.fs_t = 0.0
        self.last_t = time.perf_counter()

        self.layer = QImage(self.width(), self.height(), QImage.Format.Format_ARGB32_Premultiplied)
        self.show()
        self.hwnd = int(self.winId())
        ex = set_exstyle(self.hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        log('exstyle', hex(ex), 'layered' if ex & WS_EX_LAYERED else 'NOT layered')
        make_topmost(self.hwnd)
        self.behavior = self.b_arrive()

        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)

    # ------------------------------------------------------------------ setup
    def build_assets(self):
        self.H = SIZES.get(self.settings['size'], SIZES['medium']) * self.dpi
        self.assets = Assets(self.H)
        self.W_win = int(self.H * 2.5)
        self.H_win = int(self.H * 2.6)
        self.resize(self.W_win, self.H_win)
        self.layer = QImage(self.W_win, self.H_win, QImage.Format.Format_ARGB32_Premultiplied)
        H = self.H
        self.G = 24 * H
        self.walk_speed = 0.75 * H
        self.run_speed = 3.3 * H
        self.max_jump_h = 6.0 * H
        self.max_jump_dx = 6.5 * H
        self.margin = 0.35 * H

    def set_size(self, name):
        self.settings['size'] = name
        save_settings(self.settings)
        self.build_assets()
        self.butterfly.size_px = int(self.H * 0.75)
        self.butterfly.resize(self.butterfly.size_px, self.butterfly.size_px)

    # ------------------------------------------------------------------ main loop
    def shown(self):
        return not (self.hidden_fs or self.user_hidden)

    def in_fullscreen(self, x, y):
        r = self.fs_rect
        return r is not None and r[0] <= x < r[2] and r[1] <= y < r[3]

    def tick(self):
        try:
            self._tick()
        except Exception:
            self.report_error()

    def report_error(self):
        import traceback
        now = time.time()
        if now - getattr(self, '_last_err', 0) < 5:
            return
        self._last_err = now
        msg = traceback.format_exc()
        log(msg)
        try:
            fn = os.path.join(HERE, 'cat_errors.log')
            if os.path.exists(fn) and os.path.getsize(fn) > 200_000:
                os.remove(fn)
            with open(fn, 'a', encoding='utf-8') as f:
                f.write(time.strftime('%Y-%m-%d %H:%M:%S ') + f'[{self.behavior_name}]\n' + msg + '\n')
        except Exception:
            pass
        self.behavior = None          # start over with a fresh behaviour

    def _tick(self):
        t = time.perf_counter()
        dt = min(0.05, t - self.last_t)
        self.last_t = t

        self.fs_t -= dt
        if self.fs_t <= 0:
            self.fs_t = 0.5
            self.world.update_screens()
            self.fs_rect = self.world.fullscreen_rect()
            fs = self.in_fullscreen(self.x, self.y - self.H * 0.5)
            if fs != self.hidden_fs:
                self.hidden_fs = fs
                log('fullscreen app ->', 'hide' if fs else 'show')
                self.apply_visibility()

        if not self.shown():
            # hidden (full-screen app or "Hide cat"): time stands still for the cat and its toy
            self.butterfly.sync_visibility()
            self.purr.silence()
            if DEBUG:
                self.debug_poll(dt)
            return

        self.now += dt
        self.world.update(dt)
        self.safety_checks(dt)
        self.read_cursor(dt)
        self.update_mood(dt)
        self.update_purr(dt)
        if self.drag:
            self.update_drag(dt)
        else:
            self.run_brain()
            self.physics(dt)
        self.butterfly.update_fly(dt)
        self.update_particles(dt)
        self.compose(dt)

        wx = int(round(self.x - self.W_win / 2))
        wy = int(round(self.y - (self.H_win - self.H * 0.06)))
        if self.pos().x() != wx or self.pos().y() != wy:
            self.move(wx, wy)
        self.update()
        self.update_hit_test()

        if DEBUG:
            self.debug_poll(dt)
        self.topmost_t -= dt
        if self.topmost_t <= 0:
            self.topmost_t = 1.5
            if self.isVisible():
                make_topmost(self.hwnd)
            if self.butterfly.isVisible():
                make_topmost(int(self.butterfly.winId()))

    def safety_checks(self, dt):
        # a mouse release that never reached us (e.g. Alt+Tab mid-drag) must not glue the cat to the cursor
        if (self.pressing or self.drag) and not getattr(self, '_fake', None) and not mouse_button_down():
            self._up_t = getattr(self, '_up_t', 0.0) + dt
            if self._up_t > 0.25:
                self._up_t = 0.0
                self.pressing = False
                if self.drag:
                    self.end_drag()
        else:
            self._up_t = 0.0
        # the butterfly only stays while the cat is playing with it
        bf = self.butterfly
        if bf.active and not bf.fleeing and self.behavior_name != 'butterfly':
            bf.flee()
        self.check_t -= dt
        if self.check_t <= 0:
            self.check_t = 1.0
            # monitor unplugged or rearranged: bring the cat back onto a screen
            if not self.drag and not self.world.on_screen(self.x, self.y - self.H * 0.5) and \
                    (not self.air or self.y > self.world.bounds[3]):
                f = min(self.world.floors, key=lambda f: abs((f.x1 + f.x2) / 2 - self.x))
                self.x = clamp(self.x, f.x1 + self.H, f.x2 - self.H)
                self.y = f.y - self.H * 4
                self.vx = self.vy = 0
                self.air, self.on = True, None
                log('cat was off-screen, dropped back in')

    def debug_poll(self, dt):
        self._dbg_t = getattr(self, '_dbg_t', 0) - dt
        if self._dbg_t > 0:
            return
        self._dbg_t = 0.5
        fn = os.path.join(HERE, 'debug_cmd.txt')
        if not os.path.exists(fn):
            return
        try:
            cmd = open(fn).read().strip(); os.remove(fn)
            log('debug cmd', cmd, 'surfaces', self.world.windows)
            if cmd == 'click':
                self.on_click()
            elif cmd == 'state':
                log('state', f'energy={self.energy:.1f}', self.x, self.y, self.on, self.air, self.anim, self.behavior_name, 'bf', self.butterfly.active, self.butterfly.isVisible(), 'fs', self.hidden_fs, self.isVisible())
            elif cmd.startswith('fake'):
                a = [float(v) for v in cmd.split()[1:]]
                self._fake = (a + [0, 0])[:4] if len(a) >= 2 else None
            elif cmd == 'drag':
                self.pressing = True; self.start_drag()
            elif cmd == 'drop':
                self.pressing = False; self.drag_hist = [(self.now - 0.05, self.cur_x - 60, self.cur_y - 40), (self.now, self.cur_x, self.cur_y)]
                self.end_drag()
            elif cmd == 'sndstat':
                log('sound', {k: (str(e.status()).split('.')[-1], e.isPlaying(), round(e.volume(), 2))
                              for k, e in self.meows.effects.items()}, 'last', self.meows.last_name,
                    'purr', None if self.purr.eff is None else (str(self.purr.eff.status()).split('.')[-1],
                    self.purr.eff.isPlaying(), round(self.purr.eff.volume(), 3), round(self.purr.level, 2)))
            elif cmd.startswith('place'):              # drop the cat from x, y (for screenshots)
                x, y = (float(v) for v in cmd.split()[1:3])
                self.x, self.y, self.vx, self.vy = x, y, 0.0, 0.0
                self.air, self.on, self.sleeping = True, None, False
            elif cmd.startswith('energy'):
                self.energy = float(cmd.split()[1])
            else:
                fnm = 'b_' + cmd
                arg = (15,) if cmd == 'chase_cursor' else ()
                self.interrupt(getattr(self, fnm)(*arg), cmd)
        except Exception as e:
            log('debug err', repr(e))

    def apply_visibility(self):
        vis = self.shown()
        if vis and not self.isVisible():
            self.show()
            set_exstyle(self.hwnd, add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
            self.click_through = None                 # re-apply click-through state
            make_topmost(self.hwnd)
            self.last_t = time.perf_counter()
        elif not vis and self.isVisible():
            self.hide()
            self.pressing = False
            if self.drag:
                self.drag = False
                self.air = True
        self.butterfly.sync_visibility()

    # ------------------------------------------------------------------ input
    def read_cursor(self, dt):
        fake = getattr(self, '_fake', None)
        if fake:
            ph = self.now * fake[2]
            x, y = fake[0] + math.sin(ph) * fake[3], fake[1] + math.cos(ph * 1.3) * fake[3] * 0.3
        else:
            p = QCursor.pos()
            x, y = p.x(), p.y()
        d = math.hypot(x - self.cur_x, y - self.cur_y)
        if d > 1:
            self.cursor_last_move = self.now
        sp = d / max(dt, 1e-3)
        self.cur_speed += (sp - self.cur_speed) * min(1, dt * 8)
        # petting by rubbing the cursor over the cat
        if self.over_cat(x, y) and not self.pressing:
            self.pet_accum += d
            if d > 1:
                self.last_rub = self.now
        self.pet_accum *= math.exp(-dt * 0.8)
        # wiggling the cursor near the cat looks like a toy
        near = math.hypot(x - self.x, y - (self.y - self.H * 0.5)) < self.H * 4.5
        if near and self.cur_speed > self.H * 12:
            self.wiggle += dt
        else:
            self.wiggle = max(0.0, self.wiggle - dt * 0.7)
        self.cur_x, self.cur_y = x, y

    def user_typing(self):
        return idle_seconds() < 1.5 and self.now - self.cursor_last_move > 3.0

    def over_cat(self, gx, gy):
        lx, ly = gx - self.pos().x(), gy - self.pos().y()
        if 0 <= lx < self.layer.width() and 0 <= ly < self.layer.height() and self.isVisible():
            return (self.layer.pixel(int(lx), int(ly)) >> 24) & 0xFF > 40
        return False

    def update_hit_test(self):
        want_through = not (self.pressing or self.drag or self.over_cat(self.cur_x, self.cur_y))
        if want_through != self.click_through:
            self.click_through = want_through
            if want_through:
                set_exstyle(self.hwnd, add=WS_EX_TRANSPARENT)
            else:
                set_exstyle(self.hwnd, remove=WS_EX_TRANSPARENT)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.pressing = True
            self.press_pos = e.globalPosition()
            self.drag_hist = [(self.now, self.press_pos.x(), self.press_pos.y())]
        elif e.button() == Qt.MouseButton.RightButton:
            self.show_menu(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self.pressing:
            g = e.globalPosition()
            self.drag_hist.append((self.now, g.x(), g.y()))
            self.drag_hist = self.drag_hist[-8:]
            if not self.drag and (g - self.press_pos).manhattanLength() > 6:
                self.start_drag()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.pressing:
            return
        self.pressing = False
        if self.drag:
            self.end_drag()
        else:
            self.on_click()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.pressing = False
            self.interrupt(self.b_pet(), 'pet')

    # ------------------------------------------------------------------ drag & throw
    def start_drag(self):
        self.drag = True
        self.air = False
        self.on = None
        self.sleeping = False
        self.behavior = None
        self.vx = self.vy = 0
        self.sy.v += 1.2
        self.say('!' if random.random() < 0.6 else 'mrrp?')

    def update_drag(self, dt):
        # held by the scruff: feet hang below the cursor
        tx = self.cur_x
        ty = self.cur_y + self.H * 0.92
        self.vx = (tx - self.x) / max(dt, 1e-3)
        self.x, self.y = tx, ty
        self.rot.target = clamp(-self.vx / self.H * 2.2, -28, 28) * self.facing

    def end_drag(self):
        self.drag = False
        hist = self.drag_hist
        vx = vy = 0.0
        if len(hist) >= 2:
            t0, x0, y0 = hist[0]
            t1, x1, y1 = hist[-1]
            if t1 - t0 > 1e-3 and self.now - t1 < 0.12:
                vx, vy = (x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)
        lim = self.H * 14
        vx, vy = clamp(vx, -lim, lim), clamp(vy, -lim, lim)
        self.launch(vx, vy, None)
        self.interrupt(self.b_after_throw(math.hypot(vx, vy)), 'thrown')

    # ------------------------------------------------------------------ clicks
    def on_click(self):
        self.click_times = [t for t in self.click_times if self.now - t < 2.5] + [self.now]
        if self.air:
            self.meows.play('mi', 'mew')
            return
        if len(self.click_times) >= 5:
            self.click_times = []
            self.meows.play('grumpy')
            self.interrupt(self.b_annoyed(), 'annoyed')
        elif self.sleeping:
            self.meows.play('mrrp')
            self.interrupt(self.b_wake(grumpy=True), 'wake')
        elif self.anim == 'box':
            self.meows.play('mi', 'mew')
            self.interrupt(self.b_leave_box(surprised=True), 'leave box')
        else:
            self.meows.play('mew', 'meow', 'mi', 'mrrp')
            self.interrupt(self.b_react(), 'react')

    # ------------------------------------------------------------------ mood & triggers
    def update_mood(self, dt):
        a = self.cur_anim
        if self.sleeping:
            self.energy = min(100, self.energy + dt * ENERGY_REFILL)
        elif a in ('run', 'air', 'stalk', 'run_inplace'):
            self.energy = max(0, self.energy - dt * ENERGY_DRAIN_PLAY)
        else:
            self.energy = max(0, self.energy - dt * ENERGY_DRAIN_IDLE)
        self.chase_cooldown = max(0, self.chase_cooldown - dt)
        self.pet_cooldown = max(0, self.pet_cooldown - dt)

    def update_purr(self, dt):
        if self.sleeping and self.now < self.purr_until and self.now - self.last_rub < 0.6:
            self.purr_until = max(self.purr_until, self.now + 1.5)     # keep purring while you keep stroking
        if self.drag or self.now >= self.purr_until:
            self.purr.want = 0.0
        else:
            self.purr.want = 0.6 if self.sleeping else 1.0           # sleepy purrs are quieter
        self.purr.update(dt)

    def check_triggers(self):
        if self.drag or self.air:
            return
        busy = self.behavior_name in ('pet', 'react', 'annoyed', 'thrown', 'wake', 'chase cursor', 'come')
        if self.pet_accum > self.H * 5 and self.pet_cooldown <= 0 and self.behavior_name != 'pet':
            self.pet_accum = 0
            self.pet_cooldown = 6
            if self.sleeping:
                self.spawn_hearts(2)          # purrs in its sleep
                self.purr_until = self.now + 4.0
            else:
                self.interrupt(self.b_pet(), 'pet')
            return
        if (self.wiggle > 0.45 and self.chase_cooldown <= 0 and not busy and not self.sleeping
                and not self.settings['calm'] and self.energy > 18):
            self.wiggle = 0
            self.chase_cooldown = 30
            if random.random() < 0.85:
                self.interrupt(self.b_chase_cursor(random.uniform(10, 18)), 'chase cursor')
            return
        if not self.sleeping and not busy and idle_seconds() > 240 and self.behavior_name != 'sleep':
            self.interrupt(self.b_sleep(), 'sleep')

    # ------------------------------------------------------------------ brain
    def run_brain(self):
        self.check_triggers()
        if self.behavior is None:
            name, gen = self.choose()
            self.behavior, self.behavior_name = gen, name
            log('behavior ->', name, f'energy={self.energy:.0f}')
        try:
            next(self.behavior)
        except StopIteration:
            self.behavior = None

    def interrupt(self, gen, name):
        if self.sleeping and name not in ('wake', 'pet', 'annoyed', 'thrown'):
            self.sleeping = False
        self.behavior, self.behavior_name = gen, name
        log('interrupt ->', name)

    def choose(self):
        calm = self.settings['calm']
        typing = self.user_typing()
        e = self.energy
        if e < 22:
            return 'sleep', self.b_sleep()
        play = 0.25 if typing else 1.0
        if calm:
            play *= 0.3
        opts = [
            ('wander', 3.0, self.b_wander),
            ('sit', 3.0 if not typing else 5.0, self.b_sit),
            ('groom', 1.6, self.b_groom),
            ('scratch', 0.6, self.b_scratch),
            ('stretch', 0.8, self.b_stretch),
            ('yawn', 1.4 if e < 55 else 0.3, self.b_yawn),
            ('nap', (2.0 if e < 50 else 0.4) * (2 if typing else 1), self.b_sleep),    # loves a nap
            ('box', 0.5 * play, self.b_box),
            ('butterfly', 0.55 * play if e > 40 else 0, self.b_butterfly),
            ('chase tail', 0.35 * play if e > 40 else 0, self.b_chase_tail),
            ('pounce bug', 0.6 * play, self.b_pounce_spot),
            ('zoomies', 0.5 * play if e > 55 and not calm else 0, self.b_zoomies),
            ('explore', 1.4 if self.world.windows and not calm else 0, self.b_explore),
            ('watch cursor', 0.8, self.b_watch_cursor),
        ]
        tot = sum(w for _, w, _ in opts)
        r = random.uniform(0, tot)
        for name, w, fn in opts:
            r -= w
            if r <= 0:
                return name, fn()
        return 'sit', self.b_sit()

    # ------------------------------------------------------------------ physics
    def launch(self, vx, vy, ignore):
        self.air = True
        self.on = None
        self.ignore_id = ignore.id if ignore else None
        self.vx, self.vy = vx, vy
        self.sy.v += 1.8
        self.sx.v -= 1.0

    def physics(self, dt):
        H = self.H
        l, t, r, b = self.world.bounds
        lo, hi = l + H * 0.45, r - H * 0.45
        if self.air:
            self.vy += self.G * dt
            nx = self.x + self.vx * dt
            ny = self.y + self.vy * dt
            if nx < lo:
                nx, self.vx = lo, abs(self.vx) * 0.35
            elif nx > hi:
                nx, self.vx = hi, -abs(self.vx) * 0.35
            if self.vy > 0:
                s = self.world.landing(nx, self.y, ny, self.ignore_id)
                if s:
                    self.x, self.y = nx, s.y
                    self.land(s)
                    return
            self.x, self.y = nx, ny
            if self.y > b + H * 3:        # fell out of the world somehow
                f = self.world.floor_at(self.x) or self.world.floors[0]
                self.y = f.y; self.land(f)
            return

        s = self.on
        if s is None:
            self.air = True
            return
        if s.hwnd:
            # ride along when the window moves
            if not user32.IsWindowVisible(s.hwnd) or user32.IsIconic(s.hwnd):
                self.fall_off(); return
            L, T, R, B = frame_rect(s.hwnd)
            dx, dy = L - s.ref[0], T - s.ref[1]
            if dx or dy:
                s.y += dy; s.x1 += dx; s.x2 += dx; s.ref = (L, T)
                self.x += dx
            ns = self.world.refresh(s, self.x)
            if ns is None:
                self.fall_off(); return
            self.on = s = ns
        else:
            ns = self.world.refresh(s, self.x)
            if ns is not None:
                self.on = s = ns
        if not getattr(self, '_steered', False):
            self.vx *= math.exp(-dt * 10)
            if abs(self.vx) < self.H * 0.05:
                self.vx = 0.0
        self._steered = False
        self.x += self.vx * dt
        if self.x < lo or self.x > hi:
            self.x = clamp(self.x, lo, hi); self.vx = 0
        if s.hwnd:
            if self.x < s.x1 - 2 or self.x > s.x2 + 2:
                self.fall_off(); return
            self.y = s.y
        else:
            f = self.world.floor_at(self.x)
            if f is None:
                self.x -= self.vx * dt; self.vx = 0
            elif f.id != s.id:
                if f.y > s.y + 2:
                    self.on = f; self.fall_off(); return
                elif f.y < s.y - H * 0.4:
                    self.x -= self.vx * dt; self.vx = 0
                else:
                    self.on = f
            self.y = self.on.y

    def fall_off(self):
        self.air = True
        self.ignore_id = None
        self.on = None
        self.vy = 0

    def land(self, s):
        impact = self.vy
        self.air = False
        self.on = s
        self.vy = 0
        self.vx *= 0.15
        k = clamp(impact / (self.G * 0.35), 0.3, 1.6)
        self.sy.v -= 3.0 * k
        self.sx.v += 2.0 * k
        if impact > self.G * 0.25:
            self.dust(int(3 + 4 * k))

    # ------------------------------------------------------------------ movement primitives (generators)
    def wait(self, dur, anim=None):
        if anim:
            self.set_anim(anim)
        end = self.now + dur
        while self.now < end:
            yield

    def grounded(self):
        while self.air or self.drag:
            yield

    def set_anim(self, a):
        if a != self.anim:
            self.anim = a

    def steer(self, gx, run=False):
        dt = 1 / 60
        dx = gx - self.x
        vmax = self.run_speed if run else self.walk_speed
        acc = (7.0 if run else 4.0) * self.H
        self._steered = True
        desired = sgn(dx) * min(vmax, math.sqrt(2 * acc * 0.8 * abs(dx)))
        self.vx += clamp(desired - self.vx, -acc * dt * 1.6, acc * dt * 1.6)
        if abs(dx) > 3:
            self.facing = sgn(dx)

    def stop(self):
        self.vx = 0

    def travel(self, tx, target=None, run=False, budget=25.0):
        """Walk/run/jump to x=tx on `target` (None = current surface). Returns True on arrival."""
        end = self.now + budget
        H, m = self.H, self.margin
        if not self.air and not self.drag and self.cur_anim in (
                'sit_purr', 'sit_curious', 'sit_beg', 'groom', 'scratch', 'yawn', 'purr', 'tilt', 'dizzy', 'box'):
            yield from self.wait(random.uniform(0.18, 0.3), 'stand')    # get up first
        self.set_anim('stand')
        while self.now < end:
            if self.air or self.drag:
                yield
                continue
            cur = self.on
            if cur is None:
                yield
                continue
            if target is not None:
                target = self.world.refresh(target, tx)
                if target is None:
                    self.stop(); yield; return False
            if target is None or target.id == cur.id or (target.hwnd and target.hwnd == cur.hwnd):
                gx = clamp(tx, cur.x1 + m, cur.x2 - m)
                if abs(gx - self.x) < 5 and abs(self.vx) < H * 0.3:
                    self.stop(); return True
                self.steer(gx, run)
                yield
                continue
            lx = clamp(tx, target.x1 + m, target.x2 - m)
            if target.y < cur.y - 4:     # up
                if cur.y - target.y > self.max_jump_h:
                    self.stop(); yield; return False
                take = clamp(lx, cur.x1 + m, cur.x2 - m)
                if abs(take - lx) > self.max_jump_dx:
                    self.stop(); yield; return False
                if abs(take - self.x) > 6 or abs(self.vx) > H * 0.4:
                    self.steer(take, run)
                    yield
                    continue
                yield from self.wait(random.uniform(0.15, 0.5), 'look_up')  # size up the jump
                yield from self.jump_to(lx, target.y)
            else:                        # down
                if cur.x1 + m <= lx <= cur.x2 - m:
                    left = (lx - cur.x1) < (cur.x2 - lx)
                    edge = cur.x1 + m if left else cur.x2 - m
                    land = edge + (-1 if left else 1) * 1.2 * H
                else:
                    edge = cur.x1 + m if lx < cur.x1 else cur.x2 - m
                    land = lx if abs(lx - edge) <= self.max_jump_dx else edge + sgn(lx - edge) * 1.5 * H
                if abs(edge - self.x) > 6 or abs(self.vx) > H * 0.4:
                    self.steer(edge, run)
                    yield
                    continue
                yield from self.jump_to(land, target.y, ignore=cur)
        self.stop()
        yield
        return False

    def jump_to(self, tx, ty, ignore=None, crouch=0.18, extra=None):
        self.stop()
        if abs(tx - self.x) > 3:
            self.facing = sgn(tx - self.x)
        self.set_anim('crouch')
        yield from self.wait(crouch)
        x0, y0 = self.x, self.y
        top = min(y0, ty) - (extra if extra is not None else (0.45 * self.H + 0.12 * abs(tx - x0)))
        vy0 = -math.sqrt(2 * self.G * max(1.0, y0 - top))
        tu = -vy0 / self.G
        td = math.sqrt(2 * max(1.0, ty - top) / self.G)
        self.launch((tx - x0) / (tu + td), vy0, ignore)
        while self.air:
            yield
        yield from self.wait(0.14, 'land')

    def leap_at(self, px, py):
        """Pounce so that the top of the arc reaches (px, py)."""
        self.stop()
        self.facing = sgn(px - self.x) or self.facing
        x0, y0 = self.x, self.y
        top = min(py + self.H * 0.55, y0 - self.H * 0.4)
        top = max(top, y0 - self.max_jump_h)
        vy0 = -math.sqrt(2 * self.G * max(1.0, y0 - top))
        tu = -vy0 / self.G
        self.launch(clamp((px - x0) / tu, -self.H * 9, self.H * 9), vy0, None)
        caught = False
        while self.air:
            if math.hypot(self.cur_x - self.x, self.cur_y - (self.y - self.H * 0.6)) < self.H * 0.7:
                caught = True
            yield
        yield from self.wait(0.14, 'land')
        return caught

    def face_cursor(self):
        if abs(self.cur_x - self.x) > self.H * 0.3:
            self.facing = sgn(self.cur_x - self.x)

    def random_spot(self, s):
        m = self.margin
        if s.x2 - s.x1 < 2 * m:
            return (s.x1 + s.x2) / 2
        for _ in range(6):
            x = random.uniform(s.x1 + m, s.x2 - m)
            if abs(x - self.x) > self.H * 1.2:
                return x
        return random.uniform(s.x1 + m, s.x2 - m)

    # ------------------------------------------------------------------ behaviors
    def b_arrive(self):
        yield from self.grounded()
        yield from self.wait(0.4, 'land')
        self.say('mew!')
        yield from self.wait(1.2, 'sit_curious')
        yield from self.b_stretch()

    def b_sit(self):
        yield from self.grounded()
        if self.anim.startswith('sit_') and random.random() < 0.7:
            pose = self.anim
        else:
            pose = random.choice(['sit_purr', 'sit_curious', 'sit_beg', 'sit_purr'])
        self.set_anim(pose)
        end = self.now + random.uniform(4, 10)
        look_t = 0
        while self.now < end:
            look_t -= 1 / 60
            if look_t <= 0:
                look_t = random.uniform(1.0, 2.5)
                if self.now - self.cursor_last_move < 2 and random.random() < 0.7:
                    self.face_cursor()
                elif random.random() < 0.25:
                    self.facing = -self.facing
            yield

    def b_watch_cursor(self):
        yield from self.grounded()
        self.set_anim('sit_curious')
        end = self.now + random.uniform(3, 7)
        while self.now < end:
            self.face_cursor()
            if random.random() < 0.003:
                self.say('?')
            yield

    def b_groom(self):
        yield from self.grounded()
        yield from self.wait(random.uniform(0.6, 1.2), 'sit_purr')
        yield from self.wait(random.uniform(3, 7), 'groom')
        yield from self.wait(random.uniform(0.5, 1.5), 'sit_purr')

    def b_scratch(self):
        yield from self.grounded()
        yield from self.wait(random.uniform(1.4, 2.6), 'scratch')
        yield from self.wait(0.6, 'sit_purr')

    def b_stretch(self):
        yield from self.grounded()
        yield from self.wait(2.2, 'stretch')
        yield from self.wait(0.5, 'sit_purr')

    def b_yawn(self):
        yield from self.grounded()
        yield from self.wait(1.9, 'yawn')
        yield from self.wait(1.0, 'sit_purr')

    def b_wander(self):
        yield from self.grounded()
        cur = self.on
        if cur is None:
            return
        r = random.random()
        target = cur
        if r < 0.25 and cur.hwnd:
            target = self.world.floor_at(self.x) or cur        # hop back down
        elif r < 0.4 and len(self.world.floors) > 1 and not cur.hwnd:
            target = random.choice(self.world.floors)
        x = self.random_spot(target)
        run = abs(x - self.x) > self.H * 7 and random.random() < 0.5
        yield from self.travel(x, target, run=run)
        if random.random() < 0.6:
            yield from self.wait(random.uniform(1.5, 4), random.choice(['sit_purr', 'sit_curious']))

    def b_explore(self):
        """Jump up onto a window's title bar and sit there for a while."""
        yield from self.grounded()
        cur = self.on
        cands = [w for w in self.world.windows if not cur or w.id != cur.id]
        cands = [w for w in cands if cur and (cur.y - w.y) <= self.max_jump_h]
        if not cands:
            yield from self.b_wander(); return
        w = random.choice(cands)
        ok = yield from self.travel(self.random_spot(w), w, run=random.random() < 0.4)
        if ok:
            if random.random() < 0.5:
                yield from self.wait(1.2, 'sit_curious')
            yield from random.choice([self.b_sit, self.b_groom, self.b_watch_cursor])()

    def b_zoomies(self):
        yield from self.grounded()
        self.say('!')
        for _ in range(random.randint(2, 4)):
            cur = self.on
            if cur is None:
                yield from self.grounded(); continue
            if self.world.windows and random.random() < 0.35:
                w = random.choice(self.world.windows)
                yield from self.travel(self.random_spot(w), w, run=True, budget=6)
            else:
                yield from self.travel(self.random_spot(cur), cur, run=True, budget=5)
            if random.random() < 0.4:
                yield from self.jump_to(self.x + self.facing * self.H * 1.2, self.y, extra=self.H * 1.0)
        yield from self.wait(1.0, 'sit_beg')

    def b_chase_tail(self):
        yield from self.grounded()
        yield from self.wait(0.5, 'sit_curious')
        self.set_anim('run_inplace')
        end = self.now + random.uniform(2.0, 3.5)
        flip = 0
        while self.now < end:
            flip -= 1 / 60
            if flip <= 0:
                flip = 0.28
                self.facing = -self.facing
            yield
        self.say('?')
        yield from self.wait(1.6, 'dizzy')

    def b_pounce_spot(self):
        yield from self.grounded()
        yield from self.wait(random.uniform(0.6, 1.2), 'sit_curious')
        yield from self.wait(random.uniform(0.7, 1.4), 'stalk')
        tx = self.x + self.facing * self.H * random.uniform(1.2, 2.2)
        cur = self.on
        if cur:
            tx = clamp(tx, cur.x1 + self.margin, cur.x2 - self.margin)
        yield from self.jump_to(tx, self.y, crouch=0.06, extra=self.H * 0.6)
        yield from self.wait(0.5, 'swat')
        yield from self.wait(1.5, 'sit_beg')

    def b_box(self):
        yield from self.grounded()
        yield from self.wait(0.25, 'crouch')
        self.sy.v -= 2
        self.dust(4)
        self.set_anim('box')
        end = self.now + random.uniform(6, 14)
        while self.now < end:
            if random.random() < 0.004:
                self.facing = -self.facing
            yield
        yield from self.b_leave_box()

    def b_leave_box(self, surprised=False):
        if surprised:
            self.say('!')
        self.dust(4)
        yield from self.jump_to(self.x + self.facing * self.H * 0.9, self.y, crouch=0.05, extra=self.H * 0.8)
        yield from self.wait(1.0, 'sit_curious')

    def b_butterfly(self):
        yield from self.grounded()
        l, t, r, b = self.world.bounds
        side = random.choice((-1, 1))
        sx = clamp(self.x + side * self.H * 5, l + self.H, r - self.H)
        self.butterfly.spawn(sx, self.y - self.H * 2.5)
        yield from self.wait(0.4, 'sit_curious')
        self.say('!')
        end = self.now + random.uniform(18, 30)
        bf = self.butterfly
        while self.now < end and bf.active:
            # watch it
            for _ in range(random.randint(30, 90)):
                self.facing = sgn(bf.x - self.x) or self.facing
                self.set_anim('sit_curious')
                yield
            # chase underneath
            cur = self.on
            if cur is None:
                yield from self.grounded(); continue
            yield from self.travel(bf.x, cur, run=True, budget=2.0)
            if self.air:
                yield from self.grounded()
            height = self.y - bf.y
            if abs(bf.x - self.x) < self.H * 2.5 and 0 < height < self.max_jump_h * 0.8:
                yield from self.wait(random.uniform(0.4, 0.9), 'stalk')
                self.facing = sgn(bf.x - self.x) or self.facing
                px, py = bf.x + bf.vx * 0.25, bf.y + bf.vy * 0.25
                yield from self.leap_swat(px, py)
        bf.flee()
        yield from self.wait(0.3, 'sit_curious')
        give_up = self.now + 7
        while bf.active and self.now < give_up:
            self.facing = sgn(bf.x - self.x) or self.facing
            yield
        self.say(random.choice(['?', 'mew']))
        yield from self.wait(1.5, 'sit_beg')

    def leap_swat(self, px, py):
        self.stop()
        x0, y0 = self.x, self.y
        top = max(min(py + self.H * 0.5, y0 - self.H * 0.4), y0 - self.max_jump_h)
        vy0 = -math.sqrt(2 * self.G * max(1.0, y0 - top))
        tu = -vy0 / self.G
        self.launch(clamp((px - x0) / tu, -self.H * 8, self.H * 8), vy0, None)
        bf = self.butterfly
        while self.air:
            if bf.active and not bf.fleeing and math.hypot(bf.x - self.x, bf.y - (self.y - self.H * 0.7)) < self.H * 0.6:
                # it gets away just in time
                bf.vy -= self.H * 6
                bf.vx += sgn(bf.x - self.x) * self.H * 4
                bf.retarget = 0.6
            yield
        yield from self.wait(0.14, 'land')
        yield from self.wait(0.35, 'swat')

    def b_chase_cursor(self, dur):
        yield from self.grounded()
        self.face_cursor()
        self.say('!')
        yield from self.wait(0.5, 'stalk')
        end = self.now + dur
        leap_cd = 0.0
        while self.now < end:
            if self.now - self.cursor_last_move > 4.0:
                break   # toy stopped moving: boring
            if self.air:
                yield; continue
            cx, cy = self.cur_x, self.cur_y
            dx = cx - self.x
            height = self.y - cy
            leap_cd -= 1 / 60
            if abs(dx) < self.H * 2.2 and -self.H * 0.2 < height < self.max_jump_h * 0.85 and leap_cd <= 0:
                yield from self.wait(random.uniform(0.15, 0.45), 'stalk')
                self.face_cursor()
                caught = yield from self.leap_at(self.cur_x, self.cur_y)
                leap_cd = random.uniform(0.6, 1.4)
                if caught:
                    self.spawn_hearts(1)
                    yield from self.wait(0.4, 'swat')
                continue
            target = self.world.surface_under(cx, cy)
            ok = yield from self.travel(cx, target, run=True, budget=0.35)
            if not ok and target is not None and self.on is not None and target.id != self.on.id:
                # can't get up there: wait underneath and stare at it
                yield from self.travel(cx, self.on, run=True, budget=0.35)
                self.face_cursor()
                yield from self.wait(0.3, 'look_up')
            if abs(dx) < self.H * 0.4:
                self.face_cursor()
                self.set_anim('sit_beg')
                yield
        self.say(random.choice(['mew', '♪', '?']))
        yield from self.wait(1.2, 'sit_beg')
        if random.random() < 0.5:
            yield from self.b_groom()

    def b_come(self):
        yield from self.grounded()
        target = self.world.surface_under(self.cur_x, self.cur_y - self.H * 0.2)
        yield from self.travel(self.cur_x, target, run=True, budget=15)
        self.face_cursor()
        self.say('mew!')
        yield from self.wait(2.5, 'sit_beg')

    def b_react(self):
        yield from self.grounded()
        self.face_cursor()
        choice = random.choice(['mew', 'purr', 'curious', 'hop', 'beg', 'purr'])
        if choice == 'mew':
            self.say(random.choice(['mew!', 'mrrp', 'meow~', 'nya']))
            self.sy.v += 1.2
            yield from self.wait(1.6, 'sit_beg')
        elif choice == 'purr':
            self.spawn_hearts(3)
            yield from self.wait(2.4, 'purr')
        elif choice == 'curious':
            self.say('?')
            yield from self.wait(2.0, 'tilt')
        elif choice == 'hop':
            self.say('!')
            yield from self.jump_to(self.x, self.y, crouch=0.05, extra=self.H * 0.7)
            yield from self.wait(1.0, 'sit_curious')
        else:
            self.say('♪')
            yield from self.wait(2.0, 'sit_beg')

    def b_pet(self):
        yield from self.grounded()
        was_sleeping = self.sleeping
        self.sleeping = False
        self.spawn_hearts(4)
        self.say('purr~' if random.random() < 0.5 else '♥')
        start = self.now
        end = start + 3.2
        # keeps purring as long as you keep stroking it (up to half a minute)
        while self.now < end or (self.now - self.last_rub < 0.7 and self.now - start < 30):
            self.set_anim('purr')
            self.purr_until = self.now + 0.25          # kept alive only while this loop runs
            if random.random() < 0.03:
                self.spawn_hearts(1)
            yield
        if was_sleeping:
            self.purr_until = self.now + 2.5           # purrs a little longer as it dozes off again
            yield from self.b_sleep(skip_walk=True)
        else:
            yield from self.wait(0.8, 'sit_purr')

    def b_annoyed(self):
        yield from self.grounded()
        self.say('hss!')
        self.sx.v += 2
        yield from self.wait(0.5, 'stalk')
        cur = self.on
        if cur:
            away = -sgn(self.cur_x - self.x) or random.choice((-1, 1))
            x = clamp(self.x + away * self.H * random.uniform(5, 9), cur.x1 + self.margin, cur.x2 - self.margin)
            yield from self.travel(x, cur, run=True, budget=4)
        self.facing = sgn(self.cur_x - self.x) or self.facing
        yield from self.wait(1.0, 'sit_curious')
        yield from self.b_groom()

    def b_after_throw(self, speed):
        yield from self.grounded()
        if speed > self.H * 8:
            self.say('!!')
            yield from self.wait(0.5, 'land')
            yield from self.wait(1.0, 'scratch')
        yield from self.wait(1.0, 'sit_curious')

    def b_sleep(self, skip_walk=False):
        yield from self.grounded()
        if not skip_walk:
            floor = self.world.floor_at(self.x, self.y)
            if self.on is not None and floor is not None and self.on.id != floor.id:
                yield from self.travel(self.x, floor, budget=12)   # head down to the taskbar
            if self.on is not None:
                x = clamp(self.x + random.uniform(-2, 2) * self.H, self.on.x1 + self.margin, self.on.x2 - self.margin)
                yield from self.travel(x, self.on, budget=6)
            yield from self.wait(1.8, 'yawn')
            # circle around before lying down
            for _ in range(2):
                self.facing = -self.facing
                yield from self.wait(0.35, 'sit_purr')
        self.sleeping = True
        self.set_anim('sleep')
        zt = 0
        min_end = self.now + random.uniform(*NAP_MINUTES) * 60
        snoozed = False
        while self.sleeping:
            zt -= 1 / 60
            if zt <= 0:
                zt = random.uniform(1.1, 1.8)
                self.spawn_z()
            if self.now > min_end and self.energy >= 99.5:
                if not snoozed and random.random() < SNOOZE_CHANCE:
                    snoozed = True                                  # just five more minutes...
                    min_end = self.now + random.uniform(2, 5) * 60
                else:
                    break
            yield
        self.sleeping = False
        yield from self.b_wake()

    def b_wake(self, grumpy=False):
        self.sleeping = False
        yield from self.grounded()
        if grumpy:
            self.say('...?')
        yield from self.wait(1.8, 'yawn')
        yield from self.wait(2.0, 'stretch')
        yield from self.wait(0.8, 'sit_purr')
        if random.random() < 0.6:
            yield from self.wait(random.uniform(2, 4), 'groom')

    # ------------------------------------------------------------------ particles
    def say(self, text):
        self.particles = [p for p in self.particles if p.kind != 'bubble']
        kind = 'mark' if text in ('!', '!!', '?', '♪', '♥') else 'bubble'
        self.particles.append(Particle(kind, self.x + self.facing * self.H * 0.25, self.y - self.H * 1.15,
                                       0, -self.H * (0.25 if kind == 'bubble' else 0.6),
                                       life=1.6 if kind == 'bubble' else 1.2, text=text))

    def spawn_hearts(self, n):
        for i in range(n):
            p = Particle('heart', self.x + random.uniform(-0.35, 0.35) * self.H, self.y - self.H * random.uniform(0.85, 1.05),
                         random.uniform(-0.15, 0.15) * self.H, -self.H * random.uniform(0.45, 0.7),
                         life=random.uniform(1.4, 2.0), size=random.uniform(0.8, 1.1))
            p.age = -i * 0.25
            self.particles.append(p)

    def spawn_z(self):
        fx = self.facing
        self.particles.append(Particle('z', self.x + fx * self.H * -0.15, self.y - self.H * 0.75,
                                       self.H * 0.12 * -fx, -self.H * 0.3, life=2.6, size=random.uniform(0.8, 1.1)))

    def dust(self, n):
        for _ in range(n):
            d = random.choice((-1, 1))
            self.particles.append(Particle('dust', self.x + d * random.uniform(0.1, 0.4) * self.H, self.y - 2,
                                           d * random.uniform(0.4, 1.0) * self.H, -random.uniform(0.05, 0.3) * self.H,
                                           life=random.uniform(0.35, 0.6), size=random.uniform(0.6, 1.0)))

    def update_particles(self, dt):
        alive = []
        for p in self.particles:
            p.age += dt
            if p.age < 0:
                alive.append(p); continue
            if p.age >= p.life:
                continue
            if p.kind == 'z':
                p.x += (p.vx + math.sin(p.age * 3 + p.seed) * self.H * 0.1) * dt
            elif p.kind == 'heart':
                p.x += (p.vx + math.sin(p.age * 4 + p.seed) * self.H * 0.2) * dt
            else:
                p.x += p.vx * dt
            p.y += p.vy * dt
            if p.kind in ('mark', 'bubble'):
                p.vy *= math.exp(-dt * 5)
            if p.kind == 'dust':
                p.vx *= math.exp(-dt * 4)
            alive.append(p)
        self.particles = alive

    # ------------------------------------------------------------------ animation
    def resolve_anim(self):
        if self.drag:
            return 'dangle'
        if self.air:
            return 'air'
        sp = abs(self.vx)
        was_run = self.cur_anim == 'run'
        if sp > (1.1 if was_run else 1.8) * self.H:
            return 'run'
        if sp > (0.04 if self.cur_anim in ('walk', 'run') else 0.12) * self.H:
            return 'walk'
        return self.anim

    def tail_frame(self, pose, t, period, blink_ok=True):
        a = self.assets.img
        n = 10
        idx = int((t / period) * n) % n
        if blink_ok and self.now < self.blink_until and f'{pose}_blink_tail' in a:
            return f'{pose}_blink_tail'
        if blink_ok and self.now >= self.next_blink and idx in (0, 5) and f'{pose}_blink_tail' in a:
            self.trigger_blink()
            return f'{pose}_blink_tail'
        name = f'{pose}_tail_{idx}'
        return name if name in a else pose

    def trigger_blink(self):
        self.blink_until = self.now + 0.13
        self.next_blink = self.now + (random.uniform(0.25, 0.4) if random.random() < 0.2 else random.uniform(2.5, 6.0))

    def blinky(self, pose):
        if self.now < self.blink_until:
            return pose + '_blink'
        if self.now >= self.next_blink and pose + '_blink' in self.assets.img:
            self.trigger_blink()
            return pose + '_blink'
        return pose

    def compose(self, dt):
        H = self.H
        a = self.resolve_anim()
        if a != self.cur_anim:
            self.cur_anim_prev = self.cur_anim
            self.cur_anim = a
            self.anim_t = 0.0
        else:
            self.anim_t += dt
        t = self.anim_t
        T = self.now
        tgt_sx = tgt_sy = 1.0
        tgt_rot = 0.0
        tgt_oy = 0.0
        add_sy = add_rot = add_oy = add_sx = 0.0
        pivot = 0.0
        breathe = math.sin(T * 2 * math.pi / 2.8)

        if a.startswith('sit_') or a in ('purr', 'tilt', 'look_up', 'dizzy'):
            pose = {'sit_purr': 'purr', 'sit_curious': 'curious', 'sit_beg': 'beg', 'purr': 'purr',
                    'tilt': 'curious', 'look_up': 'curious', 'dizzy': 'curious'}[a]
            frame = self.tail_frame(pose, T, 2.6 if pose != 'beg' else 1.6)
            add_sy = 0.012 * breathe
            if a == 'purr':
                add_oy = math.sin(T * 60) * 0.004           # purring rumble
                add_sy += 0.02 * math.sin(T * 4)
            elif a == 'tilt':
                tgt_rot = 9 * math.sin(min(1, t * 2) * math.pi / 2)
            elif a == 'look_up':
                tgt_rot = 7
            elif a == 'dizzy':
                add_rot = 7 * math.sin(T * 7)
        elif a == 'groom':
            frame = self.tail_frame('groom', T, 3.0, blink_ok=False)
            add_rot = 2.5 * math.sin(T * 2 * math.pi * 1.6)
            add_oy = -0.008 * abs(math.sin(T * 2 * math.pi * 1.6))
        elif a == 'walk':
            self.walk_phase += dt * abs(self.vx) / (0.62 * H)
            frame = f'walk_{int(self.walk_phase * 8) % 8}'
            add_oy = -0.018 * abs(math.sin(self.walk_phase * 2 * math.pi))
            add_rot = 1.2 * math.sin(self.walk_phase * 2 * math.pi)
        elif a in ('run', 'run_inplace'):
            sp = abs(self.vx) if a == 'run' else self.run_speed * 0.8
            self.walk_phase += dt * sp / (1.25 * H)
            ph = self.walk_phase * 2 * math.pi
            frame = f'run_{int(self.walk_phase * 6) % 6}'
            add_oy = -0.07 * max(0.0, math.sin(ph))
            add_rot = 6 * math.sin(ph + 0.6)
            add_sx = 0.05 * math.sin(ph)
            add_sy = -0.04 * math.sin(ph)
            pivot = 0.35
            if a == 'run_inplace':
                add_rot += 8 * math.sin(T * 9)
        elif a == 'air':
            frame = 'run_1' if self.vy < 0 else 'run_4'
            ang = math.degrees(math.atan2(-self.vy, abs(self.vx) + H * 2.0))
            tgt_rot = clamp(ang * 0.6, -30, 30)
            pivot = 0.4
            tgt_sy = 1.06 if self.vy < 0 else 1.0
            tgt_sx = 0.96 if self.vy < 0 else 1.0
        elif a == 'stand':
            frame = self.blinky('pounce')
            add_sy = 0.01 * breathe
        elif a == 'crouch':
            frame = 'pounce'
            tgt_sy, tgt_sx = 0.84, 1.08
        elif a == 'land':
            frame = 'pounce'
        elif a == 'stalk':
            frame = 'pounce'
            tgt_sy, tgt_sx = 0.8, 1.06
            add_rot = 3.5 * math.sin(T * 2 * math.pi * 3.2)   # butt wiggle
            pivot = 0.0
        elif a == 'stretch':
            frame = self.blinky('pounce')
            k = math.sin(clamp(t / 2.0, 0, 1) * math.pi)       # ease in, hold, release
            k = min(1.0, k * 1.6)
            tgt_sx = 1 + 0.26 * k
            tgt_sy = 1 - 0.2 * k
            tgt_rot = -7 * k
            if t > 0.3 and t < 1.6 and random.random() < 0.02:
                pass
        elif a == 'swat':
            frame = 'curious'
            add_rot = -12 * math.exp(-t * 6) * math.sin(t * 30)
        elif a == 'yawn':
            frame = 'sleepy'
            k = math.sin(clamp(t / 1.8, 0, 1) * math.pi)
            tgt_sy = 1 + 0.07 * k
            tgt_sx = 1 - 0.03 * k
            tgt_rot = 4 * k
        elif a == 'sleep':
            idx = int(T / 0.55) % 6
            frame = f'sleep_{idx}'
            tgt_oy = 0.035      # snuggle down into the taskbar
        elif a == 'scratch':
            frame = 'scratch'
            add_rot = 2.2 * math.sin(T * 2 * math.pi * 7)
            add_oy = 0.006 * math.sin(T * 2 * math.pi * 7)
        elif a == 'box':
            frame = self.blinky('box')
            add_oy = 0.01 * breathe
        elif a == 'dangle':
            frame = self.blinky('beg')
            tgt_sy = 1.07
            add_rot = 2.0 * math.sin(T * 5)
            pivot = 0.92
        else:
            frame = 'purr'

        if a not in ('dangle',):
            self.rot.target = tgt_rot
        self.sx.target, self.sy.target, self.oy.target = tgt_sx, tgt_sy, tgt_oy
        for sp in (self.sx, self.sy, self.rot, self.oy):
            sp.step(dt)

        # ---- pose / direction changes become short eased transitions
        new_dir = self.facing if self.facing else self.draw_facing
        if self.cur_frame is not None:
            g_old, g_new = group_of(self.cur_frame), group_of(frame)
            if g_old != g_new:
                self.start_transition(g_old, g_new, a)
            elif new_dir != self.draw_facing and NATIVE.get(g_new, 0) != 0:
                self.trans = dict(prev=self.cur_frame, prev_dir=self.draw_facing, t=0.0,
                                  dur=0.16 if a not in ('run', 'run_inplace') else 0.1, kind='turn')
        self.draw_facing = new_dir
        self.cur_frame = frame
        self.pivot_y = pivot
        tmul_sx = 1.0
        if self.trans:
            tr = self.trans
            tr['t'] += dt
            e = clamp(tr['t'] / tr['dur'], 0, 1)
            bump = math.sin(math.pi * e)                 # 0 -> 1 -> 0
            ease = e * e * (3 - 2 * e)
            k = tr['kind']
            if k == 'rise':                              # getting up onto four paws
                add_sy -= 0.06 * (1 - ease)
                add_sx += 0.03 * (1 - ease)
            elif k == 'settle':                          # sitting back down
                add_sy -= 0.045 * bump
                add_rot += 2.5 * bump
            elif k == 'lie':                             # lying down / getting up from a nap
                add_sy -= 0.05 * bump
            elif k == 'turn':                            # turning around
                tmul_sx = 1 - 0.18 * bump
                add_oy -= 0.012 * bump
            elif k == 'soft':
                add_sy -= 0.02 * bump
            if e >= 1:
                self.trans = None
        params = (tmul_sx * (self.sx.x + add_sx), self.sy.x + add_sy, self.rot.x + add_rot, self.oy.x + add_oy)

        L = self.layer
        L.fill(0)
        p = QPainter(L)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QPointF(self.W_win / 2, self.H_win - H * 0.06)
        if self.trans:
            # cross-dissolve: the old pose stays solid for the first part and then fades,
            # the new pose fades in on top, so the cat never turns see-through
            e = clamp(self.trans['t'] / self.trans['dur'], 0, 1)
            old_a = 1.0 if e < 0.3 else max(0.0, 1 - (e - 0.3) / 0.6)
            new_a = clamp(e / 0.6, 0, 1)
            new_a = new_a * new_a * (3 - 2 * new_a)
            self.draw_frame(p, self.trans['prev'], base, params, old_a, self.trans['prev_dir'])
            self.draw_frame(p, frame, base, params, new_a, self.draw_facing)
        else:
            self.draw_frame(p, frame, base, params, 1.0, self.draw_facing)
        p.end()

    SIT_FAMILY = {'purr', 'curious', 'beg', 'groom', 'scratch', 'sleepy'}
    STAND_FAMILY = {'pounce', 'chase'}

    def start_transition(self, g_old, g_new, a):
        fam = lambda g: 'sit' if g in self.SIT_FAMILY else 'stand' if g in self.STAND_FAMILY else g
        fo, fn = fam(g_old), fam(g_new)
        if a in ('air', 'land', 'crouch') or self.cur_anim_prev in ('air',):
            kind, dur = 'soft', 0.07                 # fast action: keep it snappy
        elif 'sleep' in (fo, fn):
            kind, dur = 'lie', 0.42
        elif fo == 'sit' and fn == 'stand':
            kind, dur = 'rise', 0.14
        elif fo == 'stand' and fn == 'sit':
            kind, dur = 'settle', 0.16
        elif fo == fn == 'stand':
            kind, dur = 'soft', 0.1                  # walk <-> run
        elif a == 'dangle' or self.drag:
            kind, dur = 'soft', 0.1
        else:
            kind, dur = 'soft', 0.15
        self.trans = dict(prev=self.cur_frame, prev_dir=self.draw_facing, t=0.0, dur=dur, kind=kind)

    def draw_frame(self, p, name, base, params, opacity, face):
        if opacity <= 0.004:
            return
        im, anchor, native = self.assets.get(name)
        if im is None:
            return
        sx, sy, rot, oy = params
        H = self.H
        mirror = 1.0 if native == 0 else face * native   # flip art to face the current direction
        dir_ = face or 1
        piv = self.pivot_y * H
        p.save()
        p.setOpacity(opacity)
        p.translate(base.x(), base.y() + oy * H)
        p.translate(0, -piv)
        p.rotate(-rot * dir_)
        p.translate(0, piv)
        p.scale(sx * mirror, sy)
        p.drawImage(QPointF(-anchor.x(), -anchor.y()), im)
        p.restore()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, e):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        # soft contact shadow
        if not self.air and not self.drag and self.cur_anim != 'sleep':
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 34))
            w = self.H * 0.75 * self.sx.x
            p.drawEllipse(QRectF(self.W_win / 2 - w / 2, self.H_win - self.H * 0.06 - self.H * 0.045, w, self.H * 0.09))
        p.drawImage(0, 0, self.layer)
        ox, oy = self.pos().x(), self.pos().y()
        for pt in self.particles:
            if pt.age < 0:
                continue
            self.draw_particle(p, pt, pt.x - ox, pt.y - oy)
        p.end()

    def draw_particle(self, p, pt, x, y):
        H = self.H
        k = pt.age / pt.life
        alpha = clamp(min(pt.age / 0.15, (1 - k) / 0.3), 0, 1)
        p.save()
        p.setOpacity(alpha)
        if pt.kind == 'heart':
            s = H * 0.13 * pt.size * (0.6 + 0.4 * min(1, pt.age * 4))
            path = heart_path(x, y, s)
            p.setPen(QPen(OUTLINE, max(1.5, H * 0.018)))
            p.setBrush(PINK)
            p.drawPath(path)
        elif pt.kind == 'z':
            sz = H * (0.13 + 0.12 * k) * pt.size
            self.outlined_text(p, 'z' if k < 0.5 else 'Z', x, y, sz, QColor(250, 250, 255))
        elif pt.kind == 'mark':
            pop = 1 + 0.4 * math.exp(-pt.age * 10) * math.sin(pt.age * 30)
            col = PINK if pt.text == '♥' else CREAM
            self.outlined_text(p, pt.text, x, y, H * 0.26 * pop, col)
        elif pt.kind == 'bubble':
            f = QFont('Segoe UI', 10, QFont.Weight.Bold)
            f.setPixelSize(max(9, int(H * 0.13)))
            p.setFont(f)
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(pt.text)
            th = fm.height()
            r = QRectF(x - tw / 2 - H * 0.07, y - th / 2 - H * 0.035, tw + H * 0.14, th + H * 0.07)
            p.setPen(QPen(OUTLINE, max(1.5, H * 0.016)))
            p.setBrush(QColor(255, 252, 245))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
            p.setPen(OUTLINE)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, pt.text)
        elif pt.kind == 'dust':
            r = H * 0.05 * pt.size * (1 + k * 1.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(240, 225, 200, 170))
            p.drawEllipse(QPointF(x, y), r, r * 0.8)
        p.restore()

    def outlined_text(self, p, text, x, y, size, fill):
        f = QFont('Segoe UI Black')
        f.setPixelSize(max(6, int(size)))
        f.setBold(True)
        path = QPainterPath()
        path.addText(0, 0, f, text)
        br = path.boundingRect()
        path.translate(x - br.center().x(), y - br.center().y())
        p.setPen(QPen(OUTLINE, max(1.5, size * 0.12), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(fill)
        p.drawPath(path)

    # ------------------------------------------------------------------ menu
    def build_menu(self, m=None):
        if m is None:
            m = QMenu()
        m.clear()
        name = self.settings.get('name', 'Mochi')
        hdr = m.addAction(f'🐾  {name}  ·  energy {int(self.energy)}%' + ('  ·  napping' if self.sleeping else ''))
        hdr.setEnabled(False)
        m.addSeparator()
        m.addAction('Come here', lambda: self.interrupt(self.b_come(), 'come'))
        m.addAction('Play with a butterfly', lambda: self.interrupt(self.b_butterfly(), 'butterfly'))
        m.addAction('Chase my cursor', lambda: self.interrupt(self.b_chase_cursor(20), 'chase cursor'))
        m.addAction('Hide in a box', lambda: self.interrupt(self.b_box(), 'box'))
        if self.sleeping:
            m.addAction('Wake up', lambda: self.interrupt(self.b_wake(), 'wake'))
        else:
            m.addAction('Nap time', lambda: self.interrupt(self.b_sleep(), 'sleep'))
        m.addSeparator()
        sm = m.addMenu('Size')
        grp = QActionGroup(sm)
        for nm in ('tiny', 'small', 'medium', 'large'):
            act = sm.addAction(nm.capitalize())
            act.setCheckable(True)
            act.setChecked(self.settings['size'] == nm)
            act.triggered.connect(lambda _=False, n=nm: self.set_size(n))
            grp.addAction(act)
        snd = m.addMenu('Sounds (meows && purring)')
        sgrp = QActionGroup(snd)
        for key, label in (('soft', 'Soft'), ('normal', 'Normal'), ('off', 'Off')):
            act = snd.addAction(label)
            act.setCheckable(True)
            act.setChecked(self.settings.get('sound', 'soft') == key)
            act.triggered.connect(lambda _=False, k=key: self.set_sound(k))
            sgrp.addAction(act)
        calm = m.addAction('Calm mode (no chasing or climbing)')
        calm.setCheckable(True); calm.setChecked(self.settings['calm'])
        calm.triggered.connect(lambda v: self.toggle('calm', v))
        climb = m.addAction('Climb onto windows')
        climb.setCheckable(True); climb.setChecked(self.settings['climb'])
        climb.triggered.connect(lambda v: self.toggle('climb', v))
        st = m.addAction('Start with Windows')
        st.setCheckable(True); st.setChecked(startup_enabled())
        st.triggered.connect(lambda v: set_startup(v))
        m.addSeparator()
        m.addAction('Show cat' if self.user_hidden else 'Hide cat', self.toggle_hidden)
        m.addAction('Say goodbye (quit)', QApplication.instance().quit)
        return m

    def show_menu(self, pos):
        self.menu = self.build_menu()
        self.menu.popup(pos)

    def set_sound(self, key):
        self.settings['sound'] = key
        save_settings(self.settings)
        self.meows.last_play = 0
        self.meows.play('mew')            # a sample at the new volume

    def toggle(self, key, v):
        self.settings[key] = bool(v)
        save_settings(self.settings)
        self.world.scan_t = 0

    def toggle_hidden(self):
        self.user_hidden = not self.user_hidden
        self.apply_visibility()


# ============================================================================ startup
def startup_path():
    return os.path.join(os.environ.get('APPDATA', ''), r'Microsoft\Windows\Start Menu\Programs\Startup', 'Desktop Cat.vbs')


def startup_enabled():
    return os.path.exists(startup_path())


def set_startup(on):
    p = startup_path()
    try:
        if on:
            exe = sys.executable
            if exe.lower().endswith('python.exe'):
                exe = exe[:-10] + 'pythonw.exe'
            script = os.path.abspath(__file__)
            with open(p, 'w', encoding='utf-8') as f:
                f.write(f'CreateObject("WScript.Shell").Run """{exe}"" ""{script}""", 0, False\n')
        elif os.path.exists(p):
            os.remove(p)
    except Exception as e:
        log('startup toggle failed', e)


# ============================================================================ main
def main():
    mutex = kernel32.CreateMutexW(None, False, 'Local\\DesktopCatMochiMutex')
    if kernel32.GetLastError() == 183:   # already running
        return
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName('Desktop Cat')
    settings = load_settings()
    cat = Cat(settings)

    icon = QIcon(os.path.join(FRAMES, 'icon.png'))
    app.setWindowIcon(icon)
    tray = QSystemTrayIcon(icon)
    tray.setToolTip(f"{settings.get('name', 'Mochi')} the desktop cat")

    def on_tray(reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            if cat.user_hidden:
                cat.toggle_hidden()
            else:
                cat.interrupt(cat.b_come(), 'come')

    menu = QMenu()
    menu.aboutToShow.connect(lambda: cat.build_menu(menu))
    cat.build_menu(menu)
    tray.setContextMenu(menu)
    tray.activated.connect(on_tray)
    tray.show()
    app._keep = (mutex, tray, menu)
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
