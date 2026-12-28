// How a weather station is drawn, as on the maps of weather services: a circle that is filled as
// far as clouds cover the sky, a staff that points to where the wind comes from, with a long feather
// for every 10 knots, a short one for 5 and a pennant for 50, and a sign for rain, snow, fog and so on.

const EDGE = 3.4; // of black around everything, so that it stands out from lines and colours beneath
const RADIUS = 4.5, STAFF = 32;
export const INK = '#dfe5ea';
const COLORS = { rain: '#92cc68', snow: '#b2dafa', ice: '#f66896', pellets: '#ba9cf8', thunder: '#ffd14d', tornado: '#ff5257', dim: '#b3ab97' };

/** Draw twice: a black edge first, and then the lines themselves. */
export function twice(pen, color, width, draw) {
  for (const [ink, wide] of [['#000', width + EDGE], [color, width]]) {
    pen.strokeStyle = pen.fillStyle = ink;
    pen.lineWidth = wide;
    draw(ink === color);
  }
}

/** cover: as in tools/update_stations.py, or null when the station does not say. calm: whether there is no wind. */
export function sky(pen, x, y, cover, calm, ink) {
  twice(pen, ink, 1.3, top => {
    pen.beginPath();
    pen.arc(x, y, cover === null ? 1.5 : RADIUS, 0, 7);
    if (calm) { pen.moveTo(x + RADIUS + 3, y); pen.arc(x, y, RADIUS + 3, 0, 7); }
    pen.stroke();
    if (!top) { pen.fill(); return; }
    pen.beginPath();
    if (cover === 1) { pen.moveTo(x, y - RADIUS); pen.lineTo(x, y + RADIUS); }
    if (cover > 1 && cover < 5) { pen.moveTo(x, y); pen.arc(x, y, RADIUS, -Math.PI / 2, [, , .5, 1, 1.5][cover] * Math.PI); pen.fill(); }
    if (cover === 5) for (const way of [-1, 1]) { pen.moveTo(x - 3, y - 3 * way); pen.lineTo(x + 3, y + 3 * way); }
    pen.stroke();
  });
}

/** The staff and its feathers. angle: on the screen, clockwise from up. They are on the other side in the south. */
export function barb(pen, x, y, knots, angle, south, ink) {
  pen.save();
  pen.translate(x, y);
  pen.rotate(angle);
  if (south) pen.scale(-1, 1);
  twice(pen, ink, 1.3, () => {
    let left = Math.round(knots / 5) * 5, at = -STAFF;
    const high = left >= 50;
    pen.beginPath();
    pen.moveTo(0, -RADIUS);
    pen.lineTo(0, at);
    for (; left >= 50; left -= 50, at += 5.5) { pen.moveTo(0, at); pen.lineTo(9, at + 1); pen.lineTo(0, at + 4.5); pen.fill(); }
    if (high) at += 2.5;
    else if (left === 5) at += 4; // a single short one is not at the end, or it could be a long one
    for (; left >= 10; left -= 10, at += 4) { pen.moveTo(0, at); pen.lineTo(9, at - 3); }
    if (left) { pen.moveTo(0, at); pen.lineTo(4.5, at - 1.5); }
    pen.stroke();
  });
  pen.restore();
}

const NAMES = {
  DZ: 'drizzle', RA: 'rain', SN: 'snow', SG: 'snow grains', IC: 'ice crystals', PL: 'ice pellets', GR: 'hail', GS: 'small hail', UP: 'rain or snow',
  BR: 'mist', FG: 'fog', FU: 'smoke', VA: 'volcanic ash', DU: 'dust', SA: 'sand', HZ: 'haze', PY: 'spray', PO: 'dust whirls', SQ: 'squalls', FC: 'funnel cloud', SS: 'sandstorm', DS: 'dust storm',
};
const HOW = { MI: 'shallow ', PR: 'partial ', BC: 'patches of ', DR: 'low drifting ', BL: 'blowing ', FZ: 'freezing ' };
const FALLING = /DZ|RA|SN|SG|IC|PL|GR|GS|UP/;

const GROUP = new RegExp(`^(\\+|-|VC)?(MI|PR|BC|DR|BL|SH|TS|FZ)?((?:${Object.keys(NAMES).join('|')})*)$`);

/** Take the letters of METAR apart: -SHRA is { strong: '-', how: 'SH', what: ['RA'] }. A group with other letters is left out, such as RERA, rain that has stopped. */
const parse = weather => (weather ?? '').split(' ').map(word => GROUP.exec(word)).filter(Boolean)
  .map(([, strong = '', how = '', what]) => ({ strong, how, what: what.match(/../g) ?? [] })).filter(({ how, what }) => what.length || how === 'TS' || how === 'SH');

/** The same in words: Light rain showers, mist. */
export function words(weather) {
  const all = parse(weather).map(({ strong, how, what }) => {
    if (what[0] === 'FC' && strong === '+') return 'tornado or waterspout';
    const names = what.map(code => NAMES[code]).join(' and '), force = FALLING.test(what) || /DS|SS/.test(what) ? { '-': 'light ', '+': 'heavy ' }[strong] ?? '' : '';
    const said = how === 'TS' ? `thunderstorm${names && ` with ${force}${names}`}` : how === 'SH' ? `${force}${names ? `${names} ` : ''}showers` : `${force}${HOW[how] ?? ''}${names}`;
    return strong === 'VC' ? `${said} nearby` : said;
  });
  const said = all.join(', ');
  return said && said[0].toUpperCase() + said.slice(1);
}

