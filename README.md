# Mochi, a desktop cat for Windows

A little orange cat that lives on your Windows desktop. It walks along the taskbar, climbs onto window
title bars, naps, grooms, hides in a box, chases butterflies and your cursor, and reacts when you click,
pet or pick it up. It stays on top of everything, has no visible app window, never takes keyboard focus,
and lets your clicks pass straight through to whatever is underneath.

<p align="center">
  <img src="docs/on_window.png" height="300" alt="Mochi sitting on top of a Notes window">
  <img src="docs/butterfly.gif" height="300" alt="Mochi playing with a butterfly on the taskbar">
</p>

## Gallery

| Walking the taskbar | Being petted | Hiding in a box |
|:---:|:---:|:---:|
| <img src="docs/walking.png" width="260" alt="Walking"> | <img src="docs/petting.png" width="230" alt="Petted, with hearts"> | <img src="docs/box.png" width="230" alt="In a cardboard box"> |
| **Napping on the taskbar** | **Picked up by the scruff** | |
| <img src="docs/sleeping.png" width="260" alt="Sleeping with Zs"> | <img src="docs/picked_up.png" width="200" alt="Dangling from the cursor"> | |

Animation cycles, generated from single poses of the sprite sheet:

| Walk | Gallop | Sleeping, breathing | Tail sway |
|:---:|:---:|:---:|:---:|
| ![walk](docs/walk.gif) | ![gallop](docs/run.gif) | ![sleep](docs/sleep.gif) | ![tail](docs/tail.gif) |

## What it does

- **Lives on your desktop.** Walks and runs along the taskbar, jumps up onto the title bars of open
  windows, rides along when you drag a window, and drops down when you close or minimise it.
- **Has moods.** Energy runs down as it plays; it naps on the taskbar when it's tired or when you've been
  away for 4 minutes, with Zs and slow breathing.
  Like any orange cat it loves a nap: naps last 5 to 10 minutes or more, and a tired cat takes about
  10 minutes to recharge.
- **Plays.** Chases its tail, pounces on invisible things, gets the zoomies, plays with a butterfly, and
  stalks your cursor when you wiggle it nearby.
- **Takes care of itself.** Grooms, scratches, stretches, yawns, sits and watches your cursor.
- **Reacts to you.** Clicks, double-clicks, petting, picking it up and throwing it all get a reaction.
- **Stays out of your way.** Calms down while you type, never steals focus, clicks pass through
  everything except the cat itself, and it hides while a full-screen app (video, game, slideshow) is in front.
- **Talks.** A soft meow when you click it and a real purr while you pet it, both synthesized, quiet by
  default, and switchable off.

## Install

Needs Windows 10 or 11 and Python 3.10 or newer.

```powershell
git clone https://github.com/agastasyag/desktop-cat.git
cd desktop-cat
pip install PySide6
pythonw cat.pyw
```

Only one cat runs at a time. Right-click it (or the tray icon) for the menu, including **Say goodbye** to quit.

### Start with Windows

```powershell
.\install_startup.ps1
```

This puts a small `Desktop Cat.vbs` launcher in your Startup folder (`shell:startup`) that starts the cat
hidden, without a console window, when you log in. `.\uninstall_startup.ps1` removes it, and so does
unticking **Start with Windows** in the cat's menu. If Python isn't on your PATH, pass it:
`.\install_startup.ps1 -Python 'C:\path\to\pythonw.exe'`.

## Playing with it

