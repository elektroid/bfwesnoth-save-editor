# bwes-editor

A desktop save-game editor for **Battle for Wesnoth** (1.18 and later), on Linux.

- Saves are usually under `~/.config/wesnoth-<version>/saves/*.gz` (here: `/home/bozo/.config/wesnoth-1.18/saves/`)
- Game source (C++ engine, Python WML tools) can be read through the local `game-source-symlink` (→ `../wesnoth`, master / 1.19-dev). It is a **reference only**: do not load game data from it at runtime, because its unit stats can differ from the 1.18 saves.
- The installed game (used at runtime) is at `/usr/share/games/wesnoth/1.18/`, with binary `wesnoth-1.18` (1.18.7).

## Goals

Launch the editor, then:

### Browse saves

- Find every `~/.config/wesnoth-1.*/saves` directory and allow custom paths in settings
- List saves with campaign, scenario, kind (start / mid / replay), turn, difficulty, leader, gold, and modified date
- Group by campaign and sort by date, like the game's own Load dialog
- Search and filter by campaign, scenario, or kind

### View saves

- Show campaign, scenario, difficulty, game version, current turn / turn limit
- List sides: controller, gold, income, team, recruit list
- List units for each side, split between **on map** and **recall list**: name, type, level, HP, XP, moves, traits, statuses
- Unit detail panel with a team-colored sprite and portrait
- Mini hex map (mid-scenario saves only) showing terrain colors and unit positions

### Edit saves (start-of-scenario and mid-scenario saves; replays are view-only)

- Gold, income, current turn, turn limit
- Unit stats and traits: HP, XP, moves, name, statuses (poisoned, slowed…), add or remove traits
- Roster: change a unit's type or force a level-up, add or delete units, move units between the map and the recall list
- Save overwrites the original after making a timestamped backup; Save As writes a new file

### Out of scope for v1

