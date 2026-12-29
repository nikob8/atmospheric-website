"""What falls, rain, snow, freezing rain or ice pellets, worked out from temperature and humidity at a few levels, for
a model that does not say so itself. update_aigfs.py uses it, and update_geos.py for what GEOS-FP does not tell apart.

Snow that falls through a layer of air above freezing melts there, and freezes again in a cold layer under that. How
far each goes depends on how deep and how warm or cold the layer is: its energy, in J/kg. This is the method of
Bourgouin (2000), "A Method to Determine Precipitation Types", with the wet-bulb temperature, which is that of a melting
flake, in place of the temperature, as Birk et al. (2021) do, https://doi.org/10.1175/WAF-D-20-0118.1.

A model with few levels misses thin layers between them. GFS has more levels, so what it has in between is added in part:
see hidden(). The limits below were chosen with what airports reported in 20 cases of ice in the winters of 2024-25 and
2025-26, against forecasts by the forerunner of AIGFS for those days.
"""
import numpy as np

DRY_AIR = 287.05  # the gas constant, in J/kg/K
MELTS = 2.5       # J/kg of warm air down to the ground above which snow arrives as rain
WETS = 10         # J/kg in a warm layer above cold air, under which snow stays snow
FREEZES = 90, .66  # J/kg of cold air that turn a drop back into ice: this much, and this part of what the warm layer had

REACH = 250   # km around a place where GFS may have a layer that belongs there
ALIKE = 3     # K of difference between the models at the levels around, from which on nothing is taken from GFS
MILD, COLD = 12, -8  # °C near the ground from which on it is rain, and nowhere above which it is snow, whatever GFS has
SHARE = .5    # the most of a layer in GFS that is added. The rest of the weight stays with the model itself
STEP = 2      # look at every second point of GFS around
KM = 27.8     # from one point to the next, north to south


def saturated(celsius, pressure):
    """Specific humidity over water at saturation, and how fast it grows with temperature."""
    vapour = 6.112 * np.exp(17.67 * celsius / (celsius + 243.5))
    humidity = .622 * vapour / (pressure - .378 * vapour)
    return humidity, humidity * 17.67 * 243.5 / (celsius + 243.5) ** 2 * pressure / (pressure - .378 * vapour)


def wet_bulb(celsius, humidity, pressure):
    """The temperature of air after water has evaporated into it until it is saturated."""
    heat = 2.501e6 / 1005
    wet, humidity = np.array(celsius, float), np.clip(humidity, 0, saturated(celsius, pressure)[0])
    for _ in range(6):  # Newton's method
        most, slope = saturated(wet, pressure)
        wet -= (wet - celsius + heat * (most - humidity)) / (1 + heat * slope)
    return wet


def between(low, high, pressure):
    """How far a pressure is on the way from one level to a higher one."""
    return np.log(low / pressure) / np.log(low / high)


def at_ground(levels, heights, humidity, ground):
    """The pressure at the ground, and the humidity there. levels, from the lowest up, are in hPa, and heights and
    humidity have a row for each."""
    pressure, damp = np.full(ground.shape, float(levels[-1])), humidity[-1].copy()
    for i in reversed(range(len(levels) - 1)):
        part = (ground - heights[i]) / (heights[i + 1] - heights[i])
        here = part < 1  # and for the lowest two, also under the first
        pressure = np.where(here, levels[i] * (levels[i + 1] / levels[i]) ** part, pressure)
        damp = np.where(here, humidity[i] + np.clip(part, 0, 1) * (humidity[i + 1] - humidity[i]), damp)
    return pressure, damp


def energies(levels, wet, pressure, wet_ground):
    """Goes up from the ground, and returns the energy of a warm layer that lies on it, that of all the
    cold air between that or the ground and the highest warm layer above, and that of all warm layers above."""
    zero = np.zeros(pressure.shape)
    ground, cold, aloft, waiting = zero, zero, zero, zero
    lifted = wet_ground <= 0  # whether the warm layer on the ground, if there is one, is behind us
    log, last = np.log(pressure), wet_ground
    for level, values in zip(levels, wet):
        above = np.log(level) < log - 1e-6
        now, next = np.where(above, np.log(level), log), np.where(above, values, last)
        turn = np.where((last > 0) != (next > 0), np.abs(last) / np.maximum(np.abs(last) + np.abs(next), 1e-9), 1)
        crossed = turn < 1
        depth = DRY_AIR * (log - now) / 2
        for energy in (depth * np.where(crossed, last * turn, last + next), depth * np.where(crossed, next * (1 - turn), 0)):
            ground = ground + np.where(~lifted & (energy > 0), energy, 0)
            lifted = lifted | (energy < 0)
            waiting = waiting + np.where(lifted & (energy < 0), -energy, 0)
            warm = lifted & (energy > 0)
            cold, waiting = np.where(warm, cold + waiting, cold), np.where(warm, 0, waiting)
            aloft = aloft + np.where(warm, energy, 0)
        log, last = now, next
    return ground, cold, aloft


