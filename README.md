# Roblox Thumbnail Tester

Launch many Roblox ad campaigns at once, with one thumbnail in each. Every thumbnail gets the same daily budget, so Roblox can't push most of the impressions to an early favorite.

It runs on your own computer and opens in your browser.

![Launch screen](docs/launch.png)
![Results screen](docs/results.png)

*Screenshots use made-up data.*

## What it does
- Uploads your thumbnails, or reuses ones in your Ads Manager asset library
- Creates one Plays campaign per thumbnail: all players, paid with ad credit, auto-reload off, starting at the next half hour
- Shows each thumbnail's CTR with its likely range, so you can tell a real winner from a lucky start
- Sorts the results by any column. Press a header for highest first, again for lowest first, and once more for the normal order
- Shows the strongest thumbnail so far in campaigns that have several
- Exports every thumbnail with its numbers as one zip, ready to share or hand to an AI
- Lists every campaign for your game, including ones made in Ads Manager, and turns them on or off

## Install
**Windows:** download `ThumbnailTesterSetup.exe` from the [Releases page](https://github.com/Mystifine/RobloxThumbnailTester/releases/latest) and run it. It adds Thumbnail Tester to your Start menu and doesn't need admin rights or Python. It isn't code signed, so Windows may show a warning.

**From source:** install [Python](https://www.python.org/downloads/) 3.9 or newer, download this repo, then double-click `start.bat`. On Mac or Linux, run `python3 -m thumbnail_tester`.

## Uninstall
**Turn off your campaigns first.** Uninstalling doesn't stop them.

Open Windows **Settings > Apps > Installed apps**, find Thumbnail Tester and choose **Uninstall**. It asks whether to delete your saved data too. Keep the data if you plan to reinstall.

If you ran it from source, delete the project folder and the data folder below.

## Where things are stored
| What | Windows location |
|---|---|
| The app | `%LOCALAPPDATA%\Programs\Thumbnail Tester` |
| API key, settings, thumbnail copies, launch history | `%USERPROFILE%\.thumbnail-tester` |

On Mac and Linux, the data folder is `~/.thumbnail-tester`.

## Set up (once)
1. In Creator Hub, open [API Keys](https://create.roblox.com/dashboard/credentials) and create a key on your own account, not a group. Give it:

   | Permission | Used for |
   |---|---|
   | `ad.campaign` read and write | Creating and turning off campaigns |
   | `asset` read and write | Uploading thumbnails |
   | `universe.analytics` read, with your game added | Results |

2. In the app's Setup tab, paste the key and enter your Roblox username.
3. Add your game with its Roblox link.
4. Click **Check connection**.

## Test thumbnails
1. Drop images on the Launch tab and set the daily budget per campaign.
2. Click **Review launch**, check the total, and confirm.
3. Wait at least a day, then open Results.
4. Turn off the losers.

**Campaigns keep spending until you turn them off or your credit runs out. Closing the app doesn't stop them.**

## Export
**Export** on the Results page saves a zip to your Downloads folder:

| Inside | What it has |
|---|---|
| `README.txt` | What every column means and how to read the numbers |
| `thumbnails.csv` | One row per thumbnail, added up across campaigns |
| `campaigns.csv` | One row per thumbnail in each campaign |
| `thumbnails/` | The images, named to match |

It never includes your API key.

## Your API key
The key is stored in plain text in `.thumbnail-tester/.env` in your home folder, outside this project, and is only sent to Roblox. Anyone who can read your files could use it, so don't share that folder. If a key leaks, delete it in Creator Hub.

## Good to know
- Roblox's Ads API was released as experimental and may change.
- The API has no "continuous" option, so campaigns use the longest schedule it allows.
- A campaign made in Ads Manager with several thumbnails shows as one combined row.
- Results cover each campaign's whole life by default. You can switch to the last 7 days or 24 hours.
- Results show the 25 newest turned-off campaigns.
- Roblox limits how often stats can be requested, so the app reuses numbers for up to a minute. **Refresh** asks for new ones.

## Development
No dependencies. Tests use a simulated Roblox, so they never spend anything.

```
python -m unittest
```

`build.bat` builds the Windows app and its installer into `dist`. Pushing a tag such as `v0.1.0` builds them on GitHub and publishes the installer as a release.

Unofficial. Not affiliated with or endorsed by Roblox.
