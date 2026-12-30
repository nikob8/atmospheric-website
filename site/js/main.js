import { Color, PerspectiveCamera, Scene, WebGLRenderer } from 'three';
import { NAMES, describe, ink } from './alerts.js';
import { Clouds } from './clouds.js';
import { Controls, letterOf } from './controls.js';
import { Cyclones } from './cyclones.js';
import { Daylight } from './daylight.js';
import { clock } from './feed.js';
import { Fires } from './fires.js';
import { FlightWarnings } from './flight-warnings.js';
import { Grid } from './grid.js';
import { shared } from './lines.js';
import { Card, Menu } from './menu.js';
import { KEY as MONITOR_KEY, Monitors } from './monitors.js';
import { Names } from './names.js';
import { NightLights } from './nightlights.js';
import { Outlines } from './outlines.js';
import { KEY as RISK_KEY, Outlook } from './outlook.js';
import { Overlay } from './overlay.js';
import { KEY as REPORT_KEY, Reports } from './pilots.js';
import { Player } from './player.js';
import { Radar } from './radar.js';
import { SkewT } from './skewt.js';
import { Soundings } from './soundings.js';
import { KEY as FORECAST_KEY, StationForecast } from './station-forecast.js';
import { KEY as STATION_KEY, Stations } from './stations.js';
import { KEY as DANGER_KEY, Storms } from './storms.js';
import { body } from './surface.js';
import { Timebar } from './timebar.js';
import { Unusual } from './unusual.js';
import { View } from './view.js';
import { Warnings } from './warnings.js';
import { Watches } from './watches.js';
import { FLUFF, Weather } from './weather.js';

const $ = id => document.getElementById(id);
const RAD = Math.PI / 180, HOUR = 3600000;
const COARSE = matchMedia('(pointer: coarse)').matches; // fingers
const LOW = matchMedia('(max-height: 500px) and (max-width: 1239px)'); // where site.css hides the time bar behind a skew-T
const AT_STATION = ['temperature', 'falls', 'wind', 'pressure']; // of the weather by the model, what a card about a station has already