const MARKS = {
  dot(pen, x, y) { for (const r of [.5, 1.5]) { pen.moveTo(x + r, y); pen.arc(x, y, r, 0, 7); } }, // two rings, which lines as wide as here fill
  comma(pen, x, y) { pen.moveTo(x + .8, y - 1); pen.arc(x, y - 1, .8, 0, 7); pen.moveTo(x + .8, y - 1); pen.quadraticCurveTo(x + 1.2, y + 1.6, x - 1, y + 2.6); },
  star(pen, x, y) { for (const turn of [0, 1, 2]) { const a = turn * Math.PI / 3, dx = 3 * Math.cos(a), dy = 3 * Math.sin(a); pen.moveTo(x - dx, y - dy); pen.lineTo(x + dx, y + dy); } },
  pellet(pen, x, y) { pen.moveTo(x, y - 3); pen.lineTo(x + 3.2, y + 2.6); pen.lineTo(x - 3.2, y + 2.6); pen.closePath(); },
};
const PLACES = { '-': [[-3.8, 0], [3.8, 0]], '': [[-3.8, 2.8], [3.8, 2.8], [0, -3.6]], '+': [[-4, 0], [4, 0], [0, -5.6], [0, 5.6]] }; // two for light, three, and four for heavy

/** What to draw for the weather, or null: the kind that matters most, as { draw(pen), color }, around 0, 0 and up to 8 pixels from there. */
export function sign(weather) {
  const all = parse(weather).filter(({ strong, how }) => strong !== 'VC' || how === 'TS'), has = codes => all.find(({ what }) => what.some(code => codes.includes(code)));
  const storm = all.find(({ how }) => how === 'TS'), falls = has(['GR', 'GS', 'PL', 'SN', 'SG', 'IC', 'RA', 'DZ', 'UP']), { strong, how, what = [] } = falls ?? {};
  const marks = what.flatMap(code => code === 'UP' ? ['RA', 'SN'] : code).map(code => MARKS[{ DZ: 'comma', SN: 'star', SG: 'star', IC: 'star', PL: 'pellet', GR: 'pellet', GS: 'pellet' }[code] ?? 'dot']), mark = marks[0];
  const color = how === 'FZ' ? COLORS.ice : marks.includes(MARKS.pellet) ? COLORS.pellets : marks.includes(MARKS.star) ? COLORS.snow : COLORS.rain;
  if (has(['FC'])) return { color: COLORS.tornado, draw(pen) { for (const way of [-1, 1]) { pen.moveTo(6 * way, -7); pen.quadraticCurveTo(way, 0, 4 * way, 7); } } };
  if (storm) return { color: COLORS.thunder, draw(pen) {
    pen.moveTo(2.6, -7); pen.lineTo(-2.2, .4); pen.lineTo(2.4, .4); pen.lineTo(-1.6, 7); pen.moveTo(-2, 3.4); pen.lineTo(-1.6, 7); pen.lineTo(1.6, 5.4);
  } };
  if (falls && how === 'SH') return { color, draw(pen) {
    mark(pen, 0, -5);
    pen.moveTo(-4.4, 0); pen.lineTo(4.4, 0); pen.lineTo(0, 7); pen.closePath();
    if (strong !== '-') { pen.moveTo(-2.6, 2.8); pen.lineTo(2.6, 2.8); }
  } };
  if (falls && how === 'FZ') return { color, draw(pen) {
    pen.moveTo(-7.4, 2); pen.bezierCurveTo(-7.4, -6, 0, -6, 0, 0); pen.bezierCurveTo(0, 6, 7.4, 6, 7.4, -2);
    mark(pen, -3.6, 0);
    if (strong !== '-') mark(pen, 3.6, 0);
  } };
  if (how === 'BL' || how === 'DR') return { color, draw(pen) { mark(pen, 0, -3.4); pen.moveTo(-6, 4); pen.lineTo(6, 4); pen.moveTo(3.4, 1.6); pen.lineTo(6, 4); pen.lineTo(3.4, 6.4); } };
  if (falls) return { color, draw(pen) { for (const [i, [x, y]] of (PLACES[strong] ?? PLACES['']).entries()) marks[i % marks.length](pen, x, y); } };
  const fog = has(['FG']), mist = has(['BR']);
  if (fog || mist) return { color: fog?.how === 'FZ' ? COLORS.ice : COLORS.dim, draw(pen) { for (const y of fog ? [-4, 0, 4] : [-2, 2]) { pen.moveTo(-6, y); pen.lineTo(6, y); } } };
  if (has(['HZ', 'FU', 'VA', 'DU', 'SA', 'SS', 'DS', 'PO'])) return { color: COLORS.dim, draw(pen) { for (const x of [-3, 3]) { pen.moveTo(x + 3, 0); pen.arc(x, 0, 3, 0, 7); } } };
  return null;
}

/** Draw a sign at a place. */
export function mark(pen, x, y, { color, draw }) {
  pen.save();
  pen.translate(x, y);
  twice(pen, color, 1.3, () => { pen.beginPath(); draw(pen); pen.stroke(); });
  pen.restore();
}
