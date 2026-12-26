# Atmospheric website

An interactive black Earth with the clouds as satellites see them now, city lights at night, live
cyclones, storm warnings and fires, and a five-day weather forecast. Plain HTML, CSS and JavaScript, with no
build step. `site/` is the whole website.

To see it on your own computer, fetch the live files once and start a small web server, because
browsers block modules opened from disk:

    python3 tools/update_events.py site/data
    python3 -m http.server --directory site

Then open http://localhost:8000. For the clouds and the weather layers, also fetch those. This needs Python 3.12 or
newer, and on a Mac, macOS 15 or newer:

    python3 -m venv .venv
    .venv/bin/pip install -r tools/requirements.txt
    .venv/bin/python tools/update_clouds.py site/data
    .venv/bin/python tools/update_weather.py site/data/gfs

On Windows, write `.venv\Scripts\` in place of `.venv/bin/`.

## How it stays live

`.github/workflows/site.yml` runs on GitHub twice an hour. It fetches new clouds, fires and cyclones and
publishes the site to GitHub Pages. If a source is down, the site keeps what it last said, and the
menu shows how old it is. US storm warnings last less than an hour, so the page fetches those itself,
every three minutes.

If nothing is committed for 60 days, GitHub pauses the schedule of a public repository. To start it
again, open Actions, choose Site, and press Enable workflow.

The weather comes from GFS, the global model of the US weather service, which makes a new forecast at
00, 06, 12 and 18 UTC. Each is complete about four hours later, and is on the site within the next half
hour. The job downloads only the few fields the globe shows, about 190 MB, and shrinks them to 24 MB.
The page fetches one time at a time, 80 to 240 kB for each layer. No server is needed for this.

A new version of GFS is planned for late 2027, and NOAA has said that its folders and file names will
change. `FILE` in `tools/update_weather.py` is what to change then. Until that is done, the site keeps
the last forecast, says that it is old, and the job fails. The clouds need GFS
too, to know how warm the ground is, and disappear after a day without it.

| Layer | Source | Good to know |
| --- | --- | --- |
| Temperature, wind, pressure | [NOAA GFS](https://registry.opendata.aws/noaa-gfs-bdp-pds/), a point every 28 km | Every 3 hours, from now to 5 days ahead. A forecast, not a measurement, also for now. Wind and pressure are kept at every second point. Ripples of under 1 hPa are smoothed out of the pressure. |
| Clouds | [NOAA GMGSI](https://registry.opendata.aws/noaa-gmgsi/), all the weather satellites over the equator in one infrared picture, a point every 8 km | One an hour, about 40 minutes after the hour. Works by day and night. Clouds are what looks colder than the ground should be by GFS, so low cloud and fog, which are nearly as warm, show faintly or not at all. Nothing is seen near the poles. A picture older than a day is not shown. |
| Fires | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/), VIIRS on NOAA-20 and NOAA-21 | Heat of any kind, so also volcanoes and gas flares. A few hours behind. Low-confidence detections are left out. A dot is a square of about a kilometre, and its card counts the detections in it. |
| Cyclones | [GDACS](https://www.gdacs.org/) for tracks and forecasts, [NASA EONET](https://eonet.gsfc.nasa.gov/) for the wind now | Shown for a day after the last bulletin. |
| Night lights | [NASA Black Marble 2016](https://science.nasa.gov/earth/earth-observatory/earth-at-night/maps), a point every 3 km | Not live: a map of a year of clear nights. Shown only where the sun is down now. |
| US storm warnings | National Weather Service, through [Iowa State University](https://mesonet.agron.iastate.edu/) | Tornado and severe thunderstorm warnings only. |

None of these are for safety decisions.

## Files

- `site/index.html`, `site/css/site.css`: the page and its controls
- `site/js/main.js`: starts everything and lists the layers in the menu
- `site/js/menu.js`: the menu, and the card that opens when something is tapped
- `site/js/view.js`: where the camera is, and the maths between the screen and the Earth
- `site/js/controls.js`: mouse, touch and keyboard
- `site/js/fires.js`, `cyclones.js`, `warnings.js`: the live layers, each with a `feed.js`
- `site/js/clouds.js`, `nightlights.js`: pictures of the whole Earth, drawn with `picture.js`
- `site/js/weather.js`: the weather layers. `forecast.js` has their data and the time that is showing,
  `field-build.js` unpacks a file, `ramp.js` holds a colour scale, `streaks.js` draws the moving wind, and
  `timebar.js` is the time slider and the key to the colours
- `site/js/outlines.js`, `names.js`, `grid.js`, `daylight.js`: the map layers
- `site/js/surface.js`, `lines.js`, `dots.js`, `overlay.js`: ways to draw, described below
- `tools/update_events.py`: fetches the live files
- `tools/update_clouds.py`: fetches the newest satellite picture and finds the clouds in it
- `tools/update_weather.py`: fetches the weather forecast and shrinks it
- `tools/build_night_lights.py`: rebuilds the night lights from NASA's map
- `tools/build_outlines.py`: rebuilds the outlines and names from Natural Earth

## Adding a layer

1. Make its mesh and add it to `scene` in `main.js`.
2. Add an entry to one of the groups given to `Menu` in `main.js`: an `id`, a `name`, whether it
   starts `on`, and `set(on)`, which shows or hides the mesh. `menu.js` lists what else it may have.
3. If its data is live, give it a `Feed`, which fetches it again every few minutes and tells the menu
   how old it is.
4. To make it answer taps, give it an `about()` that returns a function describing what was tapped, and
   call it from `tapped` in `main.js`. The card asks that function again as time passes, and closes when
   it returns null.

Call `changed()` whenever something should be drawn again. Nothing is drawn while nothing changes.

Angles are in radians. Drawing order: 0 the black Earth, 0.5 night lights, 1 daylight, 1.5 clouds, 2 to 4 fields, 5 grid,
10 to 13 outlines, 20 points, 21 storm lines. Of the weather, 2 is colours, 3 pressure lines and 4 wind.

- **A field on a latitude and longitude grid**, such as a weather model, is a `surface()` with the
  data as a texture. Its shader gets the point on the Earth for every pixel, poles included.
  `daylight.js` is a small example. Use plain linear filtering, without mipmaps. Keep the field at
  about 60% opacity or darker: outlines are drawn by keeping the brighter colour, so grey borders
  disappear over a bright field.
- **A picture that goes once around the Earth** is a `surface()` too, with `look()` from `picture.js`, which
  keeps it calm from far away and smooth from close by.
- **Outlines and tracks** are `lineMesh()`.
- **Many small points**, such as fires, are `dotMesh()`. It hides the ones behind the Earth, which
  ordinary three.js points do not.
- **Words and symbols** are drawn flat, by an object with `visible(view)` and `paint(pen, view, taken)`
  that is passed to `overlay.draw()`.

## Adding a weather field

1. In `tools/update_weather.py`, add its GRIB messages to `MESSAGES` and how to store it to `FIELDS`. The
   names of the messages are in the `.idx` file beside each GFS file. Convert its unit in `make()`.
2. In `site/js/weather.js`, add a layer with `shade()`, a `Ramp` of colours, and its words in `key`,
   `read()` and `words()`.
3. In `main.js`, add it to the Weather group of the menu. Only one layer of colours can be on at a time, so
   list the others in its `not`. Lines may go over any of them.

## Credits

- Weather: made from NOAA's Global Forecast System, public domain, accessed from
  https://registry.opendata.aws/noaa-gfs-bdp-pds. NOAA does not endorse this site.
- Clouds: made from NOAA's Global Mosaic of Geostationary Satellite Imagery, public domain, accessed from
  https://registry.opendata.aws/noaa-gmgsi, and from GFS. NOAA does not endorse this site.
- Night lights: NASA Earth Observatory, Black Marble 2016.
- Outlines: Natural Earth 5.1.2, public domain. Dashed borders are the ones Natural Earth marks as
  disputed, indefinite or a line of control.
- Drawing: three.js 0.185.1, MIT licence, loaded from jsDelivr.
- Lettering: Barlow, SIL Open Font License, in `site/fonts/`.
