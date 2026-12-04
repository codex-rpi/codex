# CODEX: Compact Offline Data Explorer

CODEX turns a Raspberry Pi and an SSD into an offline library that anyone nearby can use
from their phone's web browser. Connect to its Wi-Fi and you get Wikipedia, medical
references, repair guides, books, street maps and your own important files, with no
internet connection and no app to install.

It's built for emergencies, remote places and anywhere the internet is unreliable, and
it's simple enough to set up and run without being a Linux expert.

## What it does

- **One search box for everything.** Searches your libraries, books, places and files at
  once, puts the best matches first, and lets people filter to Places, Wiki, Books,
  Medical or Files. Handles spelling mistakes ("Did you mean…?") and knows that
  "heart attack" and "myocardial infarction" mean the same thing.
- **Libraries.** Any [Kiwix](https://kiwix.org) library: Wikipedia, WikiMed medical
  encyclopedia, iFixit repair guides, Project Gutenberg books, Wiktionary and many more.
  One-tap bundles (Emergency essentials, Fix and make, Homestead, Full reference, Learning)
  install a good set in one go, or pick libraries individually. CODEX can also index the
  full text of books.
- **Offline maps.** Street maps for any country, state or region, chosen from a list.
  Search places and street addresses, tap anything on the map for details, and use:
  - **Nearby:** the closest hospitals, pharmacies, drinking water, fuel, shelters and more.
  - **Position:** coordinates as latitude/longitude, UTM and MGRS (used by search and rescue).
  - **Pins:** shared markers everyone sees, such as a family meeting point.
- **Files.** Upload documents and PDFs through a file manager; guests can browse and
  download them without logging in. A `Private` folder stays hidden.
- **Five languages.** English, Spanish, French, Portuguese and German. Each phone sees
  CODEX in its own language.
- **Admin panel.** Manage libraries, maps, search, storage and files, post a notice on the
  home page, print a sign with QR codes for joining the Wi-Fi, and shut down safely.

Everything runs on the Pi. Nothing is sent anywhere, and there are no accounts or tracking
for guests.

## Hardware

| Part | Notes |
|------|-------|
| Raspberry Pi 5 (4 GB or more) | Developed and tested on this. |
| USB SSD or flash drive | 32 GB minimum; 128 GB or more for big libraries (full English Wikipedia without pictures is roughly 50 GB). An SSD makes search noticeably faster. |
| Wi-Fi router (optional) | Any travel router works; it gives CODEX its own Wi-Fi network and an easy, fixed address. Developed with a GL.iNet GL-AR300M. |
| Power | A USB-C power bank makes it portable. |

## Installing

You need an internet connection while installing. After that, CODEX works fully offline.

1. **Flash the SD card** with **Raspberry Pi OS (64-bit)** using
   [Raspberry Pi Imager](https://www.raspberrypi.com/software/). In its settings, set a
   username and password, your Wi-Fi, and turn on SSH.
2. **Plug in the USB drive** (an SSD, or a flash drive for a smaller setup) and start the Pi.
3. **Get CODEX and run the installer** on the Pi:
   ```
   unzip codex-kit.zip && cd codex-kit
   sudo bash install.sh
   ```
   The installer checks the Pi first and fixes the common problems itself (failing name
   lookups, a wrong clock). It then prepares the drive, asking before it erases anything,
   offers to name the Pi `codex` so phones can open **http://codex.local**, installs
   everything, asks you to choose an admin password, and checks it all works.
4. **Open CODEX** from any phone or computer on the same network, using the address the
   installer shows. Go to **Admin** to add libraries (Library tab) and maps (Maps tab).

Running `install.sh` again is safe: it keeps your content and settings, so it's also how
you update CODEX to a newer kit.

### Finding CODEX on the network

CODEX works on any Wi-Fi network, with no router changes. During install you choose a name
for the Pi (`codex` is suggested), and most phones and computers can then open
**http://codex.local**. The home page always shows the Pi's current name and address, so
anyone can find it. Some older Android phones can't use `.local` names; they can use the
address instead.

### Recommended: a dedicated travel router (optional)

For use away from home, or so everyone always uses the same easy address, give CODEX its
own small Wi-Fi router. A cheap travel router (such as GL.iNet) works well. In the router's
settings:

1. **Network:** set its own address (the "LAN IP") to `10.10.10.1`. Devices that join will
   get addresses starting `10.10.10.`.
2. **Fixed address for CODEX:** reserve `10.10.10.10` for the Pi (usually called
   "Address Reservation" or "Static DHCP"). It's easy to remember and say out loud.
3. **Wi-Fi name:** call it something like `CODEX`, so people know which network to join.

Then print the sign from **Admin → Extras**: its QR codes join the Wi-Fi and open CODEX.

### Other scripts

| Script | What it's for |
|--------|---------------|
| `setup.sh`, `extras.sh` | The two halves of the install. `install.sh` runs both. |
| `osm.sh` | Builds place and address search. The admin page runs this for you. |
| `addresses.sh` | Adds official government address files where OpenStreetMap is missing addresses (Oregon and Montana built in, or any CSV). |
| `get-zim.sh` | Downloads a library from the command line, in the background. |

## How it works

```
Phone browser ──► Nginx (port 80)
                   ├── /           home, search and file-browser pages   (www/)
                   ├── /wiki/      Kiwix library server                  (kiwix-serve)
                   ├── /maps/      map viewer + map file                 (MapLibre, PMTiles)
                   ├── /files/     file manager                          (File Browser)
                   ├── /api/       CODEX API                             (api/, Python)
                   └── /admin/     admin panel, password protected       (admin/)
```

- **The CODEX API** (`api/`) is plain Python 3 using only the standard library, so it
  runs on a stock Pi. It combines results from Kiwix, its own SQLite full-text indexes
  (your files, book text, places) and the map data, and ranks them together.
  `api/codex_api.py` has a short guide to the other files at the top.
- **Maps** use [Protomaps](https://protomaps.com) vector tiles in a single `.pmtiles` file,
  cut from Protomaps' daily world map to just the regions you choose.
- **Place search** is built from [OpenStreetMap](https://www.openstreetmap.org) data
  downloaded from [Geofabrik](https://download.geofabrik.de) and processed with
  [osmium](https://osmcode.org/osmium-tool/).
- **Data** lives on the SSD in `/srv/codex`: `files/`, `zim/`, `maps/`, `osm/` and `index/`.
  Moving the SSD to another Pi moves everything.

## Translating

Interface text is in `www/codex.js`, one line per phrase with the English text as the key.
To fix a translation, edit its line. Adding a language means adding one more column and
its name to the `LANGS` list.

## Credits

CODEX stands on the work of many open projects. Thank you to:

- [Kiwix](https://kiwix.org) and the openZIM project, for the library server and content
- [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, for the map and
  place data (© OpenStreetMap contributors, ODbL)
- [Protomaps](https://protomaps.com), for the world map builds, basemap style and PMTiles
- [MapLibre GL JS](https://maplibre.org), for the map viewer
- [Geofabrik](https://download.geofabrik.de), for regional OpenStreetMap downloads
- [File Browser](https://filebrowser.org), for the file manager
- [Project Gutenberg](https://www.gutenberg.org), Wikipedia and everyone who writes free knowledge

Each of these has its own licence, which applies to it and its data.

CODEX was designed and built by its author with the help of
[Claude](https://claude.ai), Anthropic's AI assistant, which wrote much of the code from
the author's direction, testing and feedback on real hardware.

## Licence

CODEX's own code is released under the [GNU Affero General Public License v3.0](LICENSE)
(AGPL-3.0). You're free to use, study, change and share it, including commercially. If you
share a changed version, or let people use a changed version over a network, you must make
your source code available to them under the same licence.

Copyright (C) 2026 The CODEX Project. Maintained by Codex Labs.