def judge(ground, cold, aloft, kinds):
    """What falls, from those energies."""
    frozen = np.where(cold > FREEZES[0] + FREEZES[1] * aloft, kinds['CICEP'], kinds['CFRZR'])
    lifted = np.where(aloft < WETS, kinds['CSNOW'], frozen)
    return np.where(ground > 0, np.where(ground + aloft > MELTS, kinds['CRAIN'], kinds['CSNOW']), lifted)


def falls(levels, celsius, humidity, pressure, near_ground, damp, kinds):
    """What falls at some places, from the temperature in °C and the humidity at some levels, from the lowest up, and the pressure, temperature and
    humidity at the ground. Between the levels it goes by straight lines."""
    return judge(*energies(levels, [wet_bulb(*air, level) for *air, level in zip(celsius, humidity, levels)], pressure, wet_bulb(near_ground, damp, pressure)), kinds)


def hidden(celsius, other, rows, columns, low, high, middles):
    """How much warmer it is at some pressures between two levels than halfway along a straight line. celsius has the
    temperature of the model by level, at the places in those rows and columns, and other that of GFS by level, on its
    whole grid. This is what GFS has there within REACH: the closer a place, and the more alike the two models are at
    the two levels, the more it counts. Where GFS is nowhere like the model, it is nothing."""
    size, width = other[low].shape
    stretch = 1 / np.maximum(.2, np.sin(np.pi * rows / (size - 1)))  # columns are closer together away from the equator
    near = lambda x: np.clip((1 - x * x) / (1 + x * x), 0, None)  # the weights of Cressman (1959)
    total, best, sums = np.zeros(rows.shape), np.zeros(rows.shape), {level: np.zeros(rows.shape) for level in middles}
    most = int(REACH / KM / STEP) * STEP
    for down in range(-most, most + 1, STEP):
        for right in range(-most, most + 1, STEP):
            weight = near(np.hypot(down, right) * KM / REACH)
            if not weight:
                continue
            at = np.clip(rows + down, 0, size - 1), (columns + np.rint(right * stretch).astype(int)) % width
            bottom, top = other[low][at], other[high][at]
            alike = near(np.hypot(bottom - celsius[low], top - celsius[high]) / np.sqrt(2) / ALIKE)
            total, best = total + weight * alike, np.maximum(best, alike)
            for level in middles:
                part = between(low, high, level)
                sums[level] += weight * alike * (other[level][at] - bottom * (1 - part) - top * part)
    return {level: SHARE * best * sums[level] / np.maximum(total, 1e-9) for level in middles}


def column(model, other, rows, columns, ground):
    """The levels of one moment, with those of GFS in between: temperature and humidity by level, and the pressure,
    temperature and humidity at the ground."""
    levels = sorted(model['celsius'], reverse=True)
    pick = lambda fields: {level: fields[level][rows, columns].astype(float) for level in levels}
    celsius, humidity, heights = pick(model['celsius']), pick(model['humidity']), pick(model['heights'])
    pressure, damp = at_ground(levels, np.stack([heights[level] for level in levels]), np.stack([humidity[level] for level in levels]), ground[rows, columns])
    near_ground = model['near_ground'][rows, columns].astype(float)
    open = (near_ground < MILD) & (np.max([near_ground, *celsius.values()], 0) > COLD)  # elsewhere no layer changes what falls
    for low, high in zip(levels, levels[1:]):
        middles = [level for level in other if high < level < low]
        if not middles or high not in other:
            continue
        here = {level: values[open] for level, values in celsius.items()}
        for level, found in hidden(here, other, rows[open], columns[open], low, high, middles).items():
            more = np.zeros(len(rows))
            more[open] = found
            part = between(low, high, level)
            line = lambda fields: fields[low] * (1 - part) + fields[high] * part
            celsius[level], humidity[level] = line(celsius) + more, line(humidity)
    return celsius, humidity, pressure, near_ground, damp


def kind(times, moments, ground, wet, kinds):
    """What falls during some hours at each point of the grid where wet says that something does: a number from kinds, and
    0 elsewhere. times has a (model, GFS) for each of two or more times, evenly apart. model has 'celsius', 'humidity'
    and 'heights' by level in hPa, and 'near_ground', the temperature 2 m above it, in °C. GFS has temperatures by
    level, also at levels in between. ground is its height in metres. It is what falls at most of the moments, which are
    counted in steps from the first time: 1.5 is halfway from the second to the third."""
    rows, columns = np.nonzero(wet)
    times = [column(*time, rows, columns, ground) for time in times]
    levels = sorted(times[0][0], reverse=True)
    votes = np.zeros((max(kinds.values()) + 1, len(rows)))
    for moment in moments:
        i = min(int(moment), len(times) - 2)
        part, before, after = moment - i, times[i], times[i + 1]
        mix = lambda i, level=None: (before[i] if level is None else before[i][level]) * (1 - part) + (after[i] if level is None else after[i][level]) * part
        found = falls(levels, [mix(0, level) for level in levels], [mix(1, level) for level in levels], mix(2), mix(3), mix(4), kinds)
        votes[found, np.arange(len(rows))] += 1
    votes += np.arange(len(votes))[:, None] / 100  # of as many, the more dangerous one, which comes later
    field = np.zeros(wet.shape, int)
    field[rows, columns] = votes.argmax(0)
    return field
