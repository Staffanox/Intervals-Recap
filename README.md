# 🏁 Intervals Wrapped

**Your training year as an interactive, animated story, like Spotify Wrapped, made from your [intervals.icu](https://intervals.icu) data.**

You get a single HTML file that opens in any browser. You can scroll through it like a website or play it as a story (tap left or right). It covers:

- 📊 Your year in numbers: hours, km, elevation, active days and training load, plus a comparison with previous years
- 🧩 Quiz questions about your own year (guess first, then the answer is revealed)
- 🗺️ All your tracks on satellite maps, with a "play the year" animation
- 🏆 Milestones, races (activities you marked as *Race* in intervals.icu), records and a highlight for each sport
- 📈 Progress in run pace, swim distance and eFTP, plus monthly curves and a training calendar
- ⛰️ Passes & summits you reached (from OpenStreetMap)
- ❤️ Heart rate, power, feel/RPE, gear and recovery (sleep, HRV, resting HR)
- 🤓 Fun facts, your athlete persona, and a share studio for Instagram-ready images
- 👤 Your intervals.icu profile photo on the intro, the outro and the share card
- 🎨 4 designs (Classic, Aurora, Editorial, Bold) in 🇬🇧 English or 🇩🇪 German

---

## 1. Get your data

You need **one** of these two. The API key is the easier and better option.

1. **API key (recommended, no export needed):** intervals.icu › **Settings** › **Developer Settings** › API key.
   - The tool loads everything directly from intervals.icu: all your activities, races, feel/RPE, gear, wellness (sleep, HRV, resting HR), eFTP and your profile photo.
   - Detailed files (GPS, heart rate, power) are downloaded once for the year you pick and then cached. Other years are compared using intervals.icu's activity summaries.
   - The key is only used for these requests and is never saved.
2. **FIT files (without API key):** In intervals.icu, open **Settings** and use the bulk download of your activity files. You get a ZIP file named like `i123456_fit_files.zip`.
   - Other `.fit` / `.fit.gz` files work too, e.g. from Garmin, Wahoo or a Strava bulk export. GPX/TCX files are not supported.
   - **Using both:** activities imported into intervals.icu from Strava can't be read via the API. If you also put a FIT export into the folder, they are added automatically.

## 2. Create your review – pick one way

### A) In the browser with Google Colab (nothing to install, no programming needed)

1. Open **[Intervals_Wrapped.ipynb in Google Colab](https://colab.research.google.com/github/YOUR-GITHUB-NAME/intervals-wrapped/blob/main/Intervals_Wrapped.ipynb)**. You need a Google account.
2. Click ▶ on the steps one after another: settings, API key (or upload your FIT ZIP instead), create, download.
3. Open the downloaded `.html` file in your browser.

### B) Double-click on your computer (Windows / Mac)

1. Download this project (**Code › Download ZIP**) and unpack it.
2. Only if you **don't** use an API key: put your FIT ZIP **into the same folder**.
3. Double-click
   - **Windows:** `Start (Windows).bat`
   - **Mac:** `Start (Mac).command`
4. Answer the questions: language, design, API key and year. Pressing Enter accepts the default.
5. The review opens in your browser automatically. The HTML file is saved in the same folder.

You need **Python 3.8 or newer**, but no extra packages.
- **Windows:** install Python from [python.org](https://www.python.org/downloads/) and tick ☑️ *"Add python.exe to PATH"*. The `.bat` file opens the download page if Python is missing.
- **Mac:** if Python is missing, macOS offers to install it on the first start.

> **Security prompts:** On Mac, if the file "can't be opened because it is from an unidentified developer", right-click it, choose **Open**, then **Open** again. On Windows, if SmartScreen appears, click **More info** › **Run anyway**.

### C) Command line

```bash
python3 intervals_recap.py                       # interactive: asks for language, design, API key and year
python3 intervals_recap.py --lang de             # German
python3 intervals_recap.py --design aurora       # pick a design directly (classic | aurora | editorial | bold | all)
python3 intervals_recap.py --year 2025           # a specific year
python3 intervals_recap.py --all-years           # one review per year in your data
python3 intervals_recap.py path/to/export.zip    # use files from somewhere else
python3 intervals_recap.py --help                # all options
```

| Option | Meaning |
|---|---|
| `--lang en\|de` | Language (default **English**). Alternatives: environment variable `RECAP_LANG=de`, or `LANGUAGE = "de"` at the top of `intervals_recap.py` |
| `--design NAME` | `classic`, `aurora`, `editorial`, `bold` or `all`. Alternatives: `RECAP_DESIGN` or `DEFAULT_DESIGN` in the script |
| `--year YYYY` / `--all-years` | Which year (default: current year) |
| `--api-key KEY` | intervals.icu API key. Also possible via the `INTERVALS_API_KEY` environment variable; otherwise you are asked at the start |
| `--goal NAME --goal-date YYYY-MM-DD` | Adds a "Road to …" slide for your next big triathlon goal |
| `--race IDS` / `--no-race IDS` | Count extra activity IDs as races, or exclude some |
| `--name`, `--ftp`, `--maxhr`, `--weight` | Override the values from your files |
| `--show-all` | Show every slide and tile, without curation |
| `--offline` | Don't look anything up online |
| `--no-menu` | Don't ask any questions and use the defaults (good for scripts) |
| `--no-open` | Don't open the browser at the end |

The output is `Year_in_Review_<year>.html`, or `Jahresrueckblick_<year>.html` in German. Designs other than Classic get the design name as a suffix, e.g. `Year_in_Review_2026_aurora.html`.

---

## Good to know

- **The first run can take up to ~10 minutes.** Activities are downloaded and place names and summits are looked up once in OpenStreetMap (rate-limited). Everything is then cached in `.recap_cache/` and `.recap_geocache.json`, so later runs take seconds.
- **No internet or no key on a later run?** Just press Enter at the API-key prompt and the last downloaded intervals.icu data is used.
- **Privacy:** your data is analysed locally. Online lookups only go to OpenStreetMap (place names, summits), to intervals.icu (with your API key), and to Esri/Google Fonts/unpkg (map tiles, fonts, map library) when you view the page.
- ⚠️ **Before you share the HTML publicly:** it contains your GPS tracks, and with them likely where you live and work. To share publicly, use the **share studio** at the end of the review instead: it creates an image with just the stats you choose. Pick a motif without the map if you don't want to show your tracks.
- **Missing slides?** Races, feel/RPE, gear and recovery only appear if you entered the API key and have that data in intervals.icu. The console lists which slides were hidden and why.
- **"No data":** enter your API key, or put the ZIP or a folder with `.fit` files next to `intervals_recap.py` (or pass its path as an argument).

---

## 🇩🇪 Kurzanleitung auf Deutsch

1. **Daten:** Am einfachsten mit dem **API-Key** (intervals.icu › Settings › Developer Settings).
   Damit lädt das Tool alle Aktivitäten direkt, inklusive Wettkämpfe, Gefühl/RPE, Material, Wellness, eFTP und Profilbild. Ein Export ist nicht nötig.
   Ohne Key: in intervals.icu unter **Settings** alle Aktivitätsdateien als ZIP herunterladen.
2. **Ohne Installation:** das [Colab-Notebook](https://colab.research.google.com/github/YOUR-GITHUB-NAME/intervals-wrapped/blob/main/Intervals_Wrapped.ipynb) öffnen und die Schritte nacheinander mit ▶ starten. Unter *Settings* „Deutsch“ wählen.
3. **Auf dem eigenen Rechner:** `Start (Windows).bat` bzw. `Start (Mac).command` doppelklicken und den API-Key eingeben. Ohne Key vorher die ZIP in diesen Ordner legen.
   Im Startmenü **[2] Deutsch** wählen, dann ein Design. Mit Enter übernimmst du den Standard.
4. Per Kommandozeile: `python3 intervals_recap.py --lang de`.
   Soll Deutsch immer der Standard sein, oben im Skript `LANGUAGE = "de"` setzen.

Das Ergebnis ist `Jahresrueckblick_<Jahr>.html`. Es öffnet sich automatisch im Browser.
