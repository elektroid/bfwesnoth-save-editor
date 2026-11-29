# bwes-editor

A desktop save-game editor for [Battle for Wesnoth](https://www.wesnoth.org/).

You can browse your saves, open one to see the turn, sides, gold and units, and edit them: top up gold, heal or rename units, add or remove traits, level units up, change your recall list.

> **Status:** early development. The WML parser and writer are done: they read every save tested so far and write each one back byte-for-byte. The app itself isn't built yet. This README describes the planned v1.

## Features (planned v1)

**Browse saves**

- Finds your Wesnoth save folders automatically (`~/.config/wesnoth-1.18/saves`, and later versions as they come out), with support for custom folders
- Lists saves with campaign, scenario, kind, turn, difficulty, leader, gold and date, grouped by campaign
- Search and filter

**View a save**

- Campaign, scenario, difficulty, game version, current turn and turn limit
- Every side with its controller, gold, income and recruits
- Units on the map and on the recall list: type, level, HP, XP, moves, traits and statuses
- Team-colored unit sprites and portraits, taken from your installed game
- A mini hex map with terrain and unit positions (mid-scenario saves)

**Edit a save**

- Gold, income, current turn, turn limit
- Unit HP, XP, moves, name, statuses and traits
- Change a unit's type or level it up, add or delete units, move units between the map and the recall list

### Which saves can be edited?

Wesnoth writes three kinds of save file:

| Kind | Example file | Editable? |
| --- | --- | --- |
| Start of scenario | `EI-Northern Outpost.gz` | Yes: carryover gold and recall list |
| Mid-scenario (autosave or manual) | `EI-Northern Outpost-Auto-Save12.gz` | Yes: the full live game state |
| Replay | `EI-The Escape Tunnel replay 20261101-230038.gz` | View only. Editing a replay breaks it: playback goes out of sync. |

### Your saves are backed up

Before it overwrites a save, the editor copies the original to `~/.local/share/bwes-editor/backups/<timestamp>/`. **Save As** writes a new file, which shows up as a separate entry in the game's Load dialog. You don't need to restart Wesnoth: its Load dialog notices changed files on its own.

## Requirements

- Linux (the code is meant to be portable, but only Linux is tested)
- Python 3.11 or newer and [uv](https://docs.astral.sh/uv/)
- An installed copy of **Battle for Wesnoth 1.18 or later**. The editor reads unit types, terrain and images from it, and uses its `wesnoth` binary to preprocess game data. Tested with 1.18.7 from the distribution package (`/usr/share/games/wesnoth/1.18`).

## Getting started

```sh
git clone <repo-url> bwes-editor
cd bwes-editor
uv sync            # creates .venv and installs PySide6 + dev tools
uv run bwes-editor # launch the editor (once implemented)
```

## Configuration

The editor detects these paths automatically. They can be overridden in its settings:

| What | Default |
| --- | --- |
| Save folders | `~/.config/wesnoth-<version>/saves/` |
| Game data | `/usr/share/games/wesnoth/<version>/`, `/usr/share/wesnoth/`, `/usr/local/share/wesnoth/` |
| Add-ons | `~/.local/share/wesnoth/<version>/data/add-ons/` |
| Game-data cache | `~/.cache/bwes-editor/<version>/` |
| Backups | `~/.local/share/bwes-editor/backups/` |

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

To keep saves small, Wesnoth only stores what differs from the unit type. That's why the save above has no `max_hitpoints`. The editor fills in the missing stats from the unit types in your installed game, preprocessed by the game's own binary and cached.

The editor's WML writer copies the engine's output format exactly: tabs, attributes in sorted order, `#textdomain` markers, and the original quoting. Opening and saving a file without changing anything gives back the identical file, so your edits are the only difference.

## Development

```sh
uv sync                 # install runtime + dev dependencies
uv run pytest           # run tests
uv run ruff check .     # lint
uv run ruff format .    # format
```

Layout:

```text
src/bwes_editor/
  wml/        lossless WML parser and writer
  saves/      save discovery, kind detection, backup and write
  gamedata/   game install detection, unit types, images, team colors
  model/      Save / Side / Unit objects and effective-stat logic
  ui/         PySide6 interface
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
