# Icy RSG Tracker

A sophisticated tracker for Minecraft 1.16.1 RSG.

It reads the records saved by the [SpeedRunIGT](https://github.com/RedLime/SpeedRunIGT) and [Hermes](https://github.com/DuncanRuns/Hermes) mods, and presents your statistics and run data in a user-friendly, informative way. It isn't a mod, so it can't affect your runs or make them unverifiable.

## Features

- **Dashboard:** nethers per hour, runs played, reset counts, average nether,
  completions, split progression, split times, and latest runs.
- **Runs:** a filterable page of every run, with customizable columns. **View** opens a run's own page.
- **Run page:**
  - each split, compared with your averages
  - segment times
  - key items obtained (blaze rods, pearls, beds, respawn anchors, fire resistance, obsidian)
  - the seed, if you typed `/seed`
  - the seed type (based on MCSR Ranked's seed types)
  - a breakdown of each part of the run (Overworld, Nether, Stronghold, End)
  - a **score**: a fun model's estimate of the seconds lost against a top player on the same seed,
    and a **rank**: the MCSR Ranked rank the run matches
- **Sessions:** trends across sessions (nethers per hour, runs, resets per nether, average split
  times), and each session's timeline on a sessions page.
- **Splits:** one split in depth: distribution, over time, top 10, from the start of the run or from
  the previous split.
- **CSV files** you can open in Excel or Google Sheets (see [Output](#output)).

## Requirements

- Windows.
- Minecraft 1.16.1.
- Mods:
  - **SpeedRunIGT**
  - **Atum** (mostly for world naming)
  - **Hermes** (items, the run breakdown, seed types and scores come from it; the status bar warns
    if the instance doesn't have it)
  - **SeedQueue** (recommended: wall resets are counted from it; without it, there are no wall resets)
- Multi-instance walls aren't supported yet: every instance names its worlds the same way, so their
  runs can't be told apart.
- Prism Launcher and MultiMC instances are found automatically. Other launchers work too: set the
  instance's `.minecraft` folder in Settings.

## Install

1. Download `icy_rsg_tracker.zip` from the [Releases](../../releases) page.
2. Unzip it into a folder of its own (ideally a new folder inside the instance folder). You get
   `icy_rsg_tracker.exe` and an `_internal` folder it needs.
3. Double-click `icy_rsg_tracker.exe`. It opens in your browser at http://127.0.0.1:8765/.
   Windows may warn that the app is unrecognized, because it isn't signed. Click **More info**, then
   **Run anyway**.
4. It runs in the background, without a window of its own. Keep the dashboard tab open while you
   play. To stop tracking, press **Stop tracking** at the top of the dashboard, or close the tab.
   Opening the exe again while it's running just opens the dashboard.

To update, close the tracker and unzip the new version into the same folder, replacing the old
files. Your settings (`config.toml`) and runs (`data\`) aren't in the zip, so they're kept. Then
rebuild your data in Settings.

On first start, it finds your RSG instance (one with Atum installed) and imports every run
SpeedRunIGT has recorded. If it can't find the instance, the status bar says so: open **Settings**,
then click **Detect instances** or enter the instance's `.minecraft` folder. Make sure the folders in
**Settings** are correct.

### From source

Needs Python 3.11 or newer, with no other packages. Download the repository and double-click
`track.bat`, or run `python -m icy_rsg_tracker`.

## Settings

Use the app's **Settings** page, which writes `config.toml` next to the app. You can also copy
`config.example.toml` to `config.toml` and edit it.

## What it reads, and what it doesn't do

It only reads files. It has no in-game functionality, and it never changes the game, your worlds or
SpeedRunIGT's records.

- SpeedRunIGT's records (`%USERPROFILE%\speedrunigt\records`): splits, advancements, item statistics.
- Hermes' play logs and ghost files, saved in each world's folder.
- The worlds' saved chunks, for completed runs only (terrain and bastion layout for the score).
- The instance's game logs: to tell death resets from accidental deaths, and when each death happened.
- The instance's `usercache.json`: your username, for the top bar.
- Your Minecraft game files (the 1.16.1 client jar the launcher downloaded): the icon textures.
  Nothing of Mojang's is included in the tracker.

The dashboard is only reachable from your own PC (it listens on 127.0.0.1). The only thing it fetches
from the internet is your skin, from Mojang's servers, for the player head. It's cached, so it shows
offline too.

## How the numbers work

- **Splits** come from SpeedRunIGT's timeline. Bastion and fortress can come in either order, so
  progression stats use **Structure 1** and **Structure 2**: the first and second one entered.
- **Wall resets:** SeedQueue numbers every world it creates, played or not. The jump in world number
  between the runs you played is how many worlds you reset on the wall.
  Total resets = worlds generated - completions.
- **Sessions:** a break longer than 30 minutes (adjustable) starts a new session. Nethers per hour use
  real time across the session.
- **Deaths:** with a respawn point (bed or anchor: a death reset) or without (back to world spawn),
  from the game log.
- **Items and seed:** items are counted from your inventory as it changed, from Hermes' play log,
  which is saved when you leave the world, so they can take a few seconds to show up after a run.
  The tracker never reads the ciphered live copy of the log.
- **World data:** for completed runs only, the tracker reads the world's saved chunks for terrain
  checks and bastion identification.
- **Deleted files:** runs and values already read are kept if you delete a world, its Hermes files,
  SpeedRunIGT records or game logs, even through a rebuild.
- **Tracking:** a run where the world was opened to LAN with cheats keeps only what happened before
  cheats were turned on (besides RTA). Only random seed survival worlds with no cheats are tracked
  (set seed, creative and hardcore worlds are ignored). By default every such world is tracked,
  whatever its name; an instance's world name pattern (Settings) can narrow that down, e.g. to
  `^Random Speedrun #\d+$` for Atum's worlds only.
- **Score:** fitted on MCSR Ranked's top players, using data from the
  [MCSR Ranked](https://mcsrranked.com) API (top-player times), Couriway's 100K tracker (structureless
  overworld) and T_Wagz's End fight time analysis.

## Output

Written to `data\<instance>\`:

- `runs.csv`: one row per run, with its splits and much more.
- `sessions.csv`: one row per session, with its stats.
- `stats.csv`: every stat for all time, the last session, the last 7 days and the last 30 days.

If a CSV is open in Excel, the tracker can't update it; it tries again once you close it.

## License

[MIT](LICENSE)