| You do | The cat does |
|---|---|
| Click | Gives a soft meow, then purrs (hearts), tilts its head, hops or begs |
| Click 5 times fast | Gets annoyed ("hss!"), runs off and grooms |
| Double-click, or rub the cursor back and forth over it | Purrs out loud with hearts for as long as you keep stroking it (a quieter purr if it's asleep) |
| Drag | Picks it up by the scruff; let go to drop it or throw it |
| Wiggle the cursor near it | Stalks and pounces on your cursor |
| Click while it sleeps | Wakes up, yawns, stretches |
| Leave the PC alone for 4 minutes | Goes to sleep on the taskbar |
| Right-click the cat or the tray icon | Menu: come here, butterfly, chase, box, nap, size, sounds, calm mode, climbing, start with Windows, hide, quit |
| Left-click the tray icon | The cat comes to your cursor |

Settings (size, calm mode, climbing, sound volume) are saved to `settings.json` next to `cat.pyw`.

## Resource use

<img src="docs/usage.png" width="640" alt="CPU and memory use over one minute">

| | Average | Peak |
|---|---|---|
| CPU, share of the whole PC (12 threads) | 0.38% | 1.04% |
| CPU, share of one core | 4.6% | 12.4% |
| Memory in use (working set) | 77 MB | 77 MB |
| Memory committed (private) | 63 MB | |

Measured on a 12-thread laptop at 1920×1080, 125% scaling, over 60 seconds of normal play.
Run it yourself while the cat is running:

```powershell
.\measure.ps1 60 -Csv usage.csv
python tools/plot_usage.py usage.csv docs/usage.png
```

It stays light because it only ever draws its own small window (about 2.5 cat-heights square), scans
the window layout 4 times a second rather than every frame, and does no work at all between frames.
While it's hidden (full-screen app, or **Hide cat**) the simulation pauses completely.

## How it works

**From one sprite sheet.** Everything starts from a single image with nine poses and a butterfly:

<p align="center"><img src="docs/spritesheet.png" width="560" alt="The source sprite sheet"></p>

`tools/extract.py` cuts the poses out (connected components on the white background, holes filled,
edges un-blended from white so they sit cleanly on any wallpaper). `tools/generate.py` then makes the
frames the sheet doesn't have: blinks (finds the dark eye blobs, paints over them, draws closed lids),
a lying-down sleeping cat built from the purring pose's head, walk and gallop cycles made by warping
the legs of the pouncing and chasing poses, and tail-sway loops.

<p align="center"><img src="docs/poses.png" width="760" alt="All poses; starred ones are generated"></p>

**An invisible window.** The cat is a frameless, translucent, always-on-top Qt window marked
no-activate and tool-window, so it has no taskbar button and never takes focus. Every frame it checks
the alpha of the pixel under the cursor and toggles `WS_EX_TRANSPARENT`: clicks on the cat reach the
cat, clicks one pixel next to it reach the window behind.

**A world made of your windows.** The floor is the top of the taskbar on each monitor. Platforms are the
visible top edges of your open windows (found with `EnumWindows` and DWM frame bounds, with the parts
covered by other windows cut away), so the cat can only stand where it looks like it can.

**A small brain.** Each behaviour (wander, groom, nap, chase, ...) is a Python generator that yields once
per frame, so behaviours compose and can be interrupted cleanly. Movement uses real gravity and
ballistic jumps; springs add squash, stretch and tilt; pose changes cross-dissolve with timing that
depends on the kind of move (rising, settling, lying down, turning).

**Built to keep running.** Full-screen detection works per monitor and also catches exclusive
full-screen games and presentation mode; a mouse release that never arrives (Alt+Tab mid-drag) can't
glue the cat to the cursor; a cat left off-screen after a monitor change is dropped back in; and any
error is written to `cat_errors.log` while the cat resets and carries on.

**Synthesized sounds.** There are no recordings. `tools/make_sounds.py` builds each meow from a harmonic
voice source whose pitch rises and falls, passed through moving formant filters that follow the mouth
opening ("m", "ee", "ow"), with a soft envelope and a little room. The purr is about 26 low buzzes a
second, louder on the out-breath and softer on the in-breath, rendered as a loop that joins without a
click. The purr fades in while you stroke the cat and fades out when you stop.

## Project layout

```
cat.pyw                 the app
assets/raw/             poses cut from the sprite sheet
assets/frames/          poses + generated frames, tray icon
assets/sounds/          meow_*.wav and purr_loop.wav
docs/                   README images
tools/extract.py        sprite sheet -> assets/raw
tools/generate.py       assets/raw -> assets/frames
tools/make_sounds.py    synthesizes assets/sounds
tools/make_docs.py      renders the pose sheet and animation GIFs in docs/
tools/plot_usage.py     charts a measure.ps1 CSV
tools/*.py (others)     development helpers: previews, screenshots, test windows
install_startup.ps1     start with Windows
uninstall_startup.ps1   stop starting with Windows
measure.ps1             CPU and memory sampler
```

## Rebuilding the assets

```powershell
pip install -r requirements.txt
python tools/extract.py Gemini_Generated_Image_4rc71a4rc71a4rc7.png assets/raw
python tools/generate.py assets/raw assets/frames
python tools/make_sounds.py assets/sounds
python tools/make_docs.py docs
```

Want different voices? Drop your own `meow_<anything>.wav` files into `assets/sounds/`, or replace
`purr_loop.wav` with any purr that loops cleanly. Volume is under right-click → **Sounds**.

## Debugging

`python cat.pyw --debug` prints behaviour changes to the console. In debug mode the cat also reads one-line
commands from `debug_cmd.txt` next to `cat.pyw` (for example `state`, `click`, `pet`, `sleep`, `box`,
`butterfly`, `place 800 300`, `fake 900 600 20 40` to simulate a cursor rubbing the cat).
If something goes wrong while the cat runs normally, the error goes to `cat_errors.log` and the cat carries on.
`tools/fswin.py 10` opens a temporary full-screen window to check that the cat and its butterfly hide.

## License

MIT, see [LICENSE](LICENSE).
