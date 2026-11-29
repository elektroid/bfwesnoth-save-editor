# bwes-editor

A desktop save-game editor for [Battle for Wesnoth](https://www.wesnoth.org/).

You can browse your saves, open one to see the turn, sides, gold and units, and edit them: top up gold, heal or rename units, add or remove traits, level units up, change your recall list.

> **Status:** v0.1, usable. Every feature below works. Each save tested so far reads and writes back byte-for-byte, and edited saves have been checked by loading them in Wesnoth 1.18.7 itself. Back up anything you care about anyway: the editor does it for you (see below).

## Features

**Browse saves**

- Finds your Wesnoth save folders automatically (`~/.config/wesnoth-1.*/saves`); add more under **Settings ▸ Save folders…**
- Lists saves with scenario, kind, turn, leader, gold, difficulty, date and game version, grouped by campaign with the most recently played first
- Filter by text (campaign, scenario, leader, file name…) and by kind
- Stays up to date while you play: new saves appear and deleted autosaves vanish by themselves (also checked when you switch back to the editor); the ⟳ button or **F5** refreshes by hand

**View a save**

- Campaign, scenario, difficulty, game version, current turn and turn limit
- Every side with its controller, gold, income bonus, villages and recruits
- Units on the map and on the recall list: type, level, HP, XP, moves, traits, statuses, attacks and abilities
- Each unit's side at a glance: a badge in its team color saying whether it is yours, an ally or an enemy
- Team-colored unit sprites and portraits, taken from your installed game
- A zoomable hex map with terrain, villages (in their owner's color) and units (mid-scenario saves)

**Edit a save**

- Gold, income bonus, current turn, turn limit
- Unit name, HP, XP, moves (and their maximums), statuses (poisoned, slowed, petrified, unhealable, invulnerable, guardian), traits
- Level a unit up (choosing the advancement, or an after-max-level advancement), change its type, add new units (with random traits and names, like recruiting), delete units
- Move units on the map by dragging them, send them to the recall list, or place recall-list units on the map

### Which saves can be edited?

Wesnoth writes three kinds of save file:

| Kind | Example file | Editable? |
| --- | --- | --- |
| Start of scenario | `EI-Northern Outpost.gz` | Yes: carryover gold and recall list |
| Mid-scenario (autosave or manual) | `EI-Northern Outpost-Auto-Save12.gz` | Yes: the full live game state |
| Replay | `EI-The Escape Tunnel replay 20261101-230038.gz` | View only. Editing a replay breaks it: playback goes out of sync. |

### Your saves are backed up

Before it overwrites a save, the editor copies the original to `~/.local/share/bwes-editor/backups/<timestamp>/` (**File ▸ Open backups folder**). **Save As** writes a new file, which shows up as a separate entry in the game's Load dialog.

## Using it

```sh
uv run bwes-editor                 # browse all your saves
uv run bwes-editor path/to/save.gz # open one directly
```

1. Pick a save on the left. A mid-scenario save (an autosave, or one you saved during play) holds the full game state, so it is usually the one you want.
2. Choose a side, then a unit in the **Units** tab or on the **Map** tab, and change it in the panel on the right. The panel shows the unit's side in its team color, and whether it is your side, an ally or an enemy. On the map, the selected unit's hex is filled with its team color.
   - On the map, click a unit to select it and **drag it to another hex to move it**. While you drag, the target hex turns green, or red with the reason when the unit can't go there (occupied, impassable). Dragging near the edge scrolls the map, and **Esc** cancels.
   - Right-click a hex to move the selected unit there or to place a unit from the recall list. **Shift+click** an empty hex also moves the selected unit there.
   - The **mouse wheel** or a **touchpad pinch** zooms around the cursor. Drag empty ground, use the scrollbars or **Shift+wheel** to move the map. The map opens fitted to the pane; the bar above it shows the zoom level and has **Fit** (`0`, `Ctrl+0`) and **1:1**, the game's own size (`1`, `Ctrl+1`). `+` and `-` zoom as well.
   - The **«** button above the save list (or **F9**) folds it into a strip at the left edge, to give the editor the whole window. Click the strip to unfold it. Dragging the divider all the way left folds it too.
3. **Ctrl+S** saves. Then, in Wesnoth, open **Load Game** and load that save.

Changes to a save don't reach a game that is already running a scenario. Load the edited save from the game's Load dialog; Wesnoth notices the changed file without a restart.

A few things to know:

- **Maximums:** changing a unit's max HP, XP or moves stores an override that the game keeps only until the unit's next level-up. To change a unit permanently, give it a trait or level it up instead.
- **Older saves:** a save from an older Wesnoth version (for example 1.16) opens with the installed game's unit data and a warning, because stats can differ between versions. Values already stored in the save are kept as they are.
- **No game installed:** the editor still opens saves, but without unit types and images you can only edit gold, turns, HP/XP/moves and statuses.

## Requirements

- Linux (the code is meant to be portable, but only Linux is tested)
- Python 3.11 or newer and [uv](https://docs.astral.sh/uv/)
- An installed copy of **Battle for Wesnoth 1.18 or later**. The editor reads unit types, terrain and images from it, and uses its `wesnoth` binary to preprocess game data. Tested with 1.18.7 from the distribution package (`/usr/share/games/wesnoth/1.18`).

## Getting started

```sh
git clone <repo-url> bwes-editor
cd bwes-editor
uv sync            # creates .venv and installs PySide6 + dev tools
uv run bwes-editor
```

The first save you open from a campaign takes a few seconds while the game data is preprocessed. After that it's cached.

## Paths

| What | Where |
| --- | --- |
| Save folders | `~/.config/wesnoth-<version>/saves/`, plus any added under **Settings ▸ Save folders…** |
| Game install | found through the `wesnoth` / `wesnoth-<version>` binary on your `PATH` (its `--data-path`) |
| Add-ons | `~/.config/wesnoth-<version>/data/add-ons/` |
| Game-data cache | `~/.cache/bwes-editor/<version>/` |
| Backups | `~/.local/share/bwes-editor/backups/` |

The `XDG_CONFIG_HOME`, `XDG_CACHE_HOME` and `XDG_DATA_HOME` variables are honored.

## How it works

A Wesnoth save is a gzip-compressed text file in **WML** (Wesnoth Markup Language), the same format the game's own data is written in:

```text
version="1.18.7"
campaign="Eastern_Invasion"
label="EI-Northern Outpost"
[snapshot]
	turn_at=12
	turns=20
	[side]
		gold=33
		side=1
		[unit]
			experience=14
			hitpoints=36
			id="Mage-158"
			name="Rotharvan"
			type="White Mage"
			x=15
			y=19
			...
		[/unit]
	[/side]
[/snapshot]
```

To keep saves small, Wesnoth only stores what differs from the unit type. That's why the save above has no `max_hitpoints`. The editor fills in the missing stats from the unit types in your installed game, preprocessed by the game's own binary and cached, and applies traits and other modifications the same way the engine does.

The editor's WML writer copies the engine's output format exactly: tabs, attribute order, `#textdomain` markers, and the original quoting. Opening and saving a file without changing anything gives back the identical file, so your edits are the only difference.

## Development

```sh
uv sync                 # install runtime + dev dependencies
uv run pytest           # run tests (UI tests run offscreen)
uv run ruff check .     # lint
uv run ruff format .    # format
```

Some tests use your real saves and installed game, and skip when either is missing. One opt-in test edits a copy of a mid-scenario save, loads it in the real game (headless, with a private user-data folder), and compares every unit's stats with the editor's:

```sh
BWES_ENGINE_TESTS=1 uv run pytest tests/test_engine.py -v
```

Layout:

```text
src/bwes_editor/
  wml/        lossless WML parser and writer, compressed file I/O
  gamedata/   game install detection, preprocessing, unit types, terrain, images, team colors
  model/      Save / Side / Unit objects, effective-stat computation, edits
  saves/      save discovery, summaries, backup and write
  ui/         PySide6 interface
  app.py      entry point
tests/
```

To read the Wesnoth engine source while developing, put a checkout next to this repo and link it. The link is git-ignored:

```sh
git clone https://github.com/wesnoth/wesnoth.git ../wesnoth
ln -s ../wesnoth/ game-source-symlink
```

[`CLAUDE.md`](CLAUDE.md) has detailed notes on the save format, checked against the engine source.

## License

GPL-2.0-or-later, the same as Battle for Wesnoth. See [LICENSE](LICENSE).

This is an independent fan project. It is not affiliated with or endorsed by the Battle for Wesnoth project. It ships no game assets: it reads images and data from your own installation of the game.