- Editing campaign `[variables]` and a raw WML tree editor (possible later)
- Windows and macOS (keep the code portable, but don't test or package for them)
- Editing replays (playback would go out of sync)

## Tech decisions

- **Language:** Python ≥ 3.11, managed with **uv** (`uv sync`, `uv run …`)
- **GUI:** PySide6 (Qt 6), a good fit for the KDE/Wayland desktop. Depend on `PySide6-Essentials` (Core/Gui/Widgets/Svg), not the `PySide6` meta-package, which pulls in WebEngine and grows the venv from 275 MB to 700 MB.
- **License:** GPL-2.0-or-later, the same as Wesnoth, so we can adapt its code (e.g. `data/tools/wesnoth/wmlparser3.py`, color-range logic). Keep upstream copyright notices on anything adapted.
- **Tooling:** ruff (lint and format) and pytest
- **Layout:** `src/bwes_editor/` (all of v1 is implemented):
  - `wml/`: lossless WML parser and writer, compressed file I/O, atomic writes (no preprocessor, which saves never need)
  - `gamedata/`: finds the install, preprocesses and caches unit types and terrain, resolves images, team colors, race name generators
  - `model/`: Save / Side / Unit domain objects over the WML tree, effective-stat computation (`stats.py`), hex geometry (`hexgrid.py`), all edit operations
  - `saves/`: save discovery, summaries (with a JSON cache), backup and write
  - `ui/`: PySide6 widgets (`mainwindow`, `browser`, `foldpanel`, `editor`, `unitpanel`, `mapview`, `dialogs`); slow work runs off the GUI thread via `ui/tasks.run_async`. The save list sits in a `FoldablePanel` (folds to a strip; state kept in QSettings `window/saves_folded` and `window/saves_width`).
  - `ui/mapview.py`: `HexMapView` paints and hit-tests the map; `MapPane` wraps it in a scroll area and owns zoom (fit mode by default; every vertical wheel event and a pinch zoom around the cursor, Shift+wheel scrolls sideways; don't try to tell mice from touchpads by `pixelDelta()`/`phase()`, some X11 mouse drivers report pixel deltas). In the view, a left drag that starts on a unit of an editable save moves it (with auto-scroll near the edges); any other drag pans. Wheel and gesture events are handled in an event filter on both the view and the viewport and must be `accept()`ed, or Qt propagates them to the parent and they act twice. Never let an exception escape `paintEvent` with a painter still active: it segfaults.
  - `app.py`: the `bwes-editor` entry point
- **Testing:** UI tests run with `QT_QPA_PLATFORM=offscreen`. `tests/test_engine.py` (opt-in, `BWES_ENGINE_TESTS=1`) edits a copy of a real mid-scenario save, loads it in the real game headless (`SDL_VIDEODRIVER=offscreen`, private `--userdata-dir` under `~/.cache/bwes-editor/engine-test-userdata`, a Lua `preload` event printing units with `std_print`) and compares every unit with our computation. The SDL `dummy` video driver does not work; the first run builds the game cache (~2 min).
- Wesnoth deletes old autosaves while it runs, so real-save tests must tolerate a file vanishing between collection and run.

## Save format: facts verified against 1.18.7 saves and engine source

**Container.** Gzip (level 9) of plain-text WML. The engine also reads `.bz2` and uncompressed files (`src/save_index.cpp: read_save_file`), so we must too.

**Save kinds.** Detect them the same way `extract_summary_from_config` does in `src/save_index.cpp`:

| Kind | Marker | Where the editable state lives |
| --- | --- | --- |
| Start-of-scenario | `[carryover_sides_start]`, no `[snapshot]` | `[carryover_sides_start][side]` (gold, units = recall list), `next_scenario=` |
| Mid-scenario (auto/manual) | `[snapshot]` with `[side]` children | `[snapshot]`: `turn_at=` (current turn), `turns=` (limit, `-1` = none), `[side]`, `map_data=` |
| Replay | non-empty `[replay]`, no snapshot `[side]` | read-only; `[replay_start]` + `[replay][command]…` |

Mid-scenario saves *also* contain `[replay_start]` and `[replay]` (the history up to now). Edit only `[snapshot]`, and leave those two untouched.

**Units.**

- A `[unit]` under `[side]` **without `x`/`y`** is on the recall list. With `x`/`y` it is on the map.
- `unit::write` (`src/units/unit.cpp`) only writes stats that **differ from the unit type** (`get_attr_changed`). `max_hitpoints`, `max_experience`, `level`, `max_moves`, `[attack]`, etc. are usually missing. To display effective stats we need the unit type from game data plus `[modifications]` (`[trait]`, `[object]`, `[advancement]` with `[effect]`s).
- On load, `unit::init` calls `advance_to(type)`, which rebuilds the unit from its type and re-applies `[modifications]`. Then the explicit `max_hitpoints` / `max_moves` / `max_experience` from the save override the result. So a raw override sticks, but it is lost on the next level-up. Persistent changes belong in `[modifications]`.
- Units carry an `underlying_id`. A new unit must use the global counter `next_underlying_unit_id` (in `[snapshot]` or `[carryover_sides_start]`) and increment it.

**Writing WML** (implemented in `src/bwes_editor/wml/`, mirroring the **1.18.7** `src/serialization/{tokenizer,parser}.cpp`. Read them with `git -C game-source-symlink show 1.18.7:<path>`, because master's serializer has changed since):

- Tab indentation. `"` is escaped as `""`. Multi-line values are kept verbatim. A translatable part is written `_"…"`, preceded by `#textdomain <domain>` at column 0 when its domain differs from the writer's current one (initially `wesnoth`). Multi-part values end each line with a space and `+`, and indent continuation lines one extra tab.
- Attributes are sorted *only* in chunks the engine writes from a `config`. `[statistics]` is streamed with `write_key_val`, so its attributes are in code order and can come *after* child tags. Duplicate keys also exist: the top level has `version=` twice. So the tree (`wml.Tag.items`) keeps attributes and tags **interleaved in original order, duplicates included**, and the writer never re-sorts. `Tag.set()` inserts a *new* key in sorted position.
- The engine re-types a value on assignment, and only strings stay quoted (`wml/values.py`, from `config_attribute_value::operator=`). Values we set are spelled the same way.
- Textdomain state: the engine *writer* restarts at `wesnoth` for every `write_child()` chunk, while the *reader* keeps one continuous state. We use one continuous state (the reader's view). When the engine's reset makes it repeat a `#textdomain` line for a domain already in effect (seen first in an `[snapshot]` of EI-Soradoc), the parser marks that part (`Part.repeat_domain`) and the writer repeats the line, so such files still round-trip exactly.
- **Round-trip test** (`tests/test_roundtrip_saves.py`): parse then write every save in `~/.config/wesnoth-*/saves` (plus `$BWES_SAVE_DIRS`) and expect identical text after decompression. It currently passes for 18 saves from 1.18.7 and 15 from 1.16.11.

**Save index.** `~/.config/wesnoth-<ver>/save_index` caches the summaries shown in the Load dialog. It rebuilds an entry whenever the file mtime changes, so the editor never needs to touch it.

## Game data (runtime)

- Find installs through the binaries on `PATH` (`wesnoth`, `wesnoth-1.NN`): `--version`, `--data-path` (e.g. `/usr/share/games/wesnoth/1.18`, printed without a newline) and `--userdata-path` (`~/.config/wesnoth-1.18`). Add-ons live in `<userdata>/data/add-ons` (`~/.config/wesnoth-<ver>/data/add-ons`). Pick the install matching the save's `version=` series, else the newest one with a warning (e.g. 1.16 saves with 1.18 data).
- Unit types use macros, so preprocess them with the matching binary: `wesnoth-1.18 --preprocess <data>/data/core/units.cfg <outdir>`, which takes about 1 s and yields 308 `[unit_type]`. Cache the result in `~/.cache/bwes-editor/<version>/`. Campaign-specific unit types (e.g. `Dacyn L2`) live in `data/campaigns/<Campaign>/units`, so preprocess with the campaign define (`campaign_define=` in the save) as well.
- Wesnoth's own cache (`~/.config/wesnoth-<ver>/cache/cache-v<ver>-<hash>.gz`) is fully preprocessed plain WML, but it is hash-named and may be missing. Use it only as a fallback.
- Images resolve against binary paths: `data/core/images/`, the campaign's `images/`, and add-ons. Sprites are PNG and portraits are often `.webp`. Image paths can carry IPF suffixes such as `~RC(magenta>red)`.
- Alliances: sides sharing any id in the comma-separated `team_name=` are allies; an empty `team_name` means the side number (`team.cpp`: `calculate_is_enemy`, `team_info::read`). `Side.relation` gives player / ally / enemy as seen from the human side(s).
- Team colors: `~RC(magenta>X)` maps the `[color_palette] magenta=` palette onto `[color_range] id=X` (`data/core/team-colors.cfg`). Port the algorithm from `src/color_range.cpp` (`recolor_range`).
- Mini-map colors: the engine looks up a terrain's `id` in the same `[color_range]` table (`src/minimap.cpp`). Terrain codes in `map_data=` (`Gg`, `Re^Gvs`, `1 Ke` = side-1 keep) map to ids through `[terrain_type] string=`.
- Start-of-scenario saves have no `map_data`, so no mini-map is shown for them. `map_data` includes a 1-hex border, so save coordinates `x,y` index `rows[y][x]` directly. Even save columns (odd 0-based columns) are drawn half a hex lower (`model/hexgrid.py`).
- Translatable names can carry a context prefix (`female^Mage`, `race+female^Dwarf`): display only what follows the last `^`, as `sgettext` does (`gamedata.ui_text`). Female units use a trait's `female_name=`.
- `[race]` has no `name=`: its display name is `male_name=` (or `plural_name=`). Unit names come from `<gender>_name_generator=` / `name_generator=` (a small context-free grammar, ported) or else the `<gender>_names=` / `names=` list (the engine builds a Markov chain from it; we pick from the list). Undead, bats, horses and similar races have no names.

## Conventions

- Never write to a save without first copying the original to the backup folder (`~/.local/share/bwes-editor/backups/<timestamp>/<name>.gz`).
- Treat every save as untrusted input: a parse error must show a message, never crash or partially overwrite.
- Tests that need real saves skip when none exist. Small anonymised fixtures go in `tests/fixtures/`.
