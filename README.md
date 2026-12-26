# Atmospheric website

An interactive black Earth with live fires, cyclones and storm warnings. Plain HTML, CSS and
JavaScript, with no build step. `site/` is the whole website.

To see it on your own computer, fetch the live files once and start a small web server, because
browsers block modules opened from disk:

    python3 tools/update_events.py site/data
    python3 -m http.server --directory site

Then open http://localhost:8000.

## How it stays live

`.github/workflows/site.yml` runs on GitHub twice an hour. It fetches new fires and cyclones and
publishes the site to GitHub Pages. If a source is down, the site keeps what it last said, and the
menu shows how old it is. US storm warnings last less than an hour, so the page fetches those itself,
every three minutes.

If nothing is committed for 60 days, GitHub pauses the schedule of a public repository. To start it
again, open Actions, choose Site, and press Enable workflow.

| Layer | Source | Good to know |
| --- | --- | --- |
| Fires | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/), VIIRS on NOAA-20 and NOAA-21 | Heat of any kind, so also volcanoes and gas flares. A few hours behind. Low-confidence detections are left out. A dot is a square of about a kilometre, and its card counts the detections in it. |
| Cyclones | [GDACS](https://www.gdacs.org/) for tracks and forecasts, [NASA EONET](https://eonet.gsfc.nasa.gov/) for the wind now | Shown for a day after the last bulletin. |
| US storm warnings | National Weather Service, through [Iowa State University](https://mesonet.agron.iastate.edu/) | Tornado and severe thunderstorm warnings only. |

None of these are for safety decisions.

## Files

- `site/index.html`, `site/css/site.css`: the page and its controls
- `site/js/main.js`: starts everything and lists the layers in the menu
- `site/js/menu.js`: the menu, and the card that opens when something is tapped
- `site/js/view.js`: where the camera is, and the maths between the screen and the Earth
- `site/js/controls.js`: mouse, touch and keyboard
- `site/js/fires.js`, `cyclones.js`, `warnings.js`: the live layers, each with a `feed.js`
- `site/js/outlines.js`, `names.js`, `grid.js`, `daylight.js`: the map layers
- `site/js/surface.js`, `lines.js`, `dots.js`, `overlay.js`: ways to draw, described below
- `tools/update_events.py`: fetches the live files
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

Angles are in radians. Drawing order: 0 the black Earth, 1 daylight, 2 to 4 fields, 5 grid,
10 to 13 outlines, 20 points, 21 storm lines.

- **A field on a latitude and longitude grid**, such as a weather model, is a `surface()` with the
  data as a texture. Its shader gets the point on the Earth for every pixel, poles included.
  `daylight.js` is a small example. Use plain linear filtering, without mipmaps. Keep the field at
  about 60% opacity or darker: outlines are drawn by keeping the brighter colour, so grey borders
  disappear over a bright field.
- **Outlines and tracks** are `lineMesh()`.
- **Many small points**, such as fires, are `dotMesh()`. It hides the ones behind the Earth, which
  ordinary three.js points do not.
- **Words and symbols** are drawn flat, by an object with `visible(view)` and `paint(pen, view, taken)`
  that is passed to `overlay.draw()`.

## Credits

- Outlines: Natural Earth 5.1.2, public domain. Dashed borders are the ones Natural Earth marks as
  disputed, indefinite or a line of control.
- Drawing: three.js 0.185.1, MIT licence, loaded from jsDelivr.
- Lettering: Barlow, SIL Open Font License, in `site/fonts/`.
