# Lilly — a pixel cat on your taskbar

![Lilly, a pink pixel cat on the taskbar](docs/lilly-hero.png)

Lilly is a tiny pixel-art cat who lives on the taskbar line at the bottom of
your desktop. She has a transparent, borderless, always-on-top window, follows
your cursor **left and right along the taskbar**, plays when you come down to
her level, and clicks through to whatever is underneath everywhere except on
the cat herself.

## Download and run (Windows)

1. **Get the files** — either click **Code → Download ZIP** on
   [github.com/lolo-ikh/Lilly](https://github.com/lolo-ikh/Lilly) and extract
   it, or clone in a terminal:
   ```bat
   git clone https://github.com/lolo-ikh/Lilly.git
   cd Lilly
   ```
2. **Install Python 3.10 or newer** from [python.org/downloads](https://www.python.org/downloads/)
   and tick **“Add python.exe to PATH”** during setup.
3. **Install the dependency** in the Lilly folder:
   ```bat
   python -m pip install -r requirements.txt
   ```
   (To just run Lilly, `python -m pip install PySide6` is enough; Pillow,
   numpy and scipy are only needed by the optional sprite/verification tools.)
4. **Start Lilly** by double-clicking `run.bat` (no console window), or from a
   terminal:
   ```bat
   python main.py
   ```
   No administrator rights or elevation are needed. To see any errors, use
   `run_console.bat`.
5. **Optional — start with Windows:** `python main.py --install-startup`
   (undo with `python main.py --remove-startup`).

First things to try: **single-click** Lilly to pet her, **double-click** her to
open her pink toolbox, or **right-click** her for the flat menu. Drag her along
the taskbar and let go — she always drops back onto the line.

## What she does

- **Lives on the taskbar line**: her feet always rest on the top edge of the
  Windows taskbar (the work-area edge). She never walks up the screen and
  never leaves that line — even while being dragged she drops straight back
  onto it when you let go.
- **Follows the cursor horizontally**: walks when you are close, runs when you
  are far, stops at a configurable gap, then sits and looks up at the pointer.
  Following is not constant — every so often she gets distracted and licks a
  paw, meows, rolls over or just sits, then goes back to following. When the
  cursor is far above her, she ignores it entirely and lives her own life.
- **Playtime**: if the cursor comes down near her height and close by, she may
  pounce, swat, roll over, lick a paw or meow — picked at random with a
  cooldown so she does not loop the same trick.
- **Idle life**: sits, licks a paw, meows, rolls over, looks happy, and falls
  asleep after a long time without mouse movement. Moving the mouse wakes her.
- **Meows** every 30–120 seconds with a little speech bubble (and an optional
  sound if you add one).
- **Click** Lilly → happy animation. **Drag** her anywhere (she snaps back to
  the taskbar on release). **Right-click** for the menu: Follow cursor, Sleep
  now, Roll over, Mute sounds, Quit.
- **Per-pixel click-through**: clicks on transparent pixels go to the window
  below; only painted cat pixels catch the mouse. The speech bubble is
  decorative and does not block clicks.
- **Always on top**: she stays above other applications. Her top-most state is
  re-applied every second in case another app tries to cover her, without
  stealing focus.
- **Low cost**: renders at 30 FPS and only repaints when the frame changes.
- **Pink UI**: her toolbox, menus, dialogs, notes, stats panel and speech
  bubbles all use a soft pink pixel theme. Petting uses the hearts already in
  her happy sprite (no extra drawn hearts).
- **Lilly's toolbox**: double-click her for a small frameless pink popup, or use
  the right-click menu. Every button does its action on a single click (no
  nested menus); the popup flips away from screen edges, closes on click-away or
  Esc, and every action has a matching animation and speech bubble. Lilly stays
  visible on the taskbar throughout.
- **Safe cleanup**: she scans in the background, then shows
  “I can free X: temp files X, Recycle Bin X, browser cache X. Clean?” together
  with a preview list of the exact files to be deleted. Nothing is deleted until
  you press **Clean**; while she eats the files she munches with a little pixel
  crumb effect and finishes happy with “I freed X! Yum!”. Only explicitly
  allowlisted temp/cache folders are considered; personal folders and
  symlink/junction escapes are refused, recent files are skipped, and every
  deletion is logged to `logs/cleanup.log`. The master switch is
  `cleanup.enabled`.
- **Focus timer**: focus and break lengths, optional Pomodoro (long break every
  4 rounds), and idle reminders (default every 45 min) are configurable. Lilly
  sleeps quietly during focus, shows the countdown in her bubble/tooltip, then
  wakes, meows and says “Break time!” with a sound. Finished sessions count
  toward her stats.
- **Quick helpers**: full-screen or drag-selected screenshots open in a pink
  preview window so you can see the image first, then choose **Save**,
  **Save & open folder**, or **Don't save**. Saving writes to
  `Pictures\Lilly Screenshots\` and copies to the clipboard; discarding writes
  nothing and Lilly stays right there on the taskbar. She hides herself only
  during the actual grab and flashes like a camera when she saves. Quick notes
  autosave to `notes\notes.md` with a new-note button and a recent list. Three
  harmless favourites (Downloads, Notepad, example.com) open from the
  toolbox/menu.
- **A tiny stats game**: Happiness, Hunger (fullness) and Energy are saved in
  `data\stats.json`, decay gently while she runs and only a little while she is
  closed (never to zero). Pet her for the happy sprite's hearts and purrs; good habits feed her —
  cleanup, free disk, a fresh restart, a healthy/plugged-in battery and focus
  sessions. “Feed me” explains it; the stats window shows pixel-style bars,
  mood, day streak and totals. Her idle actions shift with her mood, but she
  never guilt-trips.

## Controls

| Action | Result |
| --- | --- |
| Left-click Lilly | Pets her: happy wiggle (her sprite's own hearts), purr and a `pets` count |
| Double-click Lilly | Opens Lilly's pink toolbox (a drag never counts as a click) |
| Left-drag Lilly | Moves her; she drops back onto the taskbar on release |
| Right-click Lilly | Flat pink menu with every action plus Follow cursor / Sleep now / Roll over / Mute sounds / Quit |
| Move the mouse | She wakes up and follows left/right |
| Move the mouse down near her | She plays (pounce, swat, roll over, …) |
| Toolbox / menu → Clean up | Background scan, file preview dialog, then real deletion after **Clean** with a munching effect |
| Toolbox / menu → Focus / break / stop | Focus timer, short break or stop; optional Pomodoro long breaks |
| Toolbox / menu → Screenshot / Select region | Pink preview with Save / Save & open folder / Don't save (Esc cancels); Lilly stays visible either way |
| Toolbox / menu → Notes | Always-on-top pink autosaving notepad |
| Toolbox / menu → Favorites | Direct buttons for each configured folder/app/site |
| Toolbox / menu → Stats / Feed me | Pink stats panel or the feeding explanation |

## Launch at login (Windows)

```bat
python main.py --install-startup
```

This adds a `Lilly` value to
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` pointing at
`pythonw.exe main.py`. To undo it:

```bat
python main.py --remove-startup
```

Alternatively, put a shortcut to `run.bat` (or `pythonw.exe main.py`) in
`shell:startup`.

## Configuration

Everything lives in `config.json`. The loader merges your file over the
built-in defaults, so you only need the keys you want to change.

| Key | Meaning |
| --- | --- |
| `name` | Display name used for the window title and menu (default `Lilly`) |
| `sheet` | Source sprite sheet used by the slicer |
| `frames_dir` | Where sliced frames are read from |
| `frame_width`, `frame_height` | Size of each sliced frame (default 64×64) |
| `scale` | Display scale, may be fractional (default 2.0) |
| `magenta`, `magenta_tolerance` | Background colour and removal tolerance |
| `sheet_columns`, `sheet_rows` | Reference grid drawn on `tools/debug_grid.png` |
| `animations` | Per-animation `frames`, `fps`, `loop`, optionally `mirror_of` |
| `behavior.fps` | Overlay update rate (30) |
| `behavior.taskbar_offset` | Raise the taskbar line by this many pixels (default 0) |
| `behavior.follow_gap` | She stops this far from the cursor (horizontal) |
| `behavior.follow_height` | Ignore the cursor when it is higher than this above the taskbar |
| `behavior.play_radius` | Cursor within this horizontal/vertical distance counts as playtime |
| `behavior.play_chance` | Chance per update to start playing when you are in range |
| `behavior.play_cooldown_min/max` | Seconds between play actions |
| `behavior.walk_distance` | Above this distance she runs instead of walking |
| `behavior.walk_speed`, `run_speed` | Movement speeds in pixels/second |
| `behavior.idle_after` | Seconds of stillness before idle actions start |
| `behavior.sleep_after` | Seconds of stillness before sleeping |
| `behavior.idle_action_min/max` | Delay range between idle actions |
| `behavior.distract_min/max` | Seconds between distractions while following |
| `behavior.pounce_speed` | Mouse speed that triggers a pounce |
| `behavior.meow_min` / `meow_max` | Meow timer range |
| `bubble.texts`, `bubble.duration` | Speech bubble words and lifetime |
| `sound.muted`, `sound.volume`, `sound.files` | Optional meow sound |
| `sound.purr_volume`, `sound.purr_files`, `sound.alert_volume` | Purr and timer-alert volumes/files |
| `interaction.double_click_ms`, `stats.pet_cooldown_seconds` | Click/double-click timing and pet cooldown |
| `cleanup.enabled` | Master switch for all cleanup actions |
| `cleanup.min_file_age_hours` | Skip files modified more recently than this (default 24) |
| `cleanup.log_file` | Every deleted path and size is appended here |
| `cleanup.targets` | Enable `temp`, `recycle_bin`, `windows_temp`, `browser_cache` |
| `cleanup.allowlist` | Explicit `{name, path, kind}` roots; personal folders/links are refused |
| `focus.focus_minutes`, `short_break_minutes`, `long_break_minutes`, `long_break_every` | Timer durations and Pomodoro cadence |
| `focus.pomodoro`, `focus.focus_seconds`, `focus.break_seconds` | Pomodoro mode and short test overrides |
| `focus.reminders_enabled`, `reminder_interval_minutes`, `reminders` | Idle PC-use reminders |
| `helpers.screenshot_dir`, `notes_dir` | Output folders (`~` and `%VARS%` are expanded) |
| `favorites` | `{name, path_or_url}` entries shown in toolbox/menu |
| `stats.decay_per_hour`, `max_away_hours`, `min_value`, `thresholds` | Gentle decay, away cap and never-zero floor |
| `stats.feed_amount`, `feed_cooldown_hours`, `pet_gain` | Feeding rewards and cooldowns |
| `stats.check_interval_minutes` | How often healthy-habit feeding is checked |

`scale` is real-valued. The frames are 64×64 with transparent padding, and the
normal standing pose has 37 rows of visible pixels (sitting-up ~45). At the
default `scale: 2.0` that is about **74 logical / 111 physical pixels** tall on
a 150% DPI screen — i.e. ~110 px on screen as displayed. `python
tools/measure_cat.py` prints the measured frame bounds, off-palette pixels and
the scale needed for a 110 px cat. Scaling is nearest-neighbour, so pixels
stay crisp.

The sheet's source frames are drawn facing left. Lilly uses one walk and one
run animation for both directions and mirrors them at render time according to
the direction she is moving, so her face always points the way she goes. No
separate left-facing rows are needed in the sheet.

### Adding a new animation

1. Add a new row at the bottom of `sprites/spritesheet.png` (one animation per
   row, frames left to right, same style and magenta background).
2. Add an entry to `animations` in `config.json` **after** the existing rows,
   with the correct `frames`, `fps` and `loop`. Row order in the config must
   match row order in the sheet.
3. Re-slice:

   ```bat
   python tools/slice_sprites.py
   ```

4. Play it from code with `brain.play("my_animation")` — see
   `pet/behavior.py` for where idle and play actions are chosen.

## Sprite sheet and the slicer

The sheet is one animation per row, background magenta (`#FF00FF`, although
this sheet uses a near-magenta that the slicer matches with a tolerance).

`tools/slice_sprites.py` and `pet/palette.py`:

- look for black grid lines first (this sheet has none);
- fall back to content-aware detection: find row bands from a horizontal
  projection, split tall bands at their emptiest line, and group connected
  components into frames (keeping detached hearts / "Z" marks with their cat);
- remove **every** magenta and pink-purple shade, not only pixels close to the
  background colour. Detection combines a permissive RGB distance with a
  hue/green-channel test, which catches the dark anti-aliased fringe that a
  plain distance test leaves behind;
- protect Lilly's real pinks (nose, inner ears, tongue, hearts): they have a
  healthy green channel and are excluded by the green-ratio test;
- de-fringe the silhouette: semi-magenta blend pixels next to transparency are
  recoloured from their nearest clean neighbour, or cleared when there is no
  clean neighbour;
- report magenta-ish pixels left per animation (the slicer prints a table and
  warns if any remain — it should always be 0);
- scale every frame to `frame_width × frame_height` with nearest-neighbour,
  align all frames to a common feet baseline and centre the body;
- write `sprites/frames/<animation>/frame_NN.png` and
  `sprites/frames/layout.json`;
- write `tools/debug_grid.png` with the reference grid, detected bands and
  the box used for every frame.

The actual detected counts in the supplied sheet are:

| Row | Animation | Frames |
| --- | --- | --- |
| 1 | `idle_sit` | **6** (the original spec said 4) |
| 2 | `walk_right` | 6 |
| 3 | `run_right` | 6 |
| 4 | `roll_over` | 8 |
| 5 | `meow` | 4 |
| 6 | `sleep` | 4 |
| 7 | `lick_paw` | 6 |
| 8 | `pounce` | 6 |
| 9 | `happy` | 4 |
| 10 | `sit_look_up` | 2 |

The last content band on the sheet contains the four `happy` frames and the
two `sit_look_up` frames side by side; the slicer splits it using the expected
counts from `config.json`. The `idle_sit` row really contains six frames, so
`config.json` uses six — update the counts if you replace the sheet.

If a frame or a whole animation is missing, the app draws a coloured
placeholder square with a `?` and reports the missing animation on startup.

## Sound

A soft, short `sounds/meow.wav` is included (generated locally by
`tools/make_meow.py`, no downloads) so she makes a quiet sound out of the box.
Its waveform is low-level and `sound.volume` in `config.json` applies another
0.2 multiplier by default. Drop in your own `sounds/meow.wav` or
`sounds/meow.mp3` to replace it. Muting is available from the right-click menu
and via `sound.muted` in `config.json`.

## Project layout

```
main.py                 entry point, startup helpers, --selftest
config.json             user configuration
pet/
  config.py             defaults + deep merge
  palette.py            magenta/fringe detection + de-fringing
  sprites.py            loading, mirroring, nearest-neighbour scaling, placeholders
  behavior.py           taskbar-bound following, playtime, idle actions, sleep
  cleanup.py            allowlist-only scan/clean engine with reparse/personal-folder guards
  focus.py              focus/break timer, Pomodoro rounds and idle reminders
  helpers.py            screenshots, region overlay, notes and favourites
  stats.py              stats store and the pixel-style stats window
  toolbox.py            toolbox popup and cleanup confirmation dialog
  theme.py              shared pink UI palette and stylesheets
  logutil.py            friendly error logging to logs/lilly.log
  sound.py              optional QtMultimedia / winsound meow, purr and alert playback
  window.py             transparent always-on-top window, painting, taskbar line, Win32 hit testing
sprites/
  spritesheet.png       source sheet
  frames/               sliced frames + layout.json
sounds/                 optional meow.wav / meow.mp3
docs/
  lilly-hero.png        hero picture used at the top of this README
tools/
  slice_sprites.py      sheet slicer + debug_grid.png
  preview_frames.py     builds tools/preview.png (contact sheet of all animations)
  make_meow.py          generates the quiet fallback sounds/meow.wav
  measure_cat.py        frame bounds / palette / on-screen height measurements
  verify_offscreen.py   renders every animation without opening a window
  verify_interaction.py click / drag / bubble / taskbar / play-zone check
  live_test.py          launches the app and checks real Windows window flags + hit testing
run.bat                 start without a console
run_console.bat         start with a console (useful for errors)
```

## Verification

```bat
python tools/slice_sprites.py
python tools/measure_cat.py
python tools/verify_offscreen.py
python tools/verify_interaction.py
python tools/live_test.py
python -m unittest discover -s tests -v
python main.py --selftest
```

`tests/test_features.py` covers the cleanup allowlist, personal-folder refusal,
symlink/junction escape refusal, age filter, focus timer, stats
decay/persistence and notes autosave. `tests/test_ui_pink.py` checks the pink
theme, direct toolbox buttons, cleanup preview, no extra drawn hearts, and that
Lilly stays visible after a screenshot. The cleanup scan can also be run read-only
from a Python prompt with `CleanupManager(load_config()).scan()` — it never
deletes.

`tools/slice_sprites.py` checks that every animation frame has zero
magenta-ish pixels left. `verify_offscreen.py` checks that every animation
loads, every frame has visible pixels and no magenta survived, and that Lilly
starts on the taskbar line. `verify_interaction.py` posts real Win32 mouse
messages to the window and checks clicks, dragging (and the drop back onto the
taskbar), the speech bubble, horizontal following, the play zone and waking
from sleep. `live_test.py` launches the app and verifies the always-on-top,
borderless, layered window plus per-pixel click-through. `--selftest` cycles
all animations headlessly and exits. Set `LILLY_STATE_LOG=<path>` to get a
per-tick trace (`state`, animation, mirror/facing, position, taskbar line,
cursor, bubble) used by the desktop checks.

## Notes and troubleshooting

- **Nothing visible?** Run `python tools/slice_sprites.py`; if frames are
  missing the app still runs with placeholder squares and prints which
  animations are missing.
- **Purple or pink fringes around Lilly?** Re-run the slicer. It removes all
  magenta shades and de-fringes the outline, and prints a per-animation count;
  the count should be 0.
- **Clicks land on the desktop instead of the cat (or vice versa)?** The
  window uses `WM_NCHITTEST` + `HTTRANSPARENT` and converts physical screen
  pixels to Qt logical pixels, so it works at 125%/150% scaling and on
  mixed-DPI multi-monitor setups. Only non-transparent cat pixels are
  clickable.
- **She is on the wrong line or away from the taskbar.** Lilly is anchored to
  the work-area bottom of the screen under her current X position, i.e. the
  top edge of a bottom taskbar. With a taskbar on the left, right or top she
  uses the bottom of the usable desktop instead. Adjust
  `behavior.taskbar_offset` to move the line up (positive) or down (negative).
- **She does not follow when the cursor is high above her.** That is
  intentional; raise `behavior.follow_height` to make her react from farther
  up.
- **She never plays.** Lower `behavior.play_radius`, raise `play_chance`, or
  check `play_cooldown_min/max`. She needs the cursor near the taskbar line
  (not just anywhere on screen) to consider it playtime.
- **No meow sound?** That is the default. Add `sounds/meow.wav` and check
  `sound.muted` is `false`.
- **Higher/lower resolution sprite?** Change `scale` (display) and/or
  `frame_width`/`frame_height` (slicing), then re-slice.
- **Windows only.** The window shell uses Win32 hit testing; the behaviour and
  sprite code is otherwise portable, and there is a `setMask` fallback for
  non-Windows platforms.