function start() {
  const canvas = $('globe');
  let renderer;
  try {
    renderer = new WebGLRenderer({ canvas, antialias: false, alpha: false, depth: false, stencil: false, powerPreference: 'high-performance' });
  } catch {
    $('message').textContent = 'This browser could not start 3D graphics (WebGL 2), which the globe needs. Try another browser, or turn on hardware acceleration in its settings.';
    return;
  }
  $('menu').hidden = $('zoom').hidden = false;
  renderer.setClearColor(new Color(0, 0, 0), 1);

  const view = new View(), scene = new Scene();
  const camera = new PerspectiveCamera(view.fov, 1, .01, 100);
  camera.rotation.order = 'YXZ';

  // The frame loop runs only while something changes, so a still globe costs nothing. While only the
  // wind, the clouds, the radar or the rings of unusual events move, stale is false, and half the frames are enough.
  let frame = 0, last = 0, drawn = 0, stale = true, menu = null;
  const again = () => { frame ||= requestAnimationFrame(draw); };
  const changed = () => { stale = true; again(); };
  const arrived = () => { menu?.refresh(); card.refresh(); forget(); changed(); };
  /** A place where there was nothing must not open a card by itself later. Weather or the radar may still have to arrive. */
  const forget = () => { if (!Object.entries(weather.layers).some(([id, { on }]) => on && id !== 'metar') && !radar.awaited && $('card').hidden) card.show(null); };

  const overlay = new Overlay($('names'));
  const outlines = new Outlines(changed), grid = new Grid(), daylight = new Daylight(), names = new Names(overlay.pen, arrived);
  const fires = new Fires(arrived), cyclones = new Cyclones(arrived), warnings = new Warnings(arrived), watches = new Watches(arrived), unusual = new Unusual(arrived);
  const weather = new Weather(arrived, () => card.refresh());
  const radar = new Radar(arrived), stations = new Stations(arrived), reports = new Reports(arrived, () => weather.flight), sigmets = new FlightWarnings(arrived);
  const storms = new Storms(arrived, place => names.town(place)), outlook = new Outlook(arrived, () => { measure(); changed(); });
  const monitors = new Monitors(() => weather.layers.air.showing, arrived), expected = new StationForecast(stations, weather);
  const soundings = new Soundings(weather.forecast, arrived);
  const clouds = new Clouds(COARSE || !!navigator.connection?.saveData, map => renderer.initTexture(map), arrived), lights = new NightLights(COARSE || renderer.capabilities.maxTextureSize < 8192, arrived);
  scene.add(body(), lights.mesh, daylight.mesh, clouds.mesh, outlook.mesh, radar.mesh, weather.group, grid.group, outlines.group, fires.group, outlook.group, sigmets.group, watches.group, warnings.group, cyclones.group, unusual.group);

  const card = new Card(() => { measure(); changed(); }), timebar = new Timebar(weather, radar, () => { measure(); changed(); });
  const expects = place => [outlook.line(place)].filter(Boolean);
  const onRadar = seen => seen ? [seen.title.includes('radar') ? seen.title : `${seen.title} on radar`] : [];
  /**
   * The warnings and watches at a place, and the small warning that was tapped, with what the radars see and the weather.
   * Fires go before those that are not urgent. Or else the outlook for storms, or only the radars and the weather. sign: the warning for aircraft whose sign was tapped, which goes before all but the urgent ones.
   */
  const about = (place, near, tapped, sign) => {
    const name = where(place);
    return () => {
      const alert = describe([...warnings.at(place, tapped), ...watches.at(place), ...sigmets.at(place, sign)]);
      const event = (alert?.urgent || sign ? alert : fires.about(place, near)) ?? alert;
      if (event?.beside) return { ...event, name }; // the weather would be that of another place
      const more = weather.lines(place), seen = radar.about(place, name, more);
      if (!event) {
        const expected = outlook.about(place, name);
        if (expected) return { ...expected, name, lines: [...expected.lines, ...onRadar(seen), ...more] };
        const said = seen ?? weather.about(place, name);
        return said && { ...said, name };
      }
      return { ...event, name, lines: [...event.lines, ...expects(place), ...onRadar(seen), ...more] };
    };
  };
  /**
   * What a weather station, a pilot, an air quality monitor or ProbSevere about a storm says, with the first of the warnings and watches there, what the radars see and the weather of
   * the forecast. An urgent warning there, or the one that was tapped beside it, goes before all that. layer: stations, expected, reports, monitors or storms.
   * With both kinds of stations on, the card goes from what one reports to what is expected there, and back, with the time.
   * spot: the place that was tapped in the outline of a storm. For as long as the storm is there, the card is about that place, and then about the middle of the storm.
   */
  const report = (layer, station, tapped, spot) => {
    let gone = false; // once the station is hidden, its card does not come back with it
    const place = [stations, expected].includes(layer);
    return () => {
      const now = place ? [stations, expected].find(layer => layer.visible()) : layer, said = !gone && now?.about(station);
      gone = !said;
      if (gone) return null;
      const model = place ? expected.lines(station) : []; // the same by the model, if that is on
      const there = spot && storms.over(station, spot), at = there ? spot : station;
      const more = weather.lines(at, layer === monitors ? ['air'] : model.length ? AT_STATION : []), when = more.pop(), same = model.length && when === expected.when;
      const here = [...warnings.at(at, spot && !there ? null : tapped), ...watches.at(at), ...sigmets.at(at)];
      const alert = describe(layer === storms ? [...along(station, here, there), ...here] : here);
      const echo = onRadar(radar.about(at)), others = !when || same ? more : [`${when}:`, ...more]; // says first what it is, or it could be taken for what the station reports
      const rest = now !== expected ? [...echo, ...model.length ? [`${expected.when}:`, ...model] : [], ...others] : same ? [...others, ...said.rest, ...echo] : [...said.rest, ...echo, ...others];
      if (alert?.urgent) return { ...alert, name: said.title, lines: [...alert.lines, `${said.title}:`, ...said.lines], hours: said.hours, coming: said.coming, rest };
      return { ...said, lines: [...alert ? [`${alert.title}${alert.also ? `, ${alert.also}` : ''}. ${alert.when}`, ...layer === storms ? alert.others : []] : [], ...said.lines], rest }; // a storm lies over a whole area, so its card has all that is under it
    };
  };
  /** The urgent warnings that some part of a storm is in, without those in here. there: whether the card is about a place that was tapped, which they are beside then. */
  const along = (storm, here, there) => {
    const found = new Map(storms.places(storm).flatMap(place => warnings.at(place)).filter(({ urgent }) => urgent).map(area => [area.url, area]));
    for (const { url, beside } of here) if (!beside) found.delete(url);
    return [...found.values()].map(area => there ? { ...area, beside: true, rank: 4.5 + area.rank / 100 } : area); // after the urgent ones at the place itself, which have up to 4, and before all others
  };
  /** Whether a click on a place has a skew-T to show: with weather on the globe by a model that has the air above it for that hour. */
  const airy = place => weather.on && weather.forecast.weathered && soundings.over(place);
  /** Another card about the same place. The button that was pressed for it goes, so the keyboard needs a place to be. */
  const swap = ask => { card.show(ask); $('card').focus({ preventScroll: true }); };
  /** The same card with a button for the skew-T of its place, while there is one. */
  const aired = (ask, place) => () => {
    const said = ask();
    return said && airy(place) ? { ...said, air: { text: 'Skew-T', go: () => { swap(air(place, ask)); aside(place); } } } : said;
  };
  /**
   * The skew-T for a place, with the values of the layers there. back: the card to go back to, about a station or an event, if it was opened from
   * there. Warnings and watches have a line here, and a button for the rest, unless that goes back.
   */
  const air = (place, back) => {
    const first = back?.(), name = first?.name ?? first?.title ?? where(place); // it stays, also at an hour that the station says nothing about, so it is not that of a warning, which ends
    const ask = () => {
      const found = airy(place) && soundings.at(place), old = back?.(), alert = describe([...warnings.at(place), ...watches.at(place), ...sigmets.at(place)]);
      if (!found) return (back && aired(back, place)()) ?? about(place, 0)();
      const lines = [...expects(place), ...onRadar(radar.about(place)), weather.read(place), LOW.matches && `${weather.forecast.weather.name} forecast for ${clock(soundings.time)}`];
      if (alert) lines.unshift(`${alert.title}. ${alert.when}`);
      if (found.failed) lines.push('The air above did not load. Trying again.');
      return {
        title: name, lines: lines.filter(Boolean), coming: found.coming,
        plot: found.failed ? null : { name: `${found.name ?? 'coming'} ${view.width} ${view.height}`, draw: (width, last, height) => found.about ? new SkewT(found.about, { south: place.lat < 0, filled: found.filled, width, height, pointed: last?.pointed }) : blank(height + 89, last?.pointed) },
        action: old ? { text: 'Back', go: () => swap(aired(back, place)) } : alert ? { text: alert.link?.text ?? 'More about it', go: () => swap(aired(about(place, 0), place)) } : null,
      };
    };
    return Object.assign(ask, { spot: place });
  };
  /** Room for a drawing that is on its way, which keeps the height that was pointed at, and the keyboard. */
  const blank = (height, pointed) => {
    const node = document.createElement('p');
    node.textContent = 'Loading the air above';
    node.style.height = `${height}px`;
    node.tabIndex = -1;
    return { node, pointed, focus() { node.focus({ preventScroll: true }); } };
  };
  /** A ring on the globe where the skew-T is from. */
  const spot = {
    visible: () => !!card.ask?.spot && airy(card.ask.spot) && !$('card').hidden,
    paint(pen, view, taken) {
      const { x, y, facing } = view.project(card.ask.spot.lon, card.ask.spot.lat);
      if (facing < .05) return;
      taken.push([x - 9, y - 9, x + 9, y + 9]);
      for (const [color, width] of [['#000', 5], ['#fff', 1.8]]) {
        pen.strokeStyle = color;
        pen.lineWidth = width;
        pen.beginPath();
        pen.arc(x, y, 6, 0, 7);
        pen.stroke();
      }
    },
  };
  let moving = 0;
  const settle = () => { clearTimeout(moving); $('card').style.pointerEvents = ''; };
  /** The middle of the larger part of the globe that the card leaves free: above it or to its right. */
  const clear = box => {
    const radius = view.focal / Math.sqrt(view.dist ** 2 - 1), x = view.width / 2, y = view.height / 2;
    const top = Math.max(0, y - radius), right = Math.min(view.width, x + radius);
    return box.top - top > right - box.right ? [x, (top + box.top) / 2] : [(box.right + right) / 2, y];
  };
  /** Turn the globe so that a place comes out from under the card. When it was tapped, only after a moment, because that may be the first half of a double click, which must reach the globe. */
  const aside = (place, tapped = false) => {
    const { x, y } = view.project(place.lon, place.lat), box = $('card').getBoundingClientRect();
    if (x < box.left - 20 || x > box.right + 20 || y < box.top - 20 || y > box.bottom + 20) return;
    const go = () => { settle(); controls.bring(place, ...clear(box)); };
    if (!tapped) { go(); return; }
    $('card').style.pointerEvents = 'none';
    moving = setTimeout(go, 300);
  };
  let pointer = null, hint = COARSE ? 'Drag to rotate, pinch to zoom' : 'Drag to rotate, scroll to zoom';
  const controls = new Controls(canvas, view, {
    changed,
    touched() {
      hint = '';
      if ($('layer-spin').checked) { $('layer-spin').checked = false; menu.refresh(); }
      settle();
    },
    pointed(p) { pointer = p; if (p && frame === 0) changed(); },
    tapped(p) {
      const reach = COARSE ? 22 : 12, place = view.unproject(...p);
      const near = reach / view.scale, warning = warnings.tapped(p, view, reach);
      const event = unusual.at(p, view, place && airy(place) && !COARSE ? 6 : reach), storm = cyclones.at(p, view, reach), sign = sigmets.signed(p, view, reach);
      const beside = ({ away }) => away > 8 && place && fires.about(place, 6 / view.scale); // not on its circle or its numbers, but on a fire
      const found = storms.at(p, view, reach), cell = found && !beside(found) && !(found.weak && place && (warning || describe([...warnings.at(place), ...watches.at(place)]))) ? found : null; // a weak storm matters less than a warning
      const spot = cell?.within && place ? place : undefined;
      const [station] = [stations, expected, reports, monitors].map(layer => ({ layer, ...layer.at(p, view, reach) })).filter(found => found.item && !beside(found)).sort((a, b) => a.away - b.away);
      // Within 12 pixels, the line under the pointer has named the event.
      const first = event?.over && (warning || storm || station || sign || cell) ? event.away <= reach / 2 && !(station?.away < event.away || sign?.away < event.away) // what is past only if it is meant
        : event && !(event.away > 12 && (station?.away < event.away || sign?.away < event.away));
      if (first && !(storm?.away < event.away + 3)) { travel(event.item, unusual.describer(event.item, reveal), true); return; }
      const signed = sign && !(station?.away <= sign.away) && sign.item;
      const thing = storm ? [cyclones.describer(storm.item), storm.item] : signed ? [about(signed, near, warning, signed), signed] : station ? [report(station.layer, station.item, warning), station.item] : cell ? [report(storms, cell.item, warning, spot), spot ?? cell.item] : null;
      if (thing) card.show(aired(...thing));
      // On the map itself: the skew-T, but first what is urgent there, or a fire or a small warning that was meant.
      else if (place && airy(place) && !(warning || fires.about(place, near) || describe(warnings.at(place))?.urgent)) card.show(air(place));
      else card.show(place && aired(about(place, near, warning), place));
      forget();
      if (place && !$('card').hidden) aside(place, true);
    },
  });

  /**
   * Show a card about a place, and turn the globe to it and closer, so that it is beside the card. When it was tapped, only after a moment,
   * because that may be the first half of a double click, which must reach the globe and not a link on the card.
   */
  function travel(place, ask, tapped = false) {
    settle();
    card.show(aired(ask, place));
    const box = $('card').getBoundingClientRect(), beside = box.top < view.height / 2 + 30 && box.right > view.width / 2 - 30;
    const over = beside && view.width - box.right < 120; // a phone has no room beside the card, but above it
    const closer = 1 + (view.fitDist - 1) / Math.max(3, Math.min(view.zoom, 8)), dist = tapped ? Math.min(view.dist, closer) : closer;
    const go = () => { settle(); controls.bring(place, over || !beside ? view.width / 2 : (box.right + view.width) / 2, over ? box.top / 2 : view.height / 2, dist); };
    if (tapped) {
      $('card').style.pointerEvents = 'none';
      moving = setTimeout(go, 300);
    } else go();
    if (view.width < 700) { menu.show(false); $('card').focus({ preventScroll: true }); }
  }

  /**
   * Switch on the layer that an unusual event is about. If it is of a forecast, then the one that it was found in, at the hour when it is strongest.
   * Fires are small, so go close enough to see them around the circle.
   */
  function reveal(event) {
    const { layer } = event.kind, box = $(`layer-${layer}`);
    if (layer === 'wind') weather.land('wind', '');
    if (layer === 'air') weather.land('air', 'pm25');
    if (!box.checked) box.click();
    if (layer !== 'fires') {
      film().rest();
      (used = weather.forecast).look(layer === 'air' ? 'geos-cf' : 'gfs', event.peak ? Date.parse(event.peak) : Math.max(Date.now(), event.from)); // the news has no hour
      timebar.refresh();
    }
    const wide = view.width >= 700, dist = layer === 'fires' ? Math.min(view.dist, 1 + view.focal * RAD / 180) : view.dist; // a degree is 180 pixels
    if (wide && dist < view.dist) controls.bring(event, ($('card').getBoundingClientRect().right + view.width) / 2, view.height / 2, dist);
    if (wide) return;
    card.show(null); // it leaves too little of the globe to see
    controls.bring(event, view.width / 2, view.height / 2, dist);
    canvas.focus({ preventScroll: true });
  }

  // Layers, as the menu shows them. menu.js says what each may hold.

  const show = kinds => on => { for (const kind of kinds) outlines.hidden[on ? 'delete' : 'add'](kind); };
  const forecast = (id, name, note, more) => ({ id, name, note, on: false, set: on => { weather.set(id, on); timebar.refresh(); card.refresh(); }, ...more });
  const aloft = id => { const where = weather.where(id); return `${where[0].toUpperCase()}${where.slice(1)}`; };
  menu = new Menu([
    { name: 'Special events', layers: [
      {
        id: 'cyclones', name: 'Cyclones', on: true, set: on => { cyclones.on = on; card.refresh(); },
        note: () => `Hurricanes, typhoons and tropical storms. ${cyclones.feed.fresh && !cyclones.list.length ? 'None active. ' : ''}${cyclones.feed.note}`,
        list: () => cyclones.list.map(c => ({
          name: c.name, detail: c.speed, at: c.at,
          go: () => travel(c, cyclones.describer(c)),
        })),
      },
      {
        id: 'warnings', name: 'US weather warnings', short: 'US\u00a0warnings', on: true, set: on => { warnings.on = on; card.refresh(); },
        note: () => `Solid lines: dangerous weather is there or on its way. ${warnings.note}`,
        key: Object.entries(NAMES).map(([kind, name]) => [name, ink(kind)]),
      },
      { id: 'watches', name: 'US weather watches', short: 'US\u00a0watches', note: () => `Dashed lines in the same colours: dangerous weather is possible. ${watches.note}`, on: true, set: on => { watches.on = on; card.refresh(); } },
      {
        id: 'storms', name: 'US storm danger', short: 'US\u00a0storm\u00a0danger', on: true, set: on => { storms.on = on; card.refresh(); }, note: () => storms.note, hidden: () => storms.hidden, key: DANGER_KEY,
        list: () => storms.rows.map(({ storm, ...row }) => ({ ...row, at: storm.id, go: () => travel(storm, report(storms, storm)) })),
      },
      {
        id: 'outlook', name: 'US storm outlook', short: 'US\u00a0storm\u00a0outlook', on: false, set: on => { outlook.on = on; outlook.refresh(); card.refresh(); }, note: () => outlook.note, key: RISK_KEY,
        not: ['temperature', 'precipitation', 'wind', 'upper', 'combined', 'turbulence', 'icing', 'haze', 'air', 'monitors'],
      },
      {
        id: 'unusual', name: 'Unusual events', on: true, set: on => { unusual.on = on; card.refresh(); },
        note: () => `Red circles: weather, fires or air that is extreme there at this time of year, strong earthquakes and strange news. Hollow ones are forecast. ${unusual.feed.fresh ? `${unusual.list.length || 'None'} now or in the next days. ` : ''}${unusual.feed.note}`,
        list: () => unusual.rows.map(({ event, ...row }) => ({ ...row, go: () => travel(event, unusual.describer(event, reveal)) })),
      },
      {
        id: 'unusualpast', of: 'unusual', name: 'Past three weeks', on: true, set: on => { unusual.over = on; card.refresh(); },
        note: () => `Small pale dots. ${unusual.feed.fresh ? `${unusual.past.length || 'None'} so far` : ''}`,
        list: () => unusual.pastRows.map(({ event, ...row }) => ({ ...row, go: () => travel(event, unusual.describer(event, reveal)) })),
      },
    ] },
    { name: 'Weather', note: () => weather.forecast.note(), layers: [
      forecast('temperature', 'Temperature', () => weather.warmth, { not: ['radar', 'precipitation', 'wind', 'upper'] }),
      forecast('precipitation', 'Precipitation', () => `Rain, snow, freezing rain or ice pellets. ${weather.estimate}Snow is taken to be ${FLUFF} times as deep as its water. Comes with pressure and thickness`, { not: ['radar', 'temperature', 'wind', 'upper'], with: ['pressure', 'thickness'] }),
      forecast('wind', 'Wind', () => weather.breeze, { not: ['radar', 'temperature', 'precipitation', 'upper'] }),
      forecast('upper', 'Height, vorticity and wind', () => `${aloft('upper')}. ${weather.windless}Height lines blue up to ${weather.cold / 10} dam, red above`, { not: ['radar', 'temperature', 'precipitation', 'wind', 'pressure'] }),
      forecast('combined', '500 mb height, wind and surface temperature', () => weather.stacked, {
        short: '500\u00a0mb and temperature', not: ['radar', 'temperature', 'precipitation', 'wind', 'upper', 'pressure', 'thickness', 'turbulence', 'icing', 'haze', 'air', 'monitors'],
      }),
      forecast('pressure', 'Pressure', 'At sea level, a line every 4 mb', { not: ['upper'] }),
      forecast('thickness', 'Thickness', '1000 to 500 mb, in dam. Blue up to 540, red above', { not: ['upper'], with: ['pressure'] }),
      { id: 'metar', name: 'Forecast METAR', note: () => expected.note, hidden: () => expected.hidden, key: FORECAST_KEY, on: false, set: on => { weather.set('metar', on); stations.lend(on); arrange(); timebar.refresh(); card.refresh(); } },
    ] },
    { name: 'Live', layers: [
      { id: 'radar', name: 'Radar', note: () => radar.note, hidden: () => radar.hidden, on: true, set: on => { radar.on = on; card.refresh(); }, not: ['temperature', 'precipitation', 'wind', 'upper'] },
      { id: 'radarfilm', of: 'radar', name: 'Radar loop', note: () => radar.filmNote, on: true, set: on => { radar.moving = on; } },
      { id: 'clouds', name: 'Clouds', note: () => clouds.note, hidden: () => clouds.hidden, on: true, set: on => { clouds.on = on; } },
      { id: 'cloudfilm', of: 'clouds', name: 'Moving clouds', note: () => clouds.filmNote, on: !matchMedia('(prefers-reduced-motion: reduce)').matches, set: on => { clouds.moving = on; } },
      { id: 'stations', name: 'Weather stations', note: () => stations.note, hidden: () => stations.hidden, key: STATION_KEY, on: false, set: on => { stations.on = on; arrange(); card.refresh(); } },
    ] },
    { name: 'Aviation', note: () => 'Not for planning a flight', layers: [
      forecast('turbulence', 'Turbulence', () => `${weather.where('turbulence')}. That in thunderstorms is not included. ${weather.forecast.note(`turbulence${weather.layers.turbulence.level}`)}`, { not: ['radar', 'temperature', 'precipitation', 'wind', 'upper', 'haze', 'air', 'monitors'], with: ['reports'] }),
      forecast('icing', 'Icing', () => `How likely ice is to form on aircraft. ${weather.where('icing')}. ${weather.forecast.note(`icing${weather.layers.icing.level}`)}`, { not: ['radar', 'temperature', 'precipitation', 'wind', 'upper', 'haze', 'air', 'monitors', 'turbulence'] }),
      { id: 'reports', name: 'Reported turbulence', note: () => reports.note, hidden: () => reports.hidden, key: REPORT_KEY, on: false, set: on => { reports.on = on; card.refresh(); } },
      { id: 'sigmets', name: 'Warnings for aircraft', note: () => sigmets.note, on: false, set: on => { sigmets.on = on; card.refresh(); } },
    ] },
    { name: 'Fires and air', layers: [
      { id: 'fires', name: 'Fires', note: () => `Heat seen by satellites in 24 hours. ${fires.feed.note}`, on: false, set: on => { fires.on = on; card.refresh(); } },
      forecast('haze', 'Dust and smoke', () => `From the ground up to space. ${weather.forecast.note('haze')}`, { not: ['radar', 'temperature', 'precipitation', 'wind', 'upper'] }),
      forecast('air', 'Air quality', () => `${weather.air}, near the ground. ${weather.forecast.note(weather.layers.air.level)}`, { not: ['radar', 'temperature', 'precipitation', 'wind', 'upper', 'haze'] }),
      {
        id: 'monitors', name: 'Measured air quality', note: () => monitors.note, hidden: () => monitors.hidden, key: MONITOR_KEY, on: false, set: on => { monitors.on = weather.measured = on; timebar.refresh(); card.refresh(); },
        not: ['radar', 'temperature', 'precipitation', 'wind', 'upper', 'haze'], with: ['air'],
      },
    ] },
    { name: 'Map', layers: [
      { id: 'borders', name: 'Country borders', short: 'borders', note: 'Dashed where they are disputed', on: true, set: show(['border', 'disputed']) },
      { id: 'states', name: 'US states', short: 'states', on: true, set: on => { show(['state'])(on); names.states = on; } },
      { id: 'counties', name: 'US counties', short: 'counties', note: 'Appear when you zoom in on a state', on: true, set: on => { show(['county'])(on); names.counties = on; } },
      { id: 'cities', name: 'Cities', note: 'The largest first, and more as you zoom in', on: true, set: on => { names.cities = on; } },
      { id: 'names', name: 'Names', note: 'Of countries, states and counties, as you zoom in', on: true, set: on => { names.on = on; } },
      { id: 'grid', name: 'Latitude and longitude', on: false, set: on => { grid.on = on; } },
      { id: 'lights', name: 'Night lights', note: () => lights.note, hidden: () => lights.hidden, on: true, set: on => { lights.on = on; } },
      { id: 'daylight', name: 'Day and night', note: 'Sunlight and twilight right now', on: false, set: on => { daylight.on = on; } },
      { id: 'spin', name: 'Slow spin', on: false, set: on => { if (on) controls.take(); controls.spinning = on; } },
    ] },
  ], () => { forget(); changed(); });

  canvas.addEventListener('pointerdown', () => menu.show(false));
  $('zoom-in').addEventListener('click', () => controls.zoomBy(1.9));
  $('zoom-out').addEventListener('click', () => controls.zoomBy(1 / 1.9));
  $('zoom-home').addEventListener('click', () => controls.home());
  $('film').addEventListener('click', () => (used = clouds).play(!clouds.running));
  for (const type of ['click', 'input']) {
    $('time').addEventListener(type, () => { used = weather.forecast; });
    $('past').addEventListener(type, () => { used = radar; });
  }

  // The keys for what can play. One line of time runs from the radar or the clouds of the past hours to the end of the forecast.

  let used = weather.forecast; // or a film: what was last played, paused or stepped through
  const film = () => radar.ready ? radar : clouds; // the clouds follow the radar
  const ahead = () => weather.on && weather.forecast.usable;

  /** Go to an hour of the forecast, with the past hours at rest, so that nothing moves on by itself. */
  function visit(i) {
    film().rest();
    (used = weather.forecast).go(i);
  }

  /** One picture on, or with -1 back. Returns whether there was anything to step through. */
  function step(by) {
    const { forecast } = weather, past = film();
    if (past.ready && (!ahead() || forecast.wanted === forecast.first && (by < 0 || past.behind))) {
      if (forecast.playing) forecast.play(false);
      if (by < 0) forecast.asked = null; // back from now, and no longer at a time picked before
      (used = past).step(by);
    } else if (ahead()) visit(forecast.wanted + by);
    else return false;
    return true;
  }

  /** To the beginning of the forecast, or to its end. Without a forecast, or own: from the player of the radar, to that of the past hours. */
  function leap(end, own) {
    const { forecast } = weather, past = film();
    if (ahead() && !own) visit(end ? forecast.last : forecast.first);
    else if (past.ready) (used = past).go(past.times.at(end ? -1 : 0));
  }

  const player = new Player(radar);

  /** What Space acts on: all that is running, or else the last one used. */
  function spaced() {
    const { forecast } = weather, past = film(), running = [forecast.playing && forecast, past.running && past].filter(Boolean);
    if (running.length) return { on: false, what: running };
    return { on: true, what: past.ready && (!ahead() || used !== forecast) ? [past] : ahead() ? [forecast] : [] };
  }
  addEventListener('keydown', e => {
    const letter = letterOf(e);
    if (e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || e.target.type === 'radio' && !/^[mbec]$/.test(letter)) return; // the arrows pick a level or a model there
    const own = radar.ready && $('past').contains(e.target); // the player's keys are for the radar alone
    if (letter === 'm' && !e.repeat && ahead() && weather.forecast.choices) weather.forecast.pick();
    if ((letter === 'b' || letter === 'e') && !e.repeat) leap(letter === 'e', own);
    const next = letter === 'c' && !e.repeat && unusual.next;
    if (next) travel(next, unusual.describer(next, reveal));
    const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (way && own) (used = radar).step(way);
    else if (way ? !step(way) : e.key !== ' ' || e.target.matches('button, summary, input:not([type=range]), a')) return; // Space presses those
    if (!way && !e.repeat) {
      const { on, what } = spaced();
      for (const one of what) one.play(on);
      used = what[0] ?? used;
    }
    e.preventDefault();
    e.stopPropagation(); // the slider of the radar listens too
  }, true);

  // Drawing

  const coordinate = (value, plus, minus, digits) => `${Math.abs(value / RAD).toFixed(digits)}° ${value >= 0 ? plus : minus}`;
  function where({ lon, lat }) {
    const digits = view.scale > 6000 ? 2 : 1;
    return `${coordinate(lat, 'N', 'S', digits)}, ${coordinate(lon, 'E', 'W', digits)}`;
  }
  function read() {
    const event = pointer && unusual.at(pointer, view, 6);
    canvas.classList.toggle('over', !!event);
    if (event) return unusual.title(event.item);
    const monitor = pointer && monitors.at(pointer, view, 0);
    if (monitor) return monitors.read(monitor.item);
    const place = pointer && view.unproject(...pointer);
    const cell = pointer && storms.at(pointer, view, 6);
    return place ? [where(place), cell && storms.read(cell.item), outlook.read(place), radar.read(place), weather.read(place)].filter(Boolean).join(' · ') : hint;
  }

  /** Whether weather of another time is on the globe, and not only switched on: it may not have arrived. */
  const elsewhen = time => (expected.ready || weather.group.children.some(mesh => mesh.visible)) && Math.abs(weather.forecast.shown.time - time) > 2 * HOUR;
  /** Whether that is over what the Earth looks like at some time, or weather colours are, which have drawing order 2. */
  const covered = time => weather.group.children.some(mesh => mesh.visible && mesh.renderOrder === 2) || elsewhen(time);

  /**
   * What stations, monitors and pilots report is over the colours of the weather now, to compare, and hidden with those of another time. With the forecast for the stations on
   * too, the reports are for now, which is what the time bar calls so, and the forecast is for all other hours. Returns whether anything has changed.
   */
  function arrange() {
    if (!menu) return false;
    const away = elsewhen(Date.now()), late = (Date.now() - (weather.forecast.shown?.time ?? 0)) / HOUR, now = late >= -.5 && late <= .6; // the weather of the next hour takes a moment to arrive
    const reporting = [stations, reports, monitors, storms, expected], hidden = [expected.ready ? !now : away, away, away, away, expected.ready && now && stations.shown && stations.list.length > 0];
    if (reporting.every((layer, i) => layer.hidden === hidden[i])) return false;
    reporting.forEach((layer, i) => { layer.hidden = hidden[i]; });
    return true;
  }

  let ratio = 1, controlBoxes = [];
  /** Where the controls are, so that names keep clear of them. */
  function measure() {
    controlBoxes = ['menu-button', 'readout', 'film', 'zoom', 'card', 'outlook', 'levels', 'key', 'past', 'time'].map(id => $(id).getBoundingClientRect())
      .map(b => [b.left, b.top, b.right, b.bottom]);
    controlBoxes[1][2] = controlBoxes[1][0] + 370; // the readout's words, not its whole row
  }

  function draw(now) {
    frame = 0;
    if (!stale && now - drawn < 30) { again(); return; }
    if (ratio !== Math.min(devicePixelRatio || 1, 2)) { resize(); return; } // moved to another screen
    const dt = Math.min(.05, last ? (now - last) / 1000 : .016);
    let moving = controls.step(dt);
    camera.position.set(0, 0, 0);
    camera.rotation.set(-view.lat, view.lon, 0);
    camera.translateZ(view.dist);
    camera.updateMatrixWorld();
    shared.scale.value = view.scale;
    moving = outlines.update(view, camera, dt, clouds.mesh.visible || radar.visible || weather.group.children.some(mesh => mesh.visible && mesh.renderOrder === 2)) || moving;
    moving = daylight.update(dt) || moving;
    grid.update(view);
    fires.update(view);
    unusual.update(view, now);
    moving = weather.update(view, dt, now, moving) || moving;
    radar.look(view);
    for (const [layer, time] of [[radar, radar.time], [clouds, clouds.time], [lights, Date.now()]]) { // after the weather, which decides
      const before = layer.hidden;
      moving = layer.update(dt, covered(time) || layer === lights && radar.visible, weather.coming) || moving;
      clouds.led = radar.visible ? radar.moment : null;
      clouds.paused = radar.visible && !radar.filming;
      if (layer.hidden !== before) { menu.refresh(); card.refresh(); }
    }
    if (arrange()) {
      stale = true;
      menu.refresh();
      card.refresh();
    }
    if (!weather.on) outlook.led = null;
    else if (weather.forecast.usable && weather.forecast.shown) outlook.follow(weather.forecast.wanted === weather.forecast.first ? Date.now() : weather.forecast.shown.time); // the map of now is that of the closest hour, which may be in the next day already
    if (stale) {
      timebar.refresh();
      outlook.refresh();
      overlay.draw(view, ratio, controlBoxes, [spot, cyclones, storms, warnings, storms.numbers, weather, sigmets, stations, expected, weather.figures, reports, monitors, outlook, names, monitors.numbers]);
    }
    renderer.render(scene, camera);
    if (outlines.ready) $('message').textContent = '';
    const words = read();
    if ($('readout').textContent !== words) $('readout').textContent = words;
    const age = clouds.words, line = $('film'), shifted = [player.refresh(), line.hidden !== !age].includes(true);
    if ($('film-age').textContent !== age) $('film-age').textContent = age;
    line.hidden = !age;
    line.classList.toggle('playing', clouds.held === null);
    const { what } = spaced();
    for (const [button, one, plays] of [[line, clouds, clouds.held === null], [$('past-play'), radar, radar.running], [$('time-play'), weather.forecast, weather.forecast.playing]]) {
      const does = `${plays ? 'Pause' : 'Play'}${what.includes(one) ? ' (Space)' : ''}. The arrow keys go one step back or on${one === weather.forecast || !ahead() ? ', B to the beginning and E to the end' : ''}`;
      if (button.title !== does) button.title = does;
    }
    if (shifted) measure();
    drawn = now;
    const alive = weather.blowing || film().playing || unusual.alive;
    last = moving || alive ? now : 0;
    stale = false;
    if (moving || shifted) changed(); // the names keep clear of a line that came or went
    else if (alive) again();
  }

  function resize() {
    if (!canvas.clientWidth) return; // hidden, as in a closed panel
    ratio = Math.min(devicePixelRatio || 1, 2);
    view.resize(canvas.clientWidth, canvas.clientHeight);
    renderer.setPixelRatio(ratio);
    renderer.setSize(view.width, view.height, false);
    renderer.getDrawingBufferSize(shared.screen.value);
    shared.ratio.value = ratio;
    camera.aspect = view.width / view.height;
    camera.updateProjectionMatrix();
    card.refresh(); // a skew-T is as large as there is room
    measure();
    if (frame) cancelAnimationFrame(frame);
    stale = true;
    draw(performance.now()); // at once, so resizing does not flicker
  }

  // Open on the reader's own part of the world, going by their clock, and turning. A refresh starts over.

  view.resize(canvas.clientWidth, canvas.clientHeight);
  view.set(-new Date().getTimezoneOffset() / 4 * RAD, 20 * RAD, view.fitDist);
  controls.spinning = $('layer-spin').checked = !controls.still.matches;

  new ResizeObserver(resize).observe(canvas);
  canvas.addEventListener('webglcontextrestored', () => { clouds.again(); changed(); });
  setInterval(() => { // the sun moves, warnings run out, and storms end
    const over = [warnings, watches, storms, outlook, sigmets, cyclones, unusual, stations, reports, monitors].map(layer => layer.expire()).includes(true);
    if (over || daylight.on || lights.on || clouds.wanted || radar.wanted) changed();
    lights.check();
    clouds.check();
    radar.work();
    weather.forecast.clock();
    menu.refresh();
    card.refresh();
    forget();
  }, 30000);

  $('year').textContent = new Date().getUTCFullYear(); // of the newest satellite pictures, for their credit

  outlines.load(outlines.levels[0]).catch(error => {
    console.warn(error);
    $('message').textContent = 'The outlines did not load. Reload the page to try again.';
  });
}

start();
