# Atmospheric website

An interactive black Earth with the clouds of the past five hours as satellites see them, the rain and snow that
radars saw in the past two hours, city lights at night, live cyclones, fires, weather stations, US weather warnings and
watches, [how dangerous each storm over the US is](#how-the-danger-of-storms-is-shown) and where severe ones are expected there, red circles where the weather, fires or the air are [extreme for the place](#how-unusual-events-are-found), a
five-day weather forecast, with [the air above any place](#how-the-skew-ts-are-made) as a skew-T when you click there, also [as the airports would report it](#how-the-forecast-for-the-stations-is-made), and forecasts of dust, smoke and air quality, with [what is measured on the ground](#how-measured-air-quality-is-compared-with-the-model) to compare, and of [turbulence and icing](#how-turbulence-and-icing-are-worked-out) for aircraft, with what pilots report. Cities and US counties appear as you zoom in.
Plain HTML, CSS and JavaScript, with no build step. `site/` is the whole website.

Every visit and every refresh opens the same way: the whole globe, turning slowly, with the clouds, the radar and the red circles. Of what
somebody picked before, the browser keeps only the weather model and the levels, for when a weather layer is switched on.

The Layers menu has six groups: Special events, Weather, Live, Aviation, Fires and air, and Map. One is open at a time, and the others say which of
their layers are on, and which of those are hidden by another. Special events has what happens at a place, such as a storm or a warning, and Live what radars, satellites and stations see now.

To see it on your own computer, fetch the live files once and start a small web server, because
browsers block modules opened from disk:

    python3 tools/update_events.py site/data
    python3 tools/update_stations.py site/data
    python3 tools/update_pilots.py site/data
    python3 -m http.server --directory site

Then open http://localhost:8000. For the clouds, the weather and air layers, turbulence and icing, the outlook for severe storms in the US, and all of the US warnings and watches, also
fetch those. This needs Python 3.12 or newer, and on a Mac, macOS 15 or newer:

    python3 -m venv .venv
    .venv/bin/pip install -r tools/requirements.txt
    .venv/bin/python tools/update_clouds.py site/data/clouds
    .venv/bin/python tools/update_weather.py site/data/gfs
    .venv/bin/python tools/soundings.py site/data/gfs
    .venv/bin/python tools/update_aigfs.py site/data/aigfs
    .venv/bin/python tools/update_ngm.py site/data/ngm
    .venv/bin/python tools/update_geos.py site/data
    .venv/bin/python tools/update_monitors.py site/data
    .venv/bin/python tools/update_aviation.py site/data/aviation
    .venv/bin/python tools/update_alerts.py site/data
    .venv/bin/python tools/update_outlook.py site/data
    .venv/bin/python tools/update_unusual.py site/data

On Windows, write `.venv\Scripts\` in place of `.venv/bin/`.

## How it stays live

`.github/workflows/site.yml` runs on GitHub. An outside timer starts it every 30 minutes, because GitHub's own schedule
comes only every few hours. It fetches new clouds, fires, cyclones, reports of weather stations and pilots, measurements of air quality, warnings for aircraft, US warnings and watches, the outlook for severe storms in the US, and news of unusual events, and publishes the site to GitHub Pages. If a
source is down, the site keeps what it last said, and the menu shows how old it is. US warnings for tornadoes,
thunderstorms, floods and snow squalls change by the minute, and there is a new radar picture every ten minutes, so
the page looks for those itself, every three minutes, and for the list of tornado and severe thunderstorm watches
and the danger of each storm over the US too.

The timer is `tools/timer.gs`, which runs in [Google Apps Script](https://script.google.com) under the owner's Google
account, at no cost. It holds a GitHub token that may do one thing, Actions, in this repository only. To set it up:

1. [Make the token](https://github.com/settings/personal-access-tokens/new?name=website-timer&expires_in=366&actions=write):
   under Repository access, choose Only select repositories and this one, and leave the rest as it is.
2. Make a [new script](https://script.google.com/create), and put `tools/timer.gs` in place of what is there.
3. In Project Settings, under Script Properties, add `GITHUB_TOKEN` with the token as its value. It belongs nowhere else.
4. Back in the editor, run `setUp`, and allow what Google asks. Google warns that it does not know the script, because it is
   your own.

A token lasts a year at most, unless it is made without an end. When GitHub no longer takes it, Google writes the owner an email
that the script fails. Then make a new one and put it in the place of the old one. If the timer stops for another reason,
run `setUp` again.

Until there is a timer, or if it stops, `.github/workflows/backup.yml` starts the same job when GitHub comes by. If nothing is
committed for 60 days, GitHub switches that backup off, but not the job itself, so the timer goes on. To switch it
on again, open Actions, choose Backup timer, and press Enable workflow.

The weather comes from GFS, the global model of the US weather service, which makes a new forecast at
00, 06, 12 and 18 UTC. Each is complete about four hours later, and is on the site within the next half
hour. The job downloads only the fields the globe shows, about 1.8 GB, and shrinks them to 118 MB. It then gets another 180 MB for the skew-Ts, which
are 69 MB on the site. A map is
90 to 450 kB for each layer, and the page fetches only those it needs: one, or for an hour in between the two around it. No server is needed for this. GitHub Pages is meant for up to
100 GB of visits a month, which is some thousands of people watching a forecast from start to end.

GitHub Pages allows 1 GB. The newest forecast of each model, with its skew-Ts, and everything else make about 600 MB. The site also has the one before of each model, for
pages that are open while a new one comes, but without the skew-Ts. That would be a little over 1 GB with all of them, so `tools/make_room.py` leaves some of those out
at the end of each job: first that of the model whose newest forecast has been there for the longest. A page that still needs it then gets the newest one a little earlier.

The site has a map for every third hour of these forecasts, and the page makes [the hours in between](#how-the-hours-in-between-are-made) itself.
NOAA has maps of GFS for every hour, but those would take another 220 MB for each forecast. So only what they have at the airports is taken from them, for [Forecast METAR](#how-the-forecast-for-the-stations-is-made): 5 MB, and half of what the job downloads.

AIGFS is the version of GFS that NOAA makes with artificial intelligence, and is there to compare with GFS. It starts at the same
times and is complete just under four hours later. It has only every sixth hour, and the job makes the third hours between those. It downloads 1.9 GB, and 0.5 GB of GFS
to help with it, and shrinks that to 94 MB of maps and 34 MB for the skew-Ts. That takes three to four minutes, part of it waiting: NOAA's server for it, [NOMADS](https://nomads.ncep.noaa.gov/),
blocks whoever asks more than 120 times a minute. NOAA also has files called `aigfs` on Amazon's servers. Those are from a version that is still in development.

The NGM is the [Nested Grid Model](https://github.com/nikob8/NGM_Rebirth), which the US weather service ran from 1985 into the 2000s, written anew. It runs in its
own repository, on GitHub too: every three hours, from what GFS has for that time, and it puts a chart for every hour of two days
[on its page](https://nikob8.github.io/NGM_Rebirth/). The job looks there for a new run each time, downloads its charts, 87 MB, and puts them on the grid of GFS, 41 MB and another 14 for the skew-Ts, which takes
about a minute. The model is still being worked on, and nothing has to be done here for that: a new version of it shows from its next run on, also when its grids or its
number of hours change. A new field needs a line in `sources()` in `tools/update_ngm.py`. If its charts are ever packed in another way, the site keeps the last run, and the job
goes on with a warning: `read()` in that file is what to change then. The same happens when a field is gone that every run must have, those in `ALWAYS` and `NEEDED`.
Any other that is gone is left out without a warning, and another model stands in for it.

Dust, smoke and air quality come from two models of NASA. GEOS-FP makes a new forecast at 00 and 12 UTC, which is there
9 to 15 hours later, and GEOS-CF one at 09 UTC, which is there about 11 hours later. GEOS-FP also has the weather, to compare
with GFS. NASA's files for one forecast add up to hundreds of gigabytes, but its server also gives out parts of a file, so the
job downloads 2.1 to 2.6 GB and 230 MB, and shrinks them to about 180 and 32 MB, of which some 65 are for the skew-Ts. The two models do not wait for each other or for GFS. NASA calls these forecasts experimental, and
[made for research](https://gmao.gsfc.nasa.gov/gmao-products/geos-near-real-time-data-products/): they can come late or
stay away for a day. The site then keeps the last one and says how old it is, and the job fails only when one is three days old.
`MODELS` in `tools/update_geos.py` has the addresses.

Turbulence and icing are worked out from each new forecast of GFS, from other files of it that have a point every half degree. The job downloads another 870 MB for them, which takes
about half a minute with the rest of the work, and makes 23 MB of it.

A new version of GFS is planned for late 2027, and NOAA has said that its folders and file names will
change. `FILE` in `tools/update_weather.py` and in `tools/update_aviation.py` is what to change then. Until that is done, the site keeps
the last forecast, says that it is old, and the job fails. The clouds need GFS
too, to know how warm the ground is, and disappear after a day without it. AIGFS needs the run of GFS that started at the same
time, for the height of the ground and the type of precipitation, and keeps its last forecast until there is one.

| Layer | Source | Good to know |
| --- | --- | --- |
| Weather | [NOAA GFS](https://registry.opendata.aws/noaa-gfs-bdp-pds/), a point every 28 km | Every hour, from now to 5 days ahead. Every third hour is a map of the model, and those between are interpolated, which the time bar and the card say. A forecast, not a measurement, also for now. All but temperature and precipitation are kept at every second point. |
| Weather by AIGFS | [NOAA AIGFS](https://www.nco.ncep.noaa.gov/pmb/products/aigfs/), a point every 28 km | Pick it on the time bar, or switch with M. Every hour, up to 5 days ahead, but the model has only every sixth hour, and the others are interpolated. It learned from past weather to go from one map to the next, and does not calculate the physics. NOAA [says](https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models) that it is better than GFS at large weather systems and at the tracks of tropical cyclones late in the forecast, and that its first version was worse at how strong those get. Its maps are smoother than those of GFS, but at the levels above the ground single points, most of them near mountains and late in the forecast, are up to 200 m or 40 m/s off. So its heights and winds there are smoothed a little more here. Precipitation is about the mean of six hours, from three before to three after, and not that of one moment, so showers look wider and weaker than by GFS. |
| Precipitation type by AIGFS | Worked out by `tools/precipitation_type.py` | AIGFS does not say what falls. The type is worked out from its temperature and humidity at six levels up to 500 mb and near the ground: how much falling snow would melt in warm layers, and freeze again in cold ones below. Between its levels, up to half of what GFS has there is added, taken from places within 250 km where the two models are alike. In the 20 cases of ice that it was adjusted with, that finds more ice pellets and freezing rain. It also makes the two models a little less independent. See [how good it is](#how-good-the-precipitation-type-of-aigfs-is). |
| Weather by GEOS-FP | [NASA GEOS-FP](https://gmao.gsfc.nasa.gov/gmao-products/geos-fp/), a point every 25 to 35 km near the ground and every 55 to 70 km at the levels above | Pick it on the time bar, or switch with M. An experimental forecast, up to 5 days ahead, but only 4 for some hours each day. Its run is often older than that of GFS, so part of the difference between the two is the age: the bar says when each started. The numbers are put on the grid of GFS and smoothed in the same way. The wind 10 m above the ground is the mean of two hours around the moment. GEOS-FP has only rain and snow, and counts freezing rain and ice pellets as snow. So its rain above 0 °C is taken as it is, and the rest is worked out by `tools/precipitation_type.py`, from its temperature and humidity near the ground and at 12 levels up to 500 mb. See [how good that is](#how-good-the-precipitation-type-of-geos-fp-is). |
| Weather by NGM | [NGM re-creation](https://github.com/nikob8/NGM_Rebirth), a point every 45 km over North America, every 91 km around it and every 182 km elsewhere | Pick it on the time bar, or switch with M. Every hour, up to 2 days ahead, and every hour is a map of the model. Only the northern half of the Earth: the model ends at the equator, with a wall that no air goes through, so its weather in the tropics means little, and no highs and lows are marked south of 12° north. A re-creation, and not the program that the weather service ran. It starts from the weather that GFS has for that time, so what is different later comes from the model itself, and from the age of the two runs. It has all the weather layers but Forecast METAR, for which another model stands in, and NGM is grey on the bar until a layer is on that it has. The wind, height and vorticity from 850 mb up are read off between the layers of the model. The numbers are put on the grid of GFS and smoothed in the same way, which adds no detail. Precipitation is the mean of two hours around the moment, and the model itself says what falls. |
| Precipitation | The same | How much falls at that moment, from 0.1 mm an hour, and as what. A step in the colours is about twice as much, and they are those of what falls the most, so the line between rain and snow is sharp here and not in the weather. The smooth edges are interpolated, and have no more detail in them than the points of the model. The colours and their key count snow as the water in it. The page also says how deep that is as fresh snow, about 1 cm for every mm of water. That is the usual rule of thumb: light snow in the cold is often [15 times as deep as its water](https://www.wpc.ncep.noaa.gov/research/snow2a/tsld030.htm) or more, and wet snow less than 10 times. What melts on the ground or gets packed is not taken off. For some showers, mostly in the tropics, the model does not say what falls: those are shown as rain, or as snow below 1.5 °C. |
| Wind, height, vorticity at a level | The same | 850, 700, 500 and 300 mb, and 200 mb for wind. Where the ground is higher than a level in the standard atmosphere, nothing is shown. Vorticity is relative to the Earth, a little smoothed, and coloured so that turning the way storms do is orange in both hemispheres. That fades out within 3° of the equator, where neither way is a storm's. |
| 500 mb height, wind and surface temperature | The same | Three maps in one: lines for the height of 500 mb, streaks for the wind there, and colours for the temperature 2 m above the ground. The line under the pointer and the card have all three. The numbers on the height lines are tens of metres (dam). The lines have one colour here, because blue and red are for the temperature. Where the ground is higher than 500 mb, which is only at a few places in and around Tibet, just the temperature shows. |
| Pressure, height lines | The same | Ripples of under 1 mb, or 8 m, are smoothed out. Every second height line is stronger and says its height in tens of metres (dam). In the layer with vorticity, the last blue height line is 144 dam at 850 mb, 294 at 700, 552 at 500 and 912 at 300: the numbered line closest to where that level is when the thickness is 540 and the pressure at sea level is normal. |
| Thickness | The same, the height of 500 mb less that of 1000 mb | A dashed line every 60 m, numbered in tens of metres (dam). The colder the air, the thinner the layer: near sea level, rain often turns into snow around 540, the last blue line. Over high land, 1000 mb is far under the ground and the model makes up the air down there, so the lines are smoothed more. |
| Skew-T | The model that is on the globe | With a weather layer on, click a place on the map, and the card draws the air above it, from the ground up to 100 mb, for the time on the bar. Moving the mouse still reads the layer, as before. A click on a station, a storm or a red circle opens the card of that, with a Skew-T button when there is one, and so does a click on a place with an urgent warning or a fire. Red is the temperature, green the dew point, and the dashed line a parcel that rises from the ground. Move along it, or use the arrow keys, to read a level. A point of the model every degree, about 110 km, and the four around the place are mixed, so valleys, coasts and single storms are smoothed away. Every third hour up to 2 days ahead and every sixth after that, AIGFS every sixth, and the hours between are interpolated. The NGM has them north of the equator only. See [how they are made](#how-the-skew-ts-are-made). |
| Dust and smoke | [NASA GEOS-FP](https://gmao.gsfc.nasa.gov/gmao-products/geos-fp/), a point every 25 to 35 km | Every hour, up to 5 days ahead, but only 4 for some hours each day. Every third hour is a map of the model, and those between are blended. An experimental forecast. Optical depth counts all the dust or smoke from the ground up: 0.1 is a thin veil, and 1 takes 63% out of the direct light of a sun overhead. So it can be high up, with clean air at the ground. Smoke is what the model calls brown carbon, from fires. The soot and haze of cities are not in it. |
| Air quality | [NASA GEOS-CF](https://gmao.gsfc.nasa.gov/gmao-products/geos-cf/), a point every 28 km | Every hour, 3.5 to 4.5 days ahead. Every third hour is a map of the model, and those between are blended. An experimental forecast of the lowest 130 m of the air, at that moment. A point is the mean of a whole area, so a busy street is worse. PM2.5 is all particles under 2.5 micrometres, and that includes desert dust and sea salt. NASA found PM2.5 about 15% too high on average, more so in winter, and the ozone peaks over the US [about 10 ppb too high](https://gmao.gsfc.nasa.gov/science-snapshots/improved-atmospheric-composition-forecasting-in-geos-cf-version-2/). The card gives the [US standard](https://www.epa.gov/criteria-air-pollutants/naaqs-table) for scale, which is for an average over hours or a day and not for one moment. |
| Measured air quality, US and Canada | [AirNow](https://www.airnow.gov/) of the US EPA, which collects the measurements of state, local, tribal, Canadian and other agencies, and of a few US embassies | Off until you switch it on, and then the model comes on with it. About 1,700 official monitors: 1,250 for PM2.5, 850 for ozone, 400 for nitrogen dioxide, and fewer for the other two. White circles in the colours of the model. Each is the mean of an hour, mostly one to three hours old, and one that began more than eight hours ago is not shown. AirNow says that its data [are preliminary](https://docs.airnowapi.org/docs/DataUseGuidelines.pdf): not fully checked, and subject to change. |
| Measured fine particles, worldwide | [Sensor.Community](https://sensor.community/), about 9,000 sensors that volunteers have put up in over 60 countries, most of them in Europe | Blue circles, PM2.5 only, the mean of the last hour. The sensors cost little and nobody calibrates them, so [they are checked against each other](#how-measured-air-quality-is-compared-with-the-model) and shown as the median of those around each point of the model. They can read too high in fog and damp air. Few or none in most of Africa, Asia and South America. |
| Turbulence | Worked out by `tools/update_aviation.py` from [NOAA GFS](https://registry.opendata.aws/noaa-gfs-bdp-pds/), a point every 56 km | The whole world, every hour, from now to 5 days ahead, at six heights from 10,000 to 39,000 ft (3 to 12 km), which are marked in thousands of feet (kft), or the most at any height between those. Where the land is higher than that, nothing is shown. This is turbulence near jet streams, fronts and mountains. That in and close to thunderstorms is not included, and neither are the bumps near the ground on a sunny or windy day. Light, moderate and severe are as a midsize airliner feels it. A small aircraft feels more. See [how it is worked out, and how good it is](#how-turbulence-and-icing-are-worked-out). |
| Icing | The same | How likely it is that ice forms on an aircraft, at five heights from 5,000 to 24,000 ft (1.5 to 7 km), or the most at any height up to 27,000 ft. It does not say how much ice: that depends on drops that the model does not have. |
| Reported turbulence | [Aviation Weather Center](https://aviationweather.gov/data/pirep/) of the US National Weather Service: what pilots report (PIREP and AIREP) | Comes on with Turbulence. The last three hours, nearly all over the US and on flights over the North Atlantic: the source has few from elsewhere. One peak is light, one with two feet is moderate, and two are severe. One foot is between two of those, and a small ring is no turbulence. Reports from more than 4,000 ft above or below the map on the globe are faint. When you zoom in, the height is beside each, in thousands of feet. With a forecast for more than two hours from now they are hidden. The card has the report itself too, and the type of the aircraft. |
| Warnings for aircraft | The same: the SIGMETs that the weather offices of the world issue | Severe turbulence in red and severe icing in light blue, each until it ends, mostly after three or four hours. Those for thunderstorms, volcanic ash and tropical cyclones are left out. Heights, movement and the end are read from the text of the warning. When a warning also says where the turbulence or ice will be later, only the place for now is shown. The few that the job cannot read are left out. |
| Clouds | Five weather satellites over the equator, their infrared pictures and the cloud maps made from all that they see: [GOES-19 and GOES-18](https://registry.opendata.aws/noaa-goes/) of NOAA, [Himawari-9](https://registry.opendata.aws/noaa-himawari/) of Japan, and two [Meteosats](https://view.eumetsat.int/) of EUMETSAT, joined into one picture with a point every 10 km | One every 10 minutes, which is there 10 to 30 minutes later, and on the page after the next run of the job. Works by day and night. The Meteosat over the Indian Ocean has one every 15 minutes, and some pictures are missing or late, so the job fills those in by moving the clouds along. If a satellite has nothing for 45 minutes, [NOAA GMGSI](https://registry.opendata.aws/noaa-gmgsi/) stands in for it, a picture of the whole Earth that comes once an hour, and the menu says how far behind that area is. High clouds are what looks much colder than the ground should be by GFS, and the colder, the brighter. Low clouds are nearly as warm as the ground, so those come from the cloud maps of NOAA and EUMETSAT, which use visible and other light too, and are less bright. The one for Europe and Africa comes every 15 minutes. Those maps miss some low clouds when the sun is low, most of all over snow. So on land, by night and while the sun is less than 20 to 30 degrees high, a low cloud also shows where GFS has many low clouds, even if the map has none, and such a cloud is the model's and not seen. It shows in the same way where there is no map, as in GMGSI. Checked against 112,000 airport reports from all over the world, of 25 times in a year, most of them in winter with a low sun somewhere over the United States or Europe: of 22,000 with an overcast sky below 6,500 ft (2 km), 7% have hardly any cloud on the page, and with the maps alone it was 12%. Of 49,000 with a clear sky, 33% have some cloud there, and it was 31%. Part of that is real, because many stations do not report high clouds. Of the clouds that the model adds, about one in five is at an airport that reports a clear sky. Satellites look at a slant, so high clouds appear some 10 to 15 km too far from the equator in the United States and Europe, beside the rain under them. Nothing is seen near the poles. A picture older than a day is not shown. |
| Moving clouds | The same, the last four to five hours in a loop | A picture every 10 minutes for the last two hours, and every hour for the three before. In between, the page moves the clouds the way they were going, so those moments are filled in, not seen. That shows only in the hourly part, where a cloud that grows or fades on the spot does so gradually, and the fastest ones lag behind. About 12 MB to fetch, and 2 to 4 MB more every half hour. Phones and those who ask their browser to save data get a picture every 20 minutes, 8 MB. |
| Radar | [RainViewer](https://www.rainviewer.com/api.html), which joins the public weather radars of the world into one picture every 10 minutes | Where there are no radars, as in most of Africa, on the oceans and near the poles, rain does not show. The faintly lighter areas are the ones with radars, from a map that RainViewer does not update often. A point every 10 to 20 km on the whole globe, and down to 1 km from close by. In dBZ, the strength of the echo: birds, hills and wind farms can echo too. RainViewer tells snow from rain, and what lies between is taken for a mixture. While Radar is on, the night lights are hidden. |
| Radar loop | The same, all that RainViewer gives away: the past two hours, a picture every ten minutes | It has a player: a bar to drag to any of the pictures, buttons to play, to pause and to go one picture back or on, and the time of the picture on the globe. For people who ask their device for less motion it waits at the newest picture until they press play. Every picture is a real one, and each fades into the next. The clouds go in step with it. Their newest picture is mostly a quarter to three quarters of an hour old, so for the time after it the page carries them on the way they were going, for up to three hours. That is an estimate, and the menu says from when on. Checked over four hours of one winter day against what the satellites saw then, clouds carried on for 20 minutes were typically 2 km off, and for 40 minutes 4 to 6 km. With the hourly pictures that the page had before, they were typically 15 to 20 km off at the newest radar picture. RainViewer allows 100 tiles a minute for each visitor, and a loop needs 60 to 150, so it starts with every third picture and fills in the others within about two minutes, and after a quick zoom it can take a minute to become sharp. For the whole globe, tiles are fetched all the way round, so that the loop stays sharp while the globe turns. On a large screen it becomes sharper once more after a few minutes. |
| Weather stations | [Aviation Weather Center](https://aviationweather.gov/) of the US National Weather Service, which collects the reports of airports all over the world (METAR) | Off until you switch it on. About 5,000 stations, drawn [as on the maps of weather services](#how-to-read-a-weather-station). The most important airports show first, and those between them appear as you zoom in, always with some room from one to the next. Where two are too close together even at the closest zoom, one has no room. Most report once an hour, and some every half hour or when the weather changes. The site gets them every 30 minutes, so a report is mostly 10 to 90 minutes old, and one older than three hours is not shown. The card has the report itself too. Over the colours of the weather forecast they show how good that is now, and with a forecast for more than two hours from now they are hidden. The pressure is that at sea level, or the altimeter setting where a station gives only that, which can be some mb off at high airports. |
| Forecast METAR | The weather model that is picked on the time bar | Off until you switch it on, and then it goes with pressure, precipitation, thickness or any other layer of the Weather group. What the model has at the stations, drawn in the same way, but with the circle and the staff in lilac. It changes with every hour of the forecast. The card has it in words, in the letters of a METAR and for the next six hours, and a link to the official forecast for the airport (TAF), where there is one. This is not such a forecast: no forecaster has looked at it. More stations show as you zoom in. With Weather stations on as well, the reports show for now, in white, and the forecast for all other hours. AIGFS has no clouds, and only GFS has gusts and the height of the clouds. In countries where at times no airport reports, or none has for long, such as Ukraine, Sudan, Afghanistan and DR Congo, all airports in the list of the source have it, also those that send no reports. See [how it is made, and how good it is](#how-the-forecast-for-the-stations-is-made). |
| Fires | [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/), VIIRS on NOAA-20 and NOAA-21 | Heat of any kind, so also volcanoes and gas flares. A few hours behind. Low-confidence detections are left out. A dot is a square of about a kilometre, and its card counts the detections in it. |
| Cyclones | [GDACS](https://www.gdacs.org/) for tracks and forecasts, [NASA EONET](https://eonet.gsfc.nasa.gov/) for the wind now | Shown for a day after the last bulletin. |
| Unusual events | Worked out by `tools/update_unusual.py` from GFS, GEOS-CF and the fires of FIRMS, with earthquakes from [GDACS](https://www.gdacs.org/), headlines of [reliable news sites](#which-news-sites-count) from the [GDELT Project](https://www.gdeltproject.org/), what forecasters write from the weather services of several countries, and airport delays from the [FAA](https://nasstatus.faa.gov/) | Red circles that pulse, hollow for what is forecast, and faintly for what is more than a day and a half away. What is over stays for up to three weeks as a small pale dot, except what only forecasters wrote about. Where the forecast, from today to five days ahead, goes beyond all weather there around that date since 1997, or beyond all fine particles in the air since 2018, where satellites see more fires than ever around the date since 2012, where there was a strong earthquake, or where several news sites tell of weather that is out of the ordinary or that cut the power, stopped flights and trains or caused an accident, of a gas leak, a sinkhole or a plane in turbulence, or of strange things that animals do, where forecasters alone call something truly rare, or where the weather holds up flights in the US for two hours or more. Where a forecaster wrote about an event, the card quotes that, and it says where in the US the weather holds up flights for long. A button on the card shows the weather or the air of an event in the forecast, at its peak or the closest hour that the time bar has. Only news sites that are known to be reliable count, but nobody checks the events, the headlines or the quotes before they are on the site. See [how it is found](#how-unusual-events-are-found). |
| Night lights | [NASA Black Marble for 2025](https://doi.org/10.5067/VIIRS/VJ146A4.002), from the VIIRS instrument on NOAA-20, a point every 5 km, or 10 km on phones | Not live: a map of a year of clear nights, so a blackout of a few weeks hardly shows. Gas flares count as lights. Beyond 50° north and south the faintest lights are left out, because aurora looks the same there. Shown only where the sun is down now, and like the clouds, not under the colours of the weather or with a forecast for another time. |
| US weather warnings | National Weather Service, through [Iowa State University](https://mesonet.agron.iastate.edu/) | Solid lines: dangerous weather is there or on its way. Tornado in red, severe thunderstorm in yellow, hurricane, tropical storm and storm surge in purple, winter storm, cold and freeze in blue, wind on land and at sea in orange, flood in green, and heat and fire weather in pink. Where lines run together, the one shown is the more urgent, in that order. Tornado, thunderstorm, flash flood, flood and snow squall warnings, and those for the extreme wind of a hurricane, are for a small area each, and the page asks for them every three minutes. Without an answer they disappear after an hour. Those for a river say how high the flood is expected to be. The others go by county, and neighbouring ones of one colour are drawn as one area. Rivers and counties are as old as the last run of the job, and not shown from a file older than 12 hours. High surf, dust and short warnings at sea are left out. |
| US weather watches | The same | Dashed lines in the same colours: dangerous weather is possible, hours or days from now. Drawn as the warnings by county are, but each tornado or thunderstorm watch by itself. A new one of those is the box that the Storm Prediction Center announced, until the next run of the job brings its counties. A watch that becomes a warning turns into a solid line. |
| US storm danger | [ProbSevere](https://cimss.ssec.wisc.edu/probsevere/ps) of NOAA and the University of Wisconsin | Storms over the mainland US, with the chance that each brings large hail (an inch or more), damaging wind (58 mph or more) or a tornado within the next hour. A dot from far away and an outline from close by, from violet at 10% to nearly white at 90%, and thin and grey below 10%. The chance is written beside it once you are closer, with that of a tornado in red from 10% on. The menu lists the five most dangerous from 30% on, one for each city. New every two minutes, and the page asks every three, or every nine when the browser is set to save data. A computer works it out, and it is not a warning. See [how it is shown](#how-the-danger-of-storms-is-shown). |
| US storm outlook | [Storm Prediction Center](https://www.spc.noaa.gov/products/outlook/) of the National Weather Service | Off until you switch it on. Where its forecasters expect severe thunderstorms, today and on each of the next seven days, in their colours: marginal, slight, enhanced, moderate and high risk, and a pale green for storms that are hardly ever severe. Pick the day in the panel, or move the time of the forecast. From the fourth day on they give only a chance, from 15% up. The card has the chances of hail, wind and tornadoes within 25 miles for the first two days, and a link to what the forecasters write. A day goes from 12:00 to 12:00 UTC. It is as old as the last run of the job, and not shown from a file older than 12 hours. |
| US counties | [Natural Earth](https://www.naturalearthdata.com/), as the other outlines | From the zoom at which a state fills much of the screen. Also the parishes of Louisiana, the boroughs of Alaska and the municipalities of Puerto Rico. Connecticut has its eight counties, as in the weather warnings, and not the planning regions that the Census uses since 2022. A name shows once it fits in its county. |
| Cities | [Natural Earth](https://www.naturalearthdata.com/) for 7,300 places and how early each appears, and [GeoNames](https://www.geonames.org/) for most of the names and for 23,000 more towns | The largest and those that matter most in their region first, and close up nearly all places with over 15,000 people. Most parts of large cities are left out. A name that has no room waits until you are closer, so some suburbs never show. Names are mostly the English ones, and without accents where a place is written in other letters. |

None of these are for safety decisions.

## How to read a weather station

Tap one, and the card says it all in words.

- **The circle** is as full as clouds cover the sky: empty for none, a line for few, half, three quarters, and full for overcast. A cross is a sky that cannot be seen, as in fog, and a dot is a station that does not say. An
  empty circle can still be under high clouds: outside North America those above 5,000 ft (1,500 m) are often left out, and many automatic stations see none above 12,000 ft (3,700 m).
- **The staff** points to where the wind comes from. A long feather is 10 knots (19 km/h), a short one 5, and a pennant 50. A second ring around the circle is no wind.
  A staff without feathers is under 3 knots. With neither a staff nor a second ring, the wind varies or the station does not say. South of the equator the feathers are on the other side.
- **The numbers** are the temperature in red and the dew point in green, in °C, and from close by the pressure in mb.
- **The sign**, mostly at the left, is the weather, if there is any: dots for rain, commas for drizzle, stars for snow, triangles for hail or ice pellets, and more of them the heavier it is. A triangle on its tip under one of these is a shower, and a
  wave through it is freezing. A bolt is a thunderstorm, two lines are mist, three are fog, and two rings are haze, smoke or dust.
  An arrow under a star is blowing or drifting snow, and two red curves are a funnel cloud or a tornado. Dots with stars are rain with snow, or something falling that an automatic station cannot tell apart.

## How the forecast for the stations is made

`tools/station_forecast.py` takes what a model has at the four points around each of 7,800 airports, by how close they are, and writes it as an airport would report it. GFS
has a map for every hour up to 120 hours after its start, and all of them are used, so only some of the last hours on the time bar are interpolated. That matters: taken from the maps of every third hour, one in three of the stations with
rain or snow in between would have it when the real map has none, or the other way round, and one in four would have another amount of clouds. AIGFS has every sixth hour, with the maps halfway that are [made for it](#how-the-hours-in-between-are-made), and GEOS-FP every third. The
hours between those are a mixture, and the card says so.

- **Temperature and dew point** are brought from the height of the ground in the model to that of the airport, with 5 °C for each kilometre. For the one station in ten where the two are more than 200 m apart, that brings the
  mistake in the temperature from 3.4 to 2.9 °C. The list of stations has the height of 20 small airports in the US in feet where it should be in metres, and those are put right.
- **Clouds** are those low down, and half of those at middle heights. High ones are left out, because automatic stations hardly see them. That fits what airports report much better than all clouds together. A ceiling is
  how high above the airport the clouds are that cover more than half of the sky, or above the ground in the model where that is lower. One of a few hundred feet is mostly fog in the model: of those up to 300 ft, one in four was reported as 500 ft or less.
- **Gusts** are given from 20 knots on, when they are at least 5 knots above the wind.
- **Rain and snow** show from 0.1 mm an hour on, as on the maps, and only as rain, snow, freezing rain or ice pellets. At 3 °C or more, snow is taken for rain, and freezing rain from 1 °C on. Most of that is at airports that are lower than the ground in the model.
- **Fog, mist, how far one can see, and thunderstorms** are not in it. In the same test, all ways that were tried to find fog or thunderstorms in GFS were wrong about nine times in ten or more.

Tested on 32 forecasts of GFS, for the 20th of each month of 2026, against what about 5,000 airports then reported: 61,000 reports, most of them compared with three forecasts. What is above was chosen with other days. The numbers are how far
the forecast was off on average, and how often it was right:

| | About 14 hours ahead | 2.5 days | 4.5 days |
| --- | --- | --- | --- |
| Temperature | 1.9 °C | 2.1 °C | 2.4 °C |
| Dew point | 2.1 °C | 2.3 °C | 2.6 °C |
| Wind, and its direction from 8 knots on | 2.8 knots, 22° | 3.1 knots, 26° | 3.5 knots, 33° |
| Pressure | 1.3 mb | 1.8 mb | 2.5 mb |
| Clouds, of the five steps from none to overcast | 47% the same, 74% within one | 44%, 71% | 41%, 67% |
| Rain or snow, at stations that report weather at all: how much of what they reported the forecast had, and how much of what the forecast had they reported at that moment | 55%, 34% | 47%, 30% | 40%, 25% |
| Ceiling under 3,000 ft, in the same way | 44%, 61% | 44%, 55% | 39%, 49% |
| Gusts, in the same way | 41%, 26% | 35%, 25% | 33%, 21% |

So temperature, wind and pressure are good to go by, and rain, clouds and gusts say what kind of day it is and not what happens at that minute. Snow, freezing rain and ice pellets have the
weaknesses that are [described for the maps](#how-good-the-precipitation-type-of-aigfs-is).

## How measured air quality is compared with the model

A circle has the colour that the model has for the same amount. So where the two agree, a circle nearly disappears in what is around it, and where it is darker or brighter, the model has too much or
too little. The card has both numbers, and that of the model is for the same hour as the measurement, and not for the time on the bar. The menu has the average of each network, until when that has measured, and the average of the model at those places. While the circles show, Day and night does not darken
the colours of the model, so that the two can be compared. When the forecast shows
a time that is more than two hours from now, the circles are hidden.

`tools/update_monitors.py` works that out, every 30 minutes:

- **AirNow** is taken as it is. Only codes for broken monitors and amounts that cannot be are left out. A little less than zero is normal in clean air, and the card says "under" for it.
- **Sensor.Community** has sensors that are stuck, stand indoors by mistake or next to a chimney. Left out are those that say exactly 0, or 500 µg/m³ and more, which nearly always are broken ones, and those that are more than four times
  above or below the median of at least three others within 30 km, or ten times within 200 km. 2 µg/m³ are added to both before that, because in clean air small differences are many times. The rest are put together for each
  point of the model, a quarter of a degree apart, and the median is shown, at the mean of where they are. Where there are too few others to check with, the card says so, and one of those that is more than 200 km from any town is left out, because it is
  probably not where it says. The limits are a choice made here, not a published method.
- **The model** is GEOS-CF, between the points and the maps around, as on the globe, at the middle of the hour that was measured.

A point of the model is the mean of about 25 km, and a monitor is in one place, often in a city or at a road. So they never agree completely, least of all for nitrogen dioxide, sulfur dioxide and carbon monoxide, and for ozone at night,
which the exhaust of cars uses up near the ground. For the hours around 01:00 UTC on 28 December 2026:

| | Places | Measured, on average | GEOS-CF there | How well the pattern matches, 1 being best |
| --- | --- | --- | --- | --- |
| PM2.5, AirNow | 1,266 | 7.6 µg/m³ | 13 µg/m³ | 0.52 |
| PM2.5, Sensor.Community | 2,037 | 6.4 µg/m³ | 23 µg/m³ | 0.69 |
| Ozone | 877 | 23 ppb | 43 ppb | 0.54 |
| Nitrogen dioxide | 416 | 11 ppb | 6.6 ppb | 0.43 |
| Sulfur dioxide | 264 | 0.5 ppb | 1.8 ppb | 0.16 |
| Carbon monoxide | 153 | 365 ppb | 167 ppb | none |

That is one winter night and says little about other days, but too many fine particles in winter are what NASA found too. Most of Europe has no official monitors here yet: those of the European Environment Agency come as thousands of
files, and [OpenAQ](https://openaq.org/), which has them and many others in one place, needs a free key.

## Keys

| Key | What it does |
| --- | --- |
| W, A, S, D | Turn the globe: north, west, south and east, for as long as they are down. Two at once go diagonally |
| Left, right | One picture back or on, and stop there. With the focus in the player, only the radar moves. The radar goes in steps of ten minutes, the clouds from one satellite picture to the next, ten minutes or, further back, an hour apart, and the forecast in steps of an hour. While Radar is on, the clouds follow it. With pressure lines and clouds or radar together, it is one line of time: right from the newest picture goes into the forecast, and left from now goes into the past hours. |
| B, E | The beginning of the forecast, which is now, and its end, up to 5 days ahead. Without a forecast, or with the focus in the player of the radar, the oldest and the newest picture of the radar, or of the clouds while Radar is off. What is playing stops there |
| C | The next unusual event, with its card: those of now and of the next days, in the order of the menu, and after the last one the first again. After a click on one, it goes on from there |
| Space | Pause whatever is playing, or play again what was last used |
| M | Take the weather from the next model, of GFS, AIGFS, GEOS-FP and NGM, at the same place and time, or the closest time that it has. One that does not have the layer that is on is left out |
| +, −, 0 | Zoom in, zoom out, and the whole globe |
| Enter | What is in the middle of the globe |

They work anywhere on the page, and the menu has a list of them, `#keys` in `site/index.html`, but not on phones. A button, a switch or a picker keeps its own keys while it has the focus: Space and Enter press it, and the arrows pick a level or a model.

## Files

- `site/index.html`, `site/css/site.css`: the page and its controls. `site/js/failed.js` says so if the program does not load
- `site/js/main.js`: starts everything and lists the layers in the menu
- `site/js/menu.js`: the menu and its groups, and the card that opens when something is tapped
- `site/js/view.js`: where the camera is, and the maths between the screen and the Earth
- `site/js/controls.js`: mouse, touch and keyboard
- `site/js/fires.js`, `cyclones.js`, `warnings.js`, `watches.js`: what happens now, each with a `Feed` from `feed.js`. `alerts.js` has what
  warnings and watches share: their colours, their outlines and what the card says
- `site/js/storms.js`, `outlook.js`: the danger of each storm over the US, which the page fetches from NOAA itself, and the outlook for the coming days
- `site/js/unusual.js`: the red circles and what their cards say. `pulses.js` draws the circles
- `site/js/stations.js`: the weather stations. `station-draw.js` draws one, and puts the letters of a METAR into words. `station-forecast.js` has what the model
  has at the same stations, on the map and on the card
- `site/js/monitors.js`: the circles of measured air quality, and what their cards say
- `site/js/pilots.js`: what pilots report about turbulence. `flight-warnings.js` has the warnings for aircraft, and `flight-draw.js` the signs of both
- `site/js/radar.js`: the radar layer. `radar-tiles.js` fetches its pictures and turns their colours back into numbers
- `site/js/clouds.js`, `nightlights.js`: pictures of the whole Earth, drawn with `picture.js`
- `site/js/player.js`: the player of the radar, with its bar and buttons
- `site/js/film.js`: the clock of a loop of the past hours, which the clouds and the radar have, and how to stop it
- `site/js/weather.js`: the weather and air layers, turbulence and icing, and their levels. `weather-draw.js` has their colours and lines,
  `forecast.js` their data, from which model it is, the time that is showing, and what is between two maps, `field-build.js` unpacks a file, `ramp.js` holds a
  colour scale, `streaks.js` draws the moving wind, and `timebar.js` is the time slider with the picker for
  the model and the start of each run, the key to the colours and the picker for a level
- `site/js/skewt.js`: draws the skew-T on the card. `sounding.js` works out the parcel, CAPE and the other numbers, and `soundings.js` fetches the air above a place and mixes
  the points of the model around it
- `site/js/outlines.js`, `names.js`, `grid.js`, `daylight.js`: the map layers. `outlines.js` has the borders of the counties too, and `names.js` all names, with the cities
- `site/js/surface.js`, `lines.js`, `dots.js`, `overlay.js`: ways to draw, described below
- `site/js/three/`: three.js, which draws in 3D. It is a copy, so that no code comes from another server
- `tools/update_events.py`: fetches the live files
- `tools/update_stations.py`: fetches the reports of the weather stations, and says from which zoom each shows. `QUIET` there has the countries where airports that send none have the forecast too
- `tools/update_monitors.py`: fetches what air quality monitors measure, checks the citizen sensors, and looks up what GEOS-CF has at the same place and hour. A network more is a function like `airnow()` there, in `NETWORKS`
- `tools/update_pilots.py`: fetches the reports of pilots and the warnings for aircraft
- `tools/update_alerts.py`: fetches the counties and rivers of the US weather warnings and watches, and joins them
- `tools/update_outlook.py`: fetches the outlook for severe storms in the US
- `tools/update_clouds.py`: finds the clouds in what the satellites saw in the last hours, and how they move. `tools/satellites.py` fetches the pictures of each satellite and joins them
- `tools/update_weather.py`: fetches the weather forecast and shrinks it. `tools/motion.py` finds how the weather moves from one map to the next, and
  `tools/station_forecast.py` writes what the models have at the airports
- `tools/soundings.py`: fetches the air above every place from GFS, for the skew-Ts, and has what the other models need for theirs
- `tools/make_room.py`: leaves out older forecasts when the site gets too large for GitHub Pages
- `tools/update_aigfs.py`: does the same for the weather of AIGFS, and makes a map halfway between every two that it has. `tools/precipitation_type.py` works out for it whether rain, snow, freezing rain or
  ice pellets fall
- `tools/update_geos.py`: does the same for the forecasts of dust, smoke and air quality, and for the weather of GEOS-FP, where `tools/precipitation_type.py` works out what falls, except for its rain above 0 °C
- `tools/update_ngm.py`: takes the charts of the newest run of the NGM, and puts them on the grid of GFS
- `tools/update_aviation.py`: works out turbulence and icing from GFS
- `tools/update_unusual.py`: looks for unusual weather, fires, bad air and earthquakes. `tools/unusual.py` has the rules for what is extreme, `tools/normals.py` reads what is normal,
  `tools/news.py` finds the headlines, with the words of `tools/incidents.py` for what the weather did and for gas leaks, turbulence and animals, and `tools/past.py` keeps what was unusual on each day of the last three weeks.
  `tools/outlets.txt` has the news sites that count as reliable, and `tools/outlets.py` checks the links to them. `tools/namesakes.py` tells places with the same name apart, with the list in `tools/namesakes.txt`.
  `tools/discussions.py` finds what forecasters write, with the words of `tools/tongues.py`, the names of `tools/regions.py`, and `tools/abroad.py` for countries other than the US. `tools/flights.py` has the airport delays
- `tools/timer.gs`: the outside timer that starts all of these every 30 minutes, described above
- `tools/build_normals.py`: rebuilds `tools/normals/`, which says what is normal, once a year. `tools/build_air_normals.py` does so for fires and the air
- `tools/build_night_lights.py`: rebuilds the night lights from the map of a year
- `tools/build_outlines.py`: rebuilds the outlines, and the names of countries, US states and counties, from Natural Earth
- `tools/build_cities.py`: rebuilds the names of cities, after that. `tools/city_lists.json` says which places to leave out, or to show although a larger city is close
- `tools/build_namesakes.py`: rebuilds `tools/namesakes.txt`, the cities and regions by which places in the news are told apart

## Adding a layer

1. Make its mesh and add it to `scene` in `main.js`. If the page itself asks another site for the data, add that site to `connect-src` in
   the `Content-Security-Policy` in `site/index.html`, or the browser will not let it: see [security](#security).
2. Add an entry to one of the groups given to `Menu` in `main.js`: an `id`, a `name`, whether it
   starts `on`, and `set(on)`, which shows or hides the mesh. `menu.js` lists what else it may have. Its `note` shows only
   while the layer is on, so the `name` has to say what it is.
3. If its data is live, give it a `Feed`, which fetches it again every few minutes and tells the menu
   how old it is.
4. To make it answer taps, give it an `about()` that returns a function describing what was tapped, and
   call it from `tapped` in `main.js`. The card asks that function again as time passes, and closes when
   it returns null.

Call `changed()` whenever something should be drawn again. Nothing is drawn while nothing changes.

Angles are in radians. Drawing order: 0 the black Earth, 0.5 night lights, 1 daylight, 1.5 clouds, 1.6 the colours of the storm outlook, 1.7 radar, 2 to 4 fields, 5 grid,
9 to 13 outlines, 20 points, just above 20 the lines of the storm outlook, the warnings for aircraft, watches and then warnings, 21 storm tracks, 22 the red circles. Of the weather, 2 is colours, 3 pressure and height lines, and 4 wind.

- **A field on a latitude and longitude grid**, such as a weather model, is a `surface()` with the
  data as a texture. Its shader gets the point on the Earth for every pixel, poles included.
  `daylight.js` is a small example. Use plain linear filtering, without mipmaps. Keep the field at
  about 60% opacity or darker: outlines are drawn by keeping the brighter colour, so grey borders
  disappear over a bright field.
- **A picture that goes once around the Earth** is a `surface()` too, with `look()` from `picture.js`, which
  keeps it calm from far away and smooth from close by.
- **Outlines and tracks** are `lineMesh()`. Lines mix their colours where they cross, unless they are `over`, as the warnings are.
- **Many small points**, such as fires, are `dotMesh()`. It hides the ones behind the Earth, which
  ordinary three.js points do not.
- **Circles that pulse** are `pulseMesh()`. They lie on the Earth, and ask for a frame after the other while they show.
- **Words and symbols** are drawn flat, by an object with `visible(view)` and `paint(pen, view, taken)`
  that is passed to `overlay.draw()`.

## Adding a weather field

1. In `tools/update_weather.py`, add its GRIB messages to `MESSAGES`, how to store it to `FIELDS`, and the
   field itself to `make()`, in the unit you want. The names of the messages are in the `.idx` file beside
   each GFS file.
2. Add a `Ramp` of colours to `site/js/weather-draw.js`. In `site/js/weather.js`, add a layer with
   `shade()`, and its words in `key`, `values()`, `read()` and `words()`. To add a level, add it to `LEVELS`
   in both files, and to the layers that have it, and say in `SEEN` and `FASTEST` in `tools/motion.py` how its storms look and move.
3. In `main.js`, add it to the Weather group of the menu. Only one layer of colours can be on at a time, so
   list the others in its `not`. Lines may go over any of them.

GEOS-FP and AIGFS have the same weather fields as GFS, so a new one also has to be read in `sky()` in `tools/update_geos.py` and in both `own()` and `between()` in
`tools/update_aigfs.py`, with its message in `NEAR` or `ALOFT` there, and in `RHYTHM` if it changes with the time of day, and goes through `write()` in `tools/update_weather.py`. Anything else from GEOS-FP or GEOS-CF goes into `MODELS` in `tools/update_geos.py` instead, and its name into `MODELS` in
`site/js/forecast.js`. For another kind of air pollution that is all, with an entry in `AIR` in `site/js/weather-draw.js`. When
layers from several models are on, the time slider offers the hours that all of them have. A new field moves along with the storms between two maps
only if `motion()` in `site/js/forecast.js` says with which level.

A model does not need all fields. When one lacks what a layer cannot do without, which is the first of its `meshes` in `site/js/weather.js`, another model stands in and the picker says why.
What the NGM has is in `sources()` and `make()` in `tools/update_ngm.py`.

## How unusual events are found

35 °C is nothing special in the Sahara, and hardly ever happens in Norway. So `tools/update_unusual.py` compares the forecast of GFS with the weather of each place itself: with every
day since 1997 that is at most 15 days from that date in the calendar. That is about 930 days for each of the 65,000 cells of a map of one degree, which are up to 111 km wide. A cell
counts when the forecast goes beyond all of them, and is also something to notice. The kinds are heat, warmth in the cold season, cold, rain, snow, wind, and low and high
pressure, and `beyond()` in `tools/unusual.py` has the limits for each. Where more than half falls as snow, it is not rain. Cells that touch become one event, and several kinds at one place too.

- **What was before** comes from ERA5, in which the weather of the past is worked out from all measurements. It is not the record of a weather station: a cell is an average of a
  large area, and the temperature and wind are those of four moments of the day. So the numbers on the card are lower than the highest ones in a city or on a mountain.
- **What GFS gets wrong** at each place and time of year, on average and in how much it changes from day to day, was learned from its forecasts of the last two years, and is
  taken out first. Without that, about half of the heat would be false, most of it over rainforests.
- **How extreme** an event is depends on how far it goes beyond the record, and over how large an area. The same rules were used on all days from 2017 to 2026, each compared with the other years. That gives
  the number of such events in a year, by which the events are sorted, whatever their kind. Events at sea or in the far north, fires and bad air far from any town, and those further ahead, count for less, and those in the news for more.
- **Two of the other models** on the site, AIGFS and GEOS-FP, are asked whether they come at least nine tenths of the way from normal to the record, and the card says which do. NGM is not asked.
- **Fires** are compared with what the satellite Suomi NPP saw since 2012: how many detections there were in a cell in 24 hours. The page has those of its two successors, which see about as many each, so the mean of the
  two counts. A cell needs over 100 more than normal, and more than there ever were around that date in it or the eight around it. So the fires that farmers light every year get no circle, and neither
  do gas flares. But a fire that does great harm in a few hours, or under thick smoke, can be too small on this count. Fires within 25 km of a volcano that NASA EONET has as active are called that.
  The satellites pass at about 1:30 at night and in the afternoon, and what they saw arrives three or four hours later, so for some hours each day the count misses a pass. A fire that was found therefore stays for six hours.
- **The air** is judged by its fine particles, PM2.5, as the mean of a day in the forecast of GEOS-CF. What was before is also from that model, not from measurements: since 2023 of the version that the
  page has, and from 2018 to 2022 of the one before, which was first made to look like it, by comparing the two on every fourth day that both have, and in Africa also by bringing down what is before
  a drop in April 2020 that only the model had. A cell needs at least 35.5 µg/m³, from where the US call the air
  unhealthy for sensitive people. The event is called smoke or dust if GEOS-FP has a lot of that in the sky there, and else just bad air. The forecast of GEOS-CF is as high as the record on average, up
  to four days ahead, so nothing is taken out.
- **Earthquakes** are from GDACS: those with an orange or red alert, because many people live where it shook hard, and the others from magnitude 5 on, if they are rare enough, or many news sites tell of them. Those that follow nearby within three weeks belong to the first.
- **The news** is from GDELT, which reads news sites in many languages. Only those in `tools/outlets.txt` are used, see [below](#which-news-sites-count). A headline counts if it names a kind of weather, fires, bad air, a volcano or an earthquake and says that it is out of the ordinary, in English, Spanish, Portuguese, French, German
  or Italian. It also counts if it names weather and says that it cut the power of many people, stopped flights, trains or roads, or caused an accident. If at least half of the headlines about an event say so, that is in the title of the card.
  Power cuts, delays and accidents that no headline ties to the weather do not count. Next to a fire, bad air, a volcano or an earthquake that was found here, a headline only has to say that it does harm, but not that there is only a risk, or a trial.
  Headlines go with the event near the place that the article is about. Where at least four sites have one and there is no such event, they make a circle of their own. For a fire, bad air or a volcano that does harm but is not called unusual, that takes five sites.
  That is only called heavy snow, heat or cold if GFS has it there too, from yesterday to tomorrow: at least about 5 cm of snow in a day within 150 km, or a day that comes at least half way from normal to the record. Otherwise headlines that are only about that do not count, and one that is about something else too counts only for that.
  But if a headline says that the snow cut the power, stopped the traffic or caused an accident, or if at least twelve sites have it, it counts as a storm, because models miss some of the snow in the mountains.
- **Where a story is** also comes from GDELT, which often takes a village for a city with the same name. So `tools/namesakes.py` compares its places with `tools/namesakes.txt`, which has 33,000 cities and the regions of nearly all countries. A place that is not in there is taken for the city or region of that name in the
  same country, unless other places in the article are closer to the village. One abroad is taken for that of the same name in the country of the newspaper, if that is not much smaller, the title names no other state or country and the article nothing else in that other country. A city that only the text names, once or twice, and that nothing else speaks for is left out, because it is mostly a street.
  GDELT does not know some cities at all. So if the title names a city with over 50,000 people in the country of the newspaper, and no place that GDELT has, it is there, except in the US, where GDELT has them all. That leaves out names that are a part of a longer one, as in Porto Rico, and those that are mostly another word, such as Natal, which is Christmas. In Brazil the titles have two letters for a state, which count as its name. A small place can still be taken for a larger one of the same name, but in three weeks of news that was rare.
- **Gas leaks and explosions, sinkholes, planes in turbulence and animals** that do something strange count by themselves, without any weather, and only from the news: from three sites on, and for animals from two. The place is what the articles name, which for a plane can be where it started, was going to or had to land. So a few stories of the same kind from another continent are taken for misplaced ones and left out, and of several planes in turbulence on one day only the one with the most stories stays.
  Mines of war, drones, sabotage and the like are left out, as what people did, and so are fish that died of pollution.
- **The words** for all of this are in `tools/news.py` and `tools/incidents.py`. Such lists of words make mistakes: a headline can be about something else, or in the wrong place. GDELT said in December 2026 that one of its two addresses will no longer be kept up,
  so the program asks the other one first.
- **What forecasters write** is on the card word for word, with a link. The local offices of the US National Weather Service, over 120 of them, publish a discussion of their forecast several times a day, and so do the national centers for rain and snow,
  and for hurricanes while there are any. The desk for South America and the Caribbean writes about once per working day, and sometimes not for a week or more. The rest is from Germany (DWD), the Netherlands (KNMI), Spain (AEMET), Canada's prairies and Arctic, Hong Kong, and the Joint Typhoon Warning Center, in the languages that they write in. Most other
  weather services do not publish such texts, or do not allow others to use them, as those of Australia and New Zealand. The program looks for sentences that say that something is rare or near a record, by the words in `tools/tongues.py`, and
  for the time and the place that they name. The best one goes on the card of an event of that kind, unless it has several words that only forecasters know. For an event that is known, it is enough if a sentence says that it will be a lot. Where there is none,
  one office that calls something truly rare makes an event of its own, or four next to each other that expect a record of the day. An office is taken to write about what is around it, or about the town that it names, or about another state if it names only that. These rules do not understand a text, so a quote can be about something else nearby, or miss what matters most.
  Iowa State University keeps the discussions of the US, so those of the past three weeks can be read. The others are only there from when this began to read them.
- **Airport delays** are from the FAA, so only for the US: those that the weather causes and that are at least 45 minutes on average go on the card of an event within 300 km. From two hours on, they are an event of their own if there is none.
- **The past three weeks** are not old forecasts, because those can be wrong. When a day is over, it is looked at again: the weather that GFS started its forecasts of that day with, and the rain and snow of their first six hours, the air in the GEOS-CF run of
  the day before, all fires that were seen, and all headlines of the day. What goes on for several days is one event, with the numbers of its worst day. Days that are missing are filled in for as long as each run has time, so after a gap it takes a few hours until all are there. FIRMS gives the fires of
  the last seven days only, and the runs of GEOS-CF are kept for about two weeks, so what is missing for longer than that stays missing.
  At most 70 of these events are on the globe, 40 that were found here and 30 of the news alone, and the long flight delays come on top of that. When there are more, the least unusual ones are left out, and of the news those with the fewest sites compared with what their kind needs, but never an earthquake with an alert.
- **When something fails**, what was known from the forecasts, the fires or the news stays for as long as it is true. The menu shows when the forecasts or the fires were last looked at. After a day without one of them, or without one of the two lists of unsafe sites, the
  job fails, so that GitHub sends an e-mail, but the site is still published. When GitHub cannot find the new files right after the upload, which happens now and then, the job waits 45 seconds and publishes once more.

Tried on 143 old forecasts from January 2025 to December 2026, corrected with only the forecasts of the other of the two years, and with that year left out of the records. An event is right if ERA5
then had weather beyond the record there too, within a day:

| | Events | Beyond the record | At least nine tenths of the way |
| --- | --- | --- | --- |
| 1 or 2 days ahead | 575 | 76% | 94% |
| 3 days | 206 | 61% | 88% |
| 4 or 5 days | 475 | 55% | 85% |

So three to five days ahead, a circle means that something extreme is likely, not that a record will fall. Snow at four or five days is the least certain, with 41% beyond the record.

The air was tried in the same way on 87 forecasts of GEOS-CF, from August 2025 to November 2026. 85 events would have had a circle, and the record of the model then had more than ever around that date there too for 98% of those one or two days
ahead, 88% at three days and 68% at four. That says how well the model forecasts its own record. It was not compared with measurements. Fires are not a forecast. In the years before, the same rules find the fires of Greece in 2021 and 2023, Los Angeles and South Korea in 2025, and the smoke over New
York in June 2023, but not the fire on Maui in 2023, because satellites saw too little of it. From 2023 to 2025 there would have been a circle for fires or bad air of the day itself somewhere on about 60% of all days.

`tools/normals/` has all this in 16 MB, which is not part of the site. `tools/build_normals.py` and `tools/build_air_normals.py` make it, and should run once a year, with later dates in them, the first one also some months after a new
version of GFS, because that makes other mistakes, and the second one when NASA has changed GEOS-CF. Of the site, the unusual events take up about 0.9 MB, most of it what the program keeps of the past three weeks. The page itself loads 0.07 MB.

### Which news sites count

GDELT reads everything that calls itself news, also sites that copy, exaggerate or make things up. So only the news sites in `tools/outlets.txt` are used, neither the others' headlines nor how many of them report something. It has about 1,700
from over 120 countries: news agencies, public broadcasters, national, regional and long-standing local papers, and radio and TV stations with a news department. Sites that mostly take over the stories of others, tabloids that live on exaggeration, sites that spread
made-up stories, and the state media of countries where the press is not free are not in it, and nor is any site that is not known well enough.

The list was made in December 2026 with an AI model, from the 1,800 sites that had such headlines in three weeks and from other well-known newsrooms. Each site was judged twice, separately, and is only in the list if it passed both times. Nobody has asked the newsrooms, so it can be wrong
about one. To leave out a site or to add one, change its line. What readers and advertisers write on these sites does not count either: blogs, forums, press releases and sponsored articles, as far as the address shows it. `tools/outlets.py` has the names of such folders. Of the headlines of those three weeks, 55% are from sites in the list. That is why it now takes fewer of them for a circle: four instead of six.

Even a reliable site can be broken into. So before the page links to one, the program asks two free lists about it, every six hours: `security.cloudflare-dns.com`, the resolver of Cloudflare that leads nobody to sites that spread malware or steal passwords, and the list of URLhaus, 40 MB of addresses where
malware was found and is still there. If one of them has the site, its headlines go until it is off the list. A headline has a link only if both were asked about its site in the last two days. If that was not possible, or if the list of URLhaus is itself older than that, it stays without one. Both only learn the name of the news site, and nothing about who visits the page.

## Security

- **The page runs only its own programs.** Its `Content-Security-Policy`, at the top of `site/index.html`, tells the browser to run nothing but the files of this site, and to ask nobody but RainViewer, Iowa State
  University and NOAA's public files at Amazon for data. three.js is one of those files too, so that no other site can change it. For another version, take `three.module.min.js` and `three.core.min.js` from its npm package, and change the credits below.
- **Whatever comes from outside is only text.** Headlines, quotes and reports are put on the page as text and never as code. For the unusual events, letters that do not show are taken out first. Links have to be encrypted (`https`), and the site that they lead to gets neither a
  way back to this page nor its address.
- **The articles are never opened,** neither by the programs here nor by the page. They read the lists of GDELT, which have the headline, the address and the places. An article is opened when a visitor clicks on it, in a tab of its own.
- **There is nothing to steal.** The site has no accounts, no forms, no cookies and no keys, and the job that publishes it may only read this repository and write the pages.

What this cannot do: other sites are not under the control of this one. A reliable newspaper can be broken into, or show a harmful advertisement, and lists of unsafe sites learn of that only after some time. A browser that is up to date protects
against most of that.

## How the danger of storms is shown

ProbSevere finds every storm on the radars of the mainland US and works out from radar, satellites, lightning and a weather model how likely it is to bring severe weather in the next 60 minutes. Severe has the meaning that it has for the weather service: hail of an inch (2.5 cm) or more,
wind of 58 mph (93 km/h) or more, or a tornado. NOAA puts a file with all storms into its public store at Amazon every two minutes. The page asks that store for the names of the files of the last hour, and then for the newest file. It never fetches an address that does not look exactly like one of these names.

- **What is shown is up to 20 minutes old,** and mostly two to five. Older storms go, because by then they have moved on. The card says from when it is. The radar layer plays the past two hours, while the outlines are always those of now, so they only fit its newest picture.
- **A chance is not a warning.** Below 10%, where most storms are, it is only a grey outline. The warnings of the weather service, which people have looked at, are a layer of their own, and one for a storm goes first on its card.
- **The card says where a storm moves to, and not how fast.** Followed over a few minutes, 834 pairs of storms on 27 April 2026 did go the way that the file says, half of them within 11 degrees, but it had their speed about a third too low. The description of the files says that
  positive numbers mean north. In the files they mean south, and the page reads them so.
- **The outlook is something else:** what forecasters expect for a whole day and a wide area. `tools/update_outlook.py` takes it from the files that the Storm Prediction Center has for maps, checks that those of one day belong together, and keeps the last good one of a day while a file is missing.

## How turbulence and icing are worked out

The World Area Forecast Centres in London and Washington make worldwide maps of turbulence and icing, but only for airlines and weather services that are approved for them. NOAA's own maps are open, but only for the US and its surroundings. So
`tools/update_aviation.py` works both out from GFS, for the whole world.

**Turbulence** that shakes an aircraft is far too small for GFS, but the places where it comes from are not. The way is that of NOAA's
[Graphical Turbulence Guidance](https://doi.org/10.1175/JAMC-D-16-0205.1). Four signs of it are taken from the wind, the temperature and the height of 13 pressure levels: how much the wind differs from place to place, by itself and
where the wind also changes quickly with height, how much the air spreads or gathers there, and how far the wind is from its balance with the pressure. Each is counted from what is usual on the whole globe, in units
of how much it varies, and their mean is given the spread of what aircraft have measured. That makes it an eddy dissipation rate (EDR), the international measure of turbulence, which does not depend on the aircraft. For a midsize airliner,
light begins at 0.15, moderate at 0.22 and severe at 0.34 ([Sharman and others, 2014](https://doi.org/10.1175/JAMC-D-13-0329.1)).

**Icing** needs drops of water that are colder than 0 °C and not yet frozen. So the likelihood is highest from −6 to −16 °C, and falls to nothing at 1.5 °C and at −40 °C. It also needs air that is close to saturated, and rising
air makes it up to twice as likely as sinking air. This is a simpler form of the way that NOAA has for GFS, with limits that fit the reports of pilots better.

The signs and limits were chosen with 44,000 reports of pilots from 48 days of 2025 and 2026. The test is with 24 other days, the 13th of every month, at 18 UTC. The number is how often, of a pair of reports, the map has more
of it at the place of the one with it than at the place of the one without: 100% is always, and 50% is chance.

| Hours ahead | 6 | 30 | 54 | 78 | 102 | 126 |
| --- | --- | --- | --- | --- | --- | --- |
| Moderate turbulence or none, above 20,000 ft, 2,107 reports | 81% | 79% | 78% | 72% | 69% | 67% |
| The same from 9,000 to 20,000 ft, 829 reports | 77% | 77% | 77% | 77% | 73% | 73% |
| Ice or none, under 27,000 ft, 2,099 reports | 78% | 75% | 75% | 72% | 70% | 66% |

And this is what pilots above 20,000 ft said about turbulence on those 24 days, by the colour of the map for 6 hours ahead. Pilots tell of rough air more often than of smooth air, so there is less turbulence than this in all:

| On the map | Reports | Smooth | Light | Moderate or more |
| --- | --- | --- | --- | --- |
| Black | 2,663 | 36% | 50% | 13% |
| The darkest colour | 1,024 | 15% | 58% | 27% |
| Light | 411 | 10% | 51% | 39% |
| Moderate or severe | 92 | 1% | 41% | 58% |

So the map shows where turbulence is more likely, not where it is. On one more day, 27 December 2026, it was compared with NOAA's maps for the US, which have a point every 3 km. For turbulence the two were
about equally good: 81% here and 78% there above 20,000 ft with 843 reports, and 69% for both below. For icing NOAA's map was better: 73% against 68%. One day is little, and nearly all of the reports are from the US, so how good the maps are elsewhere is not known.

More detail does not help: with the points of GFS that are twice as close, the signs were no better at telling rough air from smooth.

## How the skew-Ts are made

`tools/soundings.py` keeps the air above every place for the newest forecast of each model, near the ground and at 18 levels from 1000 to 100 mb, 12 for AIGFS, in a file for each square of 20 degrees. The first click in a square
fetches up to 0.5 MB, and then all hours of it are there. Between the hours the page mixes the ones before and after, and does not move the air along as on the maps.

There is a point for every degree, because the site has no room for more. The page mixes the four around a place. Against the full columns of GFS with a point every half degree, at 3,880 places and times, half of the
temperatures are less than 0.2 °C off, near the ground and at 850 mb, half of the totals of water vapour less than 0.5 mm, and where CAPE is over 700 J/kg, half of the values less than 96 J/kg.

The page works out the numbers under the drawing itself, in `site/js/sounding.js`, in the same way for all models, so that they can be compared:

- **CAPE and CIN** are for the mean air of the lowest 15 mb, about 130 m, with the weight of its water vapour counted (virtual temperature). Where GFS itself gives more than 700 J/kg, half of the values are less than about 60 J/kg from that
  when worked out from its full columns, and less than about 120 from the points that the page has. The parcel is the dashed line.
- **0 °C at** is the highest place where the temperature goes through zero, above sea level. **PWAT** is all water vapour above the place, as the depth of rain it would make. **6 km shear** is the difference between the wind 6 km up and that near the ground.

What each model lacks near the ground is filled in:

- **AIGFS** has no humidity at 2 m. It is read off between its levels, and made damper by as much as the same reading is too dry in GFS, or a fifth of the CAPE would be missing. Its own hours are six apart, and it has nothing between 1000, 925, 850 and
  700 mb, so shallow inversions can be missing.
- **GEOS-FP** has nothing at levels under the ground or just above it. That is read off between the ground and the next level. Its wind near the ground is the mean of two hours. Its air near the ground was about 0.4 °C warmer and
  its dew point 0.9 °C higher than those of GFS on 29 and 30 December 2026, and its CAPE by the page some 500 J/kg higher where there was any to speak of. The CAPE that it gives itself is a third lower than by the page, because that starts with the air
  some 60 m up.
- **The NGM** has the humidity of its lowest layer, about 30 m up, and nothing at 2 m. Its soundings are read off between the 22 lowest of its 25 layers, on its grid with a point every 91 km, and elsewhere on that with one every 182 km.

## How the hours in between are made

Mixing two maps shows a storm twice and half as strong, at the place that it left and at the one that it goes to. So the maps are moved first. `tools/motion.py`
follows the vorticity at 850, 700, 500 and 300 mb from each map to the next, and writes how far things move, a point every 3 degrees and up to 5 kB for each
level. For an hour in between, the page moves the map before along by its part of the way, moves the map after back by the rest, and mixes the two. Pressure, thickness
and precipitation go with 850 mb, and the wind at 200 mb with 300. The wind near the ground goes with 850 mb too, but only at sea: at a coast, the strong wind of the open water would
move onto the land. Turbulence and icing go with 700 mb up to 10,000 ft, with 500 mb up to 24,000 ft and with 300 mb above. Temperature near the ground, dust, smoke and air quality are mixed without moving, because the ground does not move. While the forecast plays, the weather moves on in the same way, and does not jump from hour to hour.

GFS has real maps for every hour, so this can be checked. For four such hours, two of them about 2 days ahead and two 4 days ahead, the page is off by:

| | Moved and mixed, as here | Only mixed |
| --- | --- | --- |
| Pressure | 0.30 mb | 0.30 mb |
| Temperature | 0.4 °C | the same |
| Wind to the east 10 m above the ground | 0.4 m/s | 0.5 m/s |
| Wind to the east at 500 mb | 0.8 m/s | 1.1 m/s |
| Height of 500 mb | 2.1 m | 2.2 m |
| Vorticity at 500 mb | 1.1 × 10⁻⁵/s | 2.0 × 10⁻⁵/s |
| Precipitation, how well the pattern matches, 1 being best | 0.85 | 0.80 |

Precipitation is the weakest: a shower that lasts an hour and falls between two maps does not show at all. Where two maps do not agree on a shower, mixing them also makes it wide and weak, and
only 60% as much of the globe would have over 2 mm an hour as in the real maps. So the page raises what is in between, by up to a fifth on a scale where ten steps are twice as much: the more, the
further apart the two maps are, so steady rain stays as it is. That brings the 60% to 83%. Then the places with over 2 mm an hour are right a little more often, and those with over 10 clearly more:
of all places where the page or the real map has that much, both do in 28% instead of 21%. That was tried on eight hours of one forecast. AIGFS has the mean of six hours and no single showers, and needs none of it.

AIGFS has only every sixth hour. `tools/update_aigfs.py` makes the maps halfway in a similar way, with more care, because six hours is long. Pressure, heights and temperature follow a curve
through four maps and not a straight line. The sun and the tides of the air also change them between two maps, everywhere at its own hour. How much is taken from GFS, but only what is the same
over hundreds of kilometres, so no weather of GFS comes with it. Tested on GEOS-FP, with every second map left out, pressure was 0.3 mb off and not 0.8, and temperature 0.6 °C and not 0.9. Against 5,000
airports, at six times on 27 December 2026, the maps made this way are as close as those of AIGFS itself: 2.7 to 3.0 °C off, where GFS is 2.8 to 3.1 °C off.

AIGFS gives its precipitation only as the total of six hours, and does not say when in those it fell. The mean of the six hours fits best in their middle, which is
one of the hours in between. At its own hours, the amounts for the six hours before and after are moved half of the way to each other and mixed. Tried on GFS, which has both such
totals and the moments, the pattern of the total matches that of the moment by 0.85 in the middle and by 0.73 at the end, and that of two mixed totals by 0.78. So when rain begins
or ends can be three hours off.

## How good the precipitation type of AIGFS is

Checked against the weather that airports all over the world report every hour, where both models had precipitation and the airport is
within 200 m of the height of the ground in the model. GFS is its own type for the same six hours.

| | Right, AIGFS | Right, GFS | Freezing rain found, AIGFS | GFS | Ice pellets found, AIGFS | GFS |
| --- | --- | --- | --- | --- | --- | --- |
| 23 to 27 December 2026, forecasts for 12 hours, 2 days and 5 days ahead, 124,000 reports | 96% | 93% | 15% | 14% | none of 100 | none of 100 |
| 20 cases of ice in the winters of 2024-25 and 2025-26, 12 hours and 2 days ahead, by the forerunner of AIGFS, 236,000 reports | 89% | 85% | 40% | 34% | 14% | 41% |

The limits in `tools/precipitation_type.py` were chosen with those 20 cases, so the first row is the fairer test. Where it says rain or snow, that was right about nine times in ten or better. Freezing rain
and ice pellets are hard for every model: of the freezing rain on the map by AIGFS, airports reported something else more than half of the time, and of the ice pellets nine
times in ten. GFS finds more ice pellets because it draws them over four times as large an area, and is as often wrong. Without the help from GFS, AIGFS finds 9% of the ice pellets
in those 20 cases instead of 14%, and 38% of the freezing rain instead of 40%. In the days of December 2026 the help made no difference.

The table is for the six hours that AIGFS gives an amount for. The maps for its own hours are for three hours of one amount and three of the next. In the same 20 cases, with 196,000 reports, their type is right 88% of
the time, against 86% for that of GFS, and they find 39% of the freezing rain and 9% of the ice pellets.

## How good the precipitation type of GEOS-FP is

GEOS-FP says how much falls and how much of that is snow. Where rain falls into freezing air, it calls nearly all of it snow, so freezing rain showed as snow. Now what it calls snow, and its rain where it is below 0 °C near the
ground, goes through the same method as AIGFS, with the same limits, and without help from GFS, because GEOS-FP has enough levels. Checked against airports within 200 m of the height of the ground in the model, north of 20° N, where
GEOS-FP had precipitation and -12 to 10 °C near the ground. That leaves out the easy cases of warm rain, so the numbers cannot be compared with those of AIGFS above. Reports of rain and snow at once are left out too:

| | Right before | Right now | Freezing rain found before | Now |
| --- | --- | --- | --- | --- |
| 13 to 29 December 2026, forecasts for 9 to 27 hours ahead, 10,000 reports | 90% | 92% | 1 of 79 | 24 of 79 |
| 18 November to 12 December 2026, the analyses that forecasts start from, 7,600 reports | 92% | 93% | none of 65 | 16 of 65 |
| 24 to 26 January 2026, with an ice storm in the US, analyses by an older version of the model, 3,400 reports | 88% | 79% | 1 of 186 | 110 of 186 |

Most of the gain is snow that is now rain. Of the freezing rain on the map in November and December, airports reported something else about three times in four, mostly rain, and none of the few ice pellets were right. In the ice
storm the type was right less often than before, because there was too much ice: of 446 reports of snow with ice on the map, 185 had freezing rain and 261 ice pellets. Some of the pellets may have been real, because
airports in the US cannot report them without an observer.

Rain that GEOS-FP has just above 0 °C stays rain, although the method would often make it snow. Airports reported rain more often there: of 436 reports in November and December where the model had rain at 0.3 to 1.2 °C, and too
little warm air to melt snow by the method, 286 were rain, 130 snow and 20 both. The airports were often warmer than the model. Where they were at 0 to 1 °C too, and within 150 m of its height, 72 of 102 had snow.

## Credits

- Weather: made from NOAA's Global Forecast System, public domain, accessed from
  https://registry.opendata.aws/noaa-gfs-bdp-pds, and Artificial Intelligence Global Forecast System, public domain, accessed from
  https://nomads.ncep.noaa.gov. NOAA does not endorse this site.
- Weather by NGM: made from the forecasts of the [NGM re-creation](https://github.com/nikob8/NGM_Rebirth), which start from the weather in NOAA's GFS. It is not a product of NOAA.
- Dust, smoke and air quality, and the weather by GEOS-FP: made from the GEOS-FP and GEOS-CF forecasts, which have been provided by the Global Modeling
  and Assimilation Office (GMAO) at NASA Goddard Space Flight Center through the online data portal in the NASA Center for
  Climate Simulation. GEOS-CF is described by [Keller et al. (2021)](https://doi.org/10.1029/2020MS002413) and
  [Knowland et al. (2022)](https://doi.org/10.1029/2021MS002852). NASA does not endorse this site.
- Unusual events: what is normal weather is made from ERA5, by [Hersbach et al. (2023)](https://doi.org/10.24381/cds.adbb2d47), Copernicus Climate Change Service (C3S) Climate Data Store,
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), accessed through [WeatherBench 2](https://weatherbench2.readthedocs.io/) and [ARCO-ERA5](https://github.com/google-research/arco-era5). It contains
  modified Copernicus Climate Change Service information, 2026. Neither the European Commission nor ECMWF is responsible for any use of it. What is normal for fires is
  made from the yearly files of [NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/country/), and for the air from the record of GEOS-CF, credited above. The volcanoes are from NASA EONET, which has them from the
  [Global Volcanism Program](https://volcano.si.edu/) of the Smithsonian Institution. The headlines are found with the [GDELT Project](https://www.gdeltproject.org/),
  which must be credited with a link, and belong to the sites that they lead to. The earthquakes and their alerts are from [GDACS](https://www.gdacs.org/), of the United Nations and the European Commission.
- What forecasters write: from NOAA's National Weather Service, public domain, through the [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/) of Iowa State University, and from the Joint Typhoon Warning Center. From Deutscher Wetterdienst,
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), accessed from https://opendata.dwd.de. Bron: KNMI, [CC0](https://creativecommons.org/publicdomain/zero/1.0/). Fuente: © AEMET, the State Meteorological Agency of Spain.
  Contains information licenced under the [Data Server End-use Licence](https://eccc-msc.github.io/open-data/licence/readme_en/) of Environment and Climate Change Canada. From the Hong Kong Observatory through [DATA.GOV.HK](https://data.gov.hk/) (the Government of Hong Kong owns the rights to these texts).
  Single sentences are quoted word for word, some cut short, which "…" shows. Texts that are all in capitals are shown in small letters, and a heading before a sentence is left out. None of them has a part in this site or endorses it. Airport delays: from the US Federal Aviation Administration, https://nasstatus.faa.gov.
- Clouds: contains modified EUMETSAT Meteosat data 2026 (the page has the current year there, as EUMETSAT asks), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), accessed from https://view.eumetsat.int. The pictures that it draws there
  are free for any use under its [data policy](https://www-cdn.eumetsat.int/files/2026-01/45173%20-%20Data_Policy.pdf), but its raw data of the last hour are not. Himawari data of the Japan Meteorological Agency, accessed from https://registry.opendata.aws/noaa-himawari.
  NOAA's GOES and its Global Mosaic of Geostationary Satellite Imagery, public domain, accessed from https://registry.opendata.aws/noaa-goes and https://registry.opendata.aws/noaa-gmgsi, and GFS. None of them endorses this site.
- Night lights: made from "VIIRS/JPSS1 Lunar BRDF-Adjusted Nighttime Lights Yearly L3 Global 15 arc second
  Linear Lat Lon Grid", version 2, NASA VIIRS Land Science Investigator-led Processing System, from the
  LAADS archive centre, https://doi.org/10.5067/VIIRS/VJ146A4.002, open data, resized and with its
  brightness changed. NASA does not endorse this site.
- Turbulence and icing: worked out from NOAA's Global Forecast System. The way is that of [Sharman and Pearson (2017)](https://doi.org/10.1175/JAMC-D-16-0205.1) and of NOAA's icing potential for GFS.
- Weather stations, reports of pilots and warnings for aircraft: collected by the Aviation Weather Center of NOAA's National Weather Service, public domain, accessed from
  https://aviationweather.gov/data/api/. NOAA does not endorse this site.
- Measured air quality: from the US EPA [AirNow](https://www.airnow.gov/) program and the federal, state, local, tribal, Canadian and other agencies that run the monitors, accessed from https://files.airnowtech.org. These data are
  preliminary, and not for regulation, trends or public decisions. And from the volunteers of [Sensor.Community](https://sensor.community/), under the
  [Database Contents License](https://opendatacommons.org/licenses/dbcl/1-0/). Neither endorses this site.
- Danger of storms: ProbSevere, version 3, by NOAA and the Cooperative Institute for Meteorological Satellite Studies at the University of Wisconsin-Madison, accessed from https://registry.opendata.aws/noaa-mrms-pds, open data. Outlook for storms: the Storm Prediction Center of NOAA's National Weather Service, public domain,
  simplified a little, with colours that are lighter than its own. Neither endorses this site.
- Radar: weather data by [RainViewer](https://www.rainviewer.com/). Its free service is for personal and educational use,
  must be credited with a link, and may stop at any time. A site that earns money needs an agreement with them, or another
  source: [LibreWXR](https://github.com/JoshuaKimsey/LibreWXR) answers in the same way, with fewer countries. `SOURCE` and `CREDIT`
  in `site/js/radar.js` are what to change then, and the name in `site/index.html` and in this file.
- Unsafe sites: [URLhaus](https://urlhaus.abuse.ch/) of abuse.ch, through the lists of [urlhaus-filter](https://gitlab.com/malware-filter/urlhaus-filter), both CC0, and the resolver of [Cloudflare](https://developers.cloudflare.com/1.1.1.1/setup/#1111-for-families) that blocks malware.
- Cities: Natural Earth 5.1.2, public domain, and [GeoNames](https://www.geonames.org/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/),
  through the Python package geonamescache 3.0.2, with some names changed.
- Outlines: Natural Earth 5.1.2, public domain. Dashed borders are the ones Natural Earth marks as
  disputed, indefinite or a line of control.
- Drawing: three.js 0.185.1, MIT licence, in `site/js/three/`. The files are those of its [npm package](https://www.npmjs.com/package/three/v/0.185.1), unchanged.
- Lettering: Barlow, SIL Open Font License, in `site/fonts/`.
