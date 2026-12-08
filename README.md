# Zercal — Mirror Your Exchange Work Calendar to Android / Samsung via macOS & iCloud

Flow: **Exchange (VPN-only) → Zercal on macOS → iCloud calendar `Calendar_Name` → CalDAV client (Sync for iCloud / DAVx⁵) → Samsung / Android Calendar.**

Sync is strictly one-way (`source → destination`). Meeting invitations are still accepted on your Mac as usual.

---

## Requirements

- **macOS** (tested on **macOS 26.2 Tahoe**) with both your corporate **Exchange** account and your **iCloud** account signed in to Apple **Calendar**.
- Apple Command Line Tools (provides Python 3). If not installed yet: `xcode-select --install`.
- Internet access during the first installation to download `PyObjC` (and `rumps` for the optional menu bar app). After installation, network access is only needed for Exchange/iCloud syncing itself.

## Step 1. Create the Destination Calendar in iCloud

In the **Calendar** app on your Mac: **File → New Calendar → iCloud**, and name it **`Calendar_Name`** (or any other name you prefer — pass it via `ZERCAL_DST`).

Important: create the calendar specifically under **iCloud**, not under *On My Mac* and not under *Exchange* — otherwise it will not sync to your phone. Zercal checks this and stops with a clear message if the destination calendar is found in another account.

## Step 2. Check the Source Calendar Name

Check how your corporate calendar is named under the **Exchange** section in Apple Calendar. By default, Zercal looks for **`Календарь`** (the default calendar name in Russian macOS/Exchange locales; on English systems it is typically **`Calendar`**) and selects it **only from an Exchange account** — a personal calendar with the same name (for example, in iCloud) will never leak into the mirror, even when Exchange is temporarily hidden without VPN.

If your corporate calendar is named differently, set `ZERCAL_SRC` during installation (see below). If it is not in an Exchange account or you have multiple Exchange accounts, also specify the account name: `ZERCAL_SRC_ACCOUNT="Account Name as shown in Calendar"`.

## Step 3. Install

Clone or unpack the repository anywhere (for example, `~/Downloads/Zercal`) and run in Terminal:

```bash
cd ~/Downloads/Zercal
bash install.sh
```

With custom source and destination calendar names (for example, `Calendar` on an English Mac):

```bash
ZERCAL_SRC="Calendar" ZERCAL_DST="Calendar_Name" bash install.sh
```

What the installer does:

- validates all configuration options upfront and exits with a helpful hint on typos;
- creates an isolated Python virtual environment with `PyObjC` in `~/Library/Application Support/Zercal` (subsequent runs reuse it offline);
- builds `~/Applications/Zercal.app` — an AppleScript app wrapper to which macOS grants Calendar access;
- registers a `launchd` agent (`com.zercal.sync`) scheduled every 15 minutes;
- immediately runs the first sync and prints its result from the log.

On the first run, macOS will ask for permission to access your calendars — click **Allow**. If you accidentally declined, grant access in **System Settings → Privacy & Security → Calendars** → enable **Zercal** (listed under the `.app` bundle name).

## Step 3.1. Menu Bar App (Optional)

An optional macOS menu bar add-on built on top of Step 3 showing a calendar icon with the latest sync status and manual controls:

```bash
bash install_menubar.sh
```

It displays the timestamp and summary of the latest sync and provides:

- **Sync Now** (`Синхронизировать`) — trigger an immediate sync without waiting for the schedule;
- **Change Interval…** (`Изменить интервал…`) — change the sync interval without reinstalling;
- **Autostart** (`Автозапуск`) — toggle scheduled background sync on/off (when off, sync only runs manually);
- **Language** (`Язык`) — switch the menu bar UI on the fly between **English** and **Русский** (defaults to your macOS system language and remembers your choice);
- **Logs** (`Логи`) — open the sync log file.

*(Note: raw entries inside `~/Library/Logs/Zercal.log` are written in Russian, while the menu bar translates status lines into the selected UI language.)*

Clicking **Quit** (`Выход`) in the menu stops the menu bar app cleanly without forcing an automatic restart. To launch it again, open `~/Applications/Zercal.app` from Finder, Launchpad, or Spotlight.

## Step 4. Speed Up Sync on Samsung / Android

In **Sync for iCloud** (or another CalDAV client such as **DAVx⁵**), open your iCloud account → **Calendar sync interval** → set it to **60 minutes** (the default in Sync for iCloud is 240 minutes, which can delay new or updated meetings by up to 4 hours).

Then in **Samsung Calendar → Manage calendars**, enable the **`Calendar_Name`** calendar.

The new calendar may take one sync cycle to appear on the phone — you can speed this up by pulling down to refresh in Sync for iCloud.

---

## Verification & Maintenance

Log file: `~/Library/Logs/Zercal.log`

```bash
tail -f ~/Library/Logs/Zercal.log
```

Trigger a sync manually:

```bash
launchctl kickstart -k gui/$UID/com.zercal.sync
```

Uninstall everything:

```bash
bash uninstall.sh
```

Run offline unit tests without Exchange or macOS Calendar permissions (system EventKit/Foundation frameworks are stubbed via `tests/stubs`, so standard `python3` is all you need):

```bash
python3 -m unittest
```

## Configuration

Passed as environment variables when running `install.sh`:

| Variable | Default | Description |
|---|---|---|
| `ZERCAL_SRC` | `Календарь` | Source calendar name (pass `Calendar` on English macOS/Exchange setups) |
| `ZERCAL_SRC_ACCOUNT` | *(empty)* | Source calendar account name; empty matches any Exchange account |
| `ZERCAL_DST` | `Calendar_Name` | Destination calendar name |
| `ZERCAL_DST_ACCOUNT` | `iCloud` | Destination calendar account name |
| `ZERCAL_DAYS_BACK` | `30` | Number of past days to mirror |
| `ZERCAL_DAYS_AHEAD` | `30` | Number of future days to mirror |
| `ZERCAL_DETAIL` | `full` | `full` — everything (description, location, attendees, link); `light` — title, time, and meeting link only; `busy` — `"Занято"` (Busy) blocks only |
| `ZERCAL_ALARMS` | `source` | Reminders on mirrored events: `source` — copy from Exchange, `off` — no reminders, or an integer — single reminder N minutes before start |
| `ZERCAL_SKIP_DECLINED` | `1` | Skip meetings you have declined |
| `ZERCAL_GUARD_EMPTY` | `1` | Do not delete mirrored events if the source returns zero events |
| `ZERCAL_INTERVAL` | `900` | Sync interval in seconds |
| `ZERCAL_REBUILD` | `0` | Force rebuild `Zercal.app` (resets granted macOS Calendar permissions) |

To change settings later, simply re-run `install.sh` with the updated environment variables — `Zercal.app` is not rebuilt, so macOS Calendar permissions stay intact. Invalid values (such as a typo in `ZERCAL_DETAIL`) abort installation immediately with an explanation.

---

## Good to Know

- **Your Mac must be awake and connected to corporate VPN.** Without VPN, the Exchange calendar is empty or hidden. Two safeguards protect your mirror: if the source calendar is unavailable or returns zero events while mirrored copies exist, Zercal logs a skip and deletes nothing.
- **Edits made on the phone do not sync back.** `Calendar_Name` is a read-only mirror. If you edit an event's title, location, or time on your phone, Zercal detects the drift and restores the Exchange values on the next run.
- **Do not create manual events in `Calendar_Name`.** Any event without Zercal's service marker is treated as an orphan and removed.
- **Service marker.** Each mirrored event ends with a line like `⟦zercal⟧ <key> <hash>` in its notes — Zercal uses it to match and update its own copies. Do not delete it.
- **Reminders are copied from Exchange** by default (usually 15 minutes before start), so your phone notifies you even when your Mac is not nearby. Disable them or set a fixed offset via `ZERCAL_ALARMS`.
- **Meeting links** (Microsoft Teams, Zoom, Google Meet, Webex, etc.) are extracted from the event URL, location, or invitation body. In `light` mode, the link is also placed in the notes field so you can tap and join directly from Android calendars (which often hide the URL field).
- **Recurring meetings** are expanded into individual events inside the `-30 / +30` day window. Rescheduled meetings (including a single moved occurrence) are updated in place on your phone rather than deleted and recreated.
- **Cancelled meetings** are not copied, and their existing copies are removed automatically. **Declined meetings** are skipped the same way (disable with `ZERCAL_SKIP_DECLINED=0`).
- **Past history.** Mirrored copies older than the lookback window (`ZERCAL_DAYS_BACK`, default 30 days) are not automatically deleted from `Calendar_Name`; remove them manually if you don't want to keep them.
- **Do not rename calendars after setup.** Calendars are matched by name: renaming `Calendar_Name` leaves previously copied events orphaned and starts a fresh mirror.
- **Do not rename `Zercal.app` after installation.** Renaming the `.app` bundle (even in Finder without rebuilding) can make macOS TCC Calendar permissions unreliable — runs may fail with "no access" even when Full Access appears enabled in System Settings. If you do rename it, open `Zercal.app` once via Finder/Launchpad (or `open -W ~/Applications/Zercal.app`, not by invoking the binary directly from Terminal) and check the log; if errors persist, reset the permission with `tccutil reset Calendar com.zercal.app` and open the app again.
- **After macOS or Command Line Tools updates**, if Python errors appear in the log, re-run `bash install.sh` — it recreates the virtual environment while preserving Calendar permissions.
- **Privacy.** In `full` mode, meeting titles, descriptions, and attendee lists are synced to iCloud and your phone. If your organization's security policy prohibits this, reinstall with `ZERCAL_DETAIL=light` or `ZERCAL_DETAIL=busy`.

## License

[MIT](LICENSE)
