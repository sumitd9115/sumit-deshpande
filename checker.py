#!/usr/bin/env python3
"""Quality checker for a weather-station data pack.

Usage:  python checker.py <pack_folder>      (writes flags.csv into the current folder)

No station ids or dates are written into the rules. All thresholds are in LIMITS.
The maintenance log is deliberately not read: every flag rests on the measurements.
"""
import functools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

LIMITS = {
    "clock_offset_s": 120,        # logger vs GPS time difference that counts as wrong
    "position_km": 1.0,           # listed vs GPS position
    "elevation_m": 100,           # listed vs GPS altitude
    "spike_c": 15.0,              # jump away from the 1 h running median
    "flat_samples": 18,           # 3 h of identical temperature or pressure
    "rh_fault": 102.0,            # an episode must exceed this to count as a fault
    "rh_edge": 99.5,              # the episode extends while humidity stays above this
    "dry_neighbour_mm": 10.0,     # rain at neighbours while a gauge reads nothing
    "burst_mm": 5.0,              # 10-minute rain that neighbours do not see
    "pressure_jump_hpa": 3.0,     # sudden, persistent step against neighbours
    "wind_ratio": 0.5,            # level change: below this, or above its inverse
    "sun_bias_c": 1.2,            # rise in sunny-time temperature against neighbours
    "front_c_per_h": 7.0,         # sharp real-looking temperature change
    "heavy_rain_mm": 1.0,         # heavy interval worth confirming
    "min_days": 5,                # days needed on each side of a level change
}
STEP = pd.Timedelta("10min")
COLUMNS = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]


class Flags(list):
    def add(self, station, channel, start, end, issue, action, note):
        fmt = lambda t: pd.Timestamp(t).strftime("%Y-%m-%d %H:%M")
        self.append(dict(zip(COLUMNS, [station, channel, fmt(start), fmt(end), issue, action, note])))


def runs(mask, max_gap=STEP):
    """(start, end) of each stretch of True values, bridging gaps up to max_gap."""
    times = mask.index[mask.to_numpy(dtype=bool)]
    if len(times) == 0:
        return []
    breaks = np.flatnonzero(np.diff(times.values) > np.timedelta64(max_gap)) + 1
    return [(g[0], g[-1]) for g in np.split(times, breaks)]


# ---------------------------------------------------------------- reading

def find_root(folder):
    hits = sorted(Path(folder).rglob("stations.csv"))
    if not hits:
        sys.exit(f"No stations.csv found under {folder}")
    return hits[0].parent


def nmea_degrees(value, hemisphere):
    value = float(value)
    whole = int(value // 100)
    result = whole + (value - 100 * whole) / 60
    return -result if hemisphere in "SW" else result


def read_gps(path):
    """Valid fixes only: checksum must match and the receiver must report a fix."""
    times, positions = [], []
    if not path.exists():
        return pd.DataFrame(columns=["log", "gps"]), pd.DataFrame(columns=["lat", "lon", "alt"])
    for line in path.read_text(errors="replace").splitlines():
        try:
            stamp, sentence = line.strip().split(",", 1)
            body, checksum = sentence.lstrip("$").split("*")
            if functools.reduce(lambda a, c: a ^ ord(c), body, 0) != int(checksum, 16):
                continue
            p = body.split(",")
            if p[0].endswith("RMC") and p[2] == "A":
                gps = pd.to_datetime(p[9] + p[1][:6], format="%d%m%y%H%M%S")
                times.append((pd.Timestamp(stamp), gps))
                positions.append((nmea_degrees(p[3], p[4]), nmea_degrees(p[5], p[6]), np.nan))
            elif p[0].endswith("GGA") and p[6] != "0":
                positions.append((nmea_degrees(p[2], p[3]), nmea_degrees(p[4], p[5]), float(p[9])))
        except (ValueError, IndexError):
            continue  # damaged sentence
    return (pd.DataFrame(times, columns=["log", "gps"]),
            pd.DataFrame(positions, columns=["lat", "lon", "alt"]))


# ---------------------------------------------------------------- metadata, clock, records

def check_position(sid, meta, positions, flags, span):
    if positions.empty:
        return
    lat, lon = positions.lat.median(), positions.lon.median()
    km = np.hypot((lat - meta.lat) * 111.2, (lon - meta.lon) * 111.2 * np.cos(np.radians(meta.lat)))
    if km > LIMITS["position_km"]:
        flags.add(sid, "metadata", *span, "listed position wrong", "correct",
                  f"GPS median is {km:.1f} km from stations.csv; set lat={lat:.4f}, lon={lon:.4f} "
                  "(confirm the station was not moved).")
    alt = positions.alt.median()
    if abs(alt - meta.elevation_m) > LIMITS["elevation_m"]:
        flags.add(sid, "metadata", *span, "listed elevation wrong", "correct",
                  f"GPS median altitude is {alt:.0f} m against {meta.elevation_m:.0f} m listed.")


def clock_segments(raw, fixes):
    """Find where the logger clock disagrees with GPS. Returns [(first_row, last_row, shift)].

    shift is what must be ADDED to the logger time. Row boundaries come from the
    jump in the record timestamps, because GPS sentences only arrive hourly.
    """
    # ignore GPS lines logged outside the period the records cover
    first_stamp, last_stamp = raw.timestamp_utc.min(), raw.timestamp_utc.max()
    fixes = fixes[fixes["log"].between(first_stamp - STEP, last_stamp + STEP)].reset_index(drop=True)
    if fixes.empty:
        return []
    offset = (fixes.gps - fixes["log"]).dt.total_seconds()
    level = offset.where(offset.abs() > LIMITS["clock_offset_s"], 0)
    level = (level / 60).round() * 60
    group = ((level - level.shift()).abs() > LIMITS["clock_offset_s"]).cumsum()
    stamps = raw.timestamp_utc
    jumps = np.flatnonzero((stamps.diff() != STEP).to_numpy())
    jumps = jumps[jumps > 0]
    segments, boundaries, shifts = [], [0], []
    previous_fix = None
    for _, idx in level.groupby(group).groups.items():
        shift = pd.Timedelta(seconds=float(level.loc[idx].median()))
        if previous_fix is not None:
            # the record jump whose size best matches the change in offset
            expected = STEP - (shift - shifts[-1])
            sizes = np.abs((stamps.diff().iloc[jumps] - expected).dt.total_seconds().to_numpy())
            if len(sizes) and sizes.min() <= 1800:
                boundaries.append(int(jumps[sizes.argmin()]))
            else:  # slow change with no visible jump: use the first fix that shows it
                boundaries.append(int((stamps >= fixes["log"].loc[idx[0]]).to_numpy().argmax()))
        shifts.append(shift)
        previous_fix = idx[-1]
    boundaries.append(len(raw))
    for first, stop, shift in zip(boundaries[:-1], boundaries[1:], shifts):
        if shift != pd.Timedelta(0) and stop > first:
            segments.append((first, stop - 1, shift))
    return segments


def load_station(sid, root, flags):
    raw = pd.read_csv(root / "data" / f"{sid}.csv", parse_dates=["timestamp_utc"])
    fixes, positions = read_gps(root / "gps" / f"{sid}.nmea")
    stamps = raw.timestamp_utc.copy()
    for first, last, shift in clock_segments(raw, fixes):
        raw.loc[first:last, "timestamp_utc"] += shift
        hours = shift.total_seconds() / 3600
        flags.add(sid, "all", raw.timestamp_utc[first], raw.timestamp_utc[last],
                  "logger clock wrong", "correct",
                  f"Add {hours:+.2f} h to rows stamped {stamps[first]:%Y-%m-%d %H:%M} to "
                  f"{stamps[last]:%Y-%m-%d %H:%M} (file rows {first + 2}-{last + 2}); "
                  "GPS time shows this offset; start_utc/end_utc here are corrected times.")

    # Repeated records, judged after the clock repair so overlapping stamps are not mistaken for copies
    copies = raw.duplicated(keep="first")
    if copies.any():
        times = raw.timestamp_utc[copies].sort_values()
        for a, b in runs(pd.Series(True, index=pd.DatetimeIndex(times))):
            n = int(times.between(a, b).sum())
            flags.add(sid, "all", a, b, "duplicate records", "exclude",
                      f"{n} rows are exact copies of earlier rows; drop only the extra copies, keep one of each.")
    raw = raw[~copies]
    clash = raw.timestamp_utc.duplicated(keep=False)
    if clash.any():
        times = pd.DatetimeIndex(raw.timestamp_utc[clash]).unique().sort_values()
        for a, b in runs(pd.Series(True, index=times)):
            flags.add(sid, "all", a, b, "conflicting records", "exclude",
                      "Same timestamp carries different values and GPS cannot tell which is right.")
    data = raw[~clash].set_index("timestamp_utc").sort_index()

    gaps = data.index.to_series().diff()
    for end, size in gaps[gaps > STEP].items():
        missing = int(size / STEP) - 1
        flags.add(sid, "all", end - size + STEP, end - STEP, "missing data", "exclude",
                  f"{missing} ten-minute records are absent; do not treat this period as observed.")
    return data, positions


# ---------------------------------------------------------------- single-station sensor checks

def check_spikes(sid, data, flags):
    t = data.temp_c
    bad = (t - t.rolling(7, center=True, min_periods=3).median()).abs() > LIMITS["spike_c"]
    for a, b in runs(bad):
        values = ", ".join(f"{v:g}" for v in t[a:b].unique())
        flags.add(sid, "temp_c", a, b, "impossible spike", "exclude",
                  f"Reads {values} C, more than {LIMITS['spike_c']:g} C from the surrounding hour.")
    data.loc[bad, "temp_c"] = np.nan


def check_flatline(sid, data, flags):
    for channel in ["temp_c", "pressure_hpa", "wind_dir_deg"]:
        x = data[channel]
        group = (x != x.shift()).cumsum()
        masked = []
        for _, run in x.groupby(group):
            if len(run) >= LIMITS["flat_samples"] and pd.notna(run.iloc[0]):
                a, b = run.index[0], run.index[-1]
                flags.add(sid, channel, a, b, "sensor stuck", "exclude",
                          f"{len(run)} consecutive readings are exactly {run.iloc[0]:g}.")
                masked.append(run.index)
        for index in masked:
            data.loc[index, channel] = np.nan


def check_humidity(sid, data, flags):
    rh = data.rh_pct
    bad = pd.Series(False, index=data.index)
    for a, b in runs(rh >= LIMITS["rh_edge"], max_gap=pd.Timedelta("1h")):
        part = rh[a:b]
        if part.max() > LIMITS["rh_fault"]:
            over = part[part > LIMITS["rh_fault"]].index[0]
            flags.add(sid, "rh_pct", a, b, "humidity stuck above 100", "exclude",
                      f"Stays near or above 100% and peaks at {part.max():g}%; first passes "
                      f"{LIMITS['rh_fault']:g}% at {over:%Y-%m-%d %H:%M}, so the earlier part is less certain.")
            bad[a:b] = True
    data.loc[bad, "rh_pct"] = np.nan


# ---------------------------------------------------------------- neighbour checks

def table(stations, channel):
    return pd.DataFrame({s: d[channel] for s, d in stations.items()}).sort_index()


def neighbours(wide, sid):
    others = wide.drop(columns=sid)
    return others.median(axis=1).where(others.count(axis=1) >= 3)


def anomalies(wide):
    """Remove each station's usual level (altitude, siting) before comparing stations.

    Without this, the median of raw pressures is just whichever station sits in the middle,
    and a step at that station appears as a false step at all the others.
    """
    return wide - wide.median()


def check_rain(stations, flags):
    rain = table(stations, "rain_mm")
    for sid, data in stations.items():
        own, ref = rain[sid], neighbours(rain, sid)
        window = "3h"
        nearby = ref.rolling(window, center=True, min_periods=1).sum()
        bursts = (own >= LIMITS["burst_mm"]) & (nearby < 1.0)
        burst_runs = runs(bursts, max_gap=pd.Timedelta("1h"))

        # dry spells: stretches between this gauge's own tips (bursts do not count as tips)
        tips = own.index[(own > 0) & ~bursts]
        edges = [own.index[0], *tips, own.index[-1]]
        blocked = []
        for left, right in zip(edges[:-1], edges[1:]):
            inside = ref[(ref.index > left) & (ref.index < right)]
            total = inside.sum()
            if total >= LIMITS["dry_neighbour_mm"]:
                wet = inside[inside > 0]
                blocked.append((wet.index[0], right - STEP, wet.index[-1], total))
        used = set()
        for start, end, last_wet, total in blocked:
            release = [(a, b) for a, b in burst_runs if start <= a <= end + pd.Timedelta("1D")]
            if release:
                a, b = release[0]
                used.add((a, b))
                amount = own[a:b].sum()
                flags.add(sid, "rain_mm", start, b, "blocked rain gauge", "exclude",
                          f"Reads nothing while neighbours' median totals {total:.1f} mm, then releases "
                          f"{amount:.1f} mm from {a:%m-%d %H:%M} with no matching rain nearby; "
                          "exact start of the blockage is uncertain.")
            else:
                flags.add(sid, "rain_mm", start, last_wet, "gauge misses rain", "exclude",
                          f"No tips while neighbours' median totals {total:.1f} mm.")
        for a, b in burst_runs:
            if (a, b) not in used:
                flags.add(sid, "rain_mm", a, b, "isolated rain burst", "exclude",
                          f"{own[a:b].sum():.1f} mm in a short burst while neighbours are essentially dry.")


def check_pressure_steps(stations, flags):
    pressure = anomalies(table(stations, "pressure_hpa"))
    for sid in stations:
        diff = (pressure[sid] - neighbours(pressure, sid)).dropna()
        if diff.empty:
            continue
        jump = diff.diff()
        found = []
        for when in jump.index[jump.abs() >= LIMITS["pressure_jump_hpa"]]:
            before = diff[when - pd.Timedelta("3D"):when - STEP].median()
            after = diff[when:when + pd.Timedelta("3D")].median()
            if abs(after - before) >= LIMITS["pressure_jump_hpa"]:
                found.append((when, after - before))
        for i, (when, _) in enumerate(found):
            end = found[i + 1][0] - STEP if i + 1 < len(found) else diff.index[-1]
            baseline_end = found[0][0] - STEP
            offset = diff[when:end].median() - diff[:baseline_end].median()
            if abs(offset) >= LIMITS["pressure_jump_hpa"]:
                flags.add(sid, "pressure_hpa", when, end, "pressure offset step", "correct",
                          f"Subtract {offset:.1f} hPa: sudden step against neighbours that persists "
                          "(estimate from medians before and after; sensor still needs calibration).")


def best_split(daily, min_days):
    """Day that best divides a daily series into two levels. Returns (day, before, after)."""
    values = daily.dropna()
    best = None
    for k in range(min_days, len(values) - min_days + 1):
        a, b = values.iloc[:k], values.iloc[k:]
        cost = ((a - a.median()).abs().sum() + (b - b.median()).abs().sum())
        if best is None or cost < best[0]:
            best = (cost, values.index[k], a, b)
    return None if best is None else best[1:]


def check_wind(stations, flags):
    wind = table(stations, "wind_kmh")
    for sid in stations:
        ref = neighbours(wind, sid)
        pair = pd.DataFrame({"own": wind[sid], "ref": ref}).dropna()
        daily = pair.resample("1D").sum()
        daily = daily[daily.ref > 0]
        log_ratio = np.log((daily.own + 1) / (daily.ref + 1))
        split = best_split(log_ratio, LIMITS["min_days"])
        if split is None:
            continue
        day, before, after = split
        factor = np.exp(after.median() - before.median())
        low = factor < LIMITS["wind_ratio"]
        if not (low or factor > 1 / LIMITS["wind_ratio"]):
            continue
        # require the two levels to be well separated, so a few windy days cannot trigger it
        separated = ((after < before.quantile(0.1)).mean() if low
                     else (after > before.quantile(0.9)).mean())
        if separated < 0.9:
            continue
        # refine the start: first 6 h block near the split that sits on the new side of the midpoint
        near = pair[day - pd.Timedelta("1D"):day + pd.Timedelta("1D")].resample("1h").sum()
        rolled = near.rolling(6, min_periods=6).sum().shift(-5)
        ratio = np.log((rolled.own + 6) / (rolled.ref + 6))
        middle = (before.median() + after.median()) / 2
        crossed = ratio[(ratio < middle) if low else (ratio > middle)]
        start = crossed.index[0] if len(crossed) else day
        flags.add(sid, "wind_kmh", start, pair.index[-1], "wind speed level change", "exclude",
                  f"Ratio to neighbours changed by a factor of {factor:.2f} and stayed there; no side-by-side "
                  "calibration exists, so no correction is applied (start is approximate).")


def check_sun_bias(stations, flags):
    temp = anomalies(table(stations, "temp_c"))
    for sid, data in stations.items():
        diff = temp[sid] - neighbours(temp, sid)
        sun = data.ghi_wm2.reindex(diff.index)
        sunny = diff[sun > 400].resample("1D").median()
        sunny_count = diff[sun > 400].resample("1D").count()
        night = diff[sun < 5].resample("1D").median()
        daily = sunny.where(sunny_count >= 12).dropna()
        split = best_split(daily, LIMITS["min_days"] * 2)
        if split is None:
            continue
        day, before, after = split
        change = after.median() - before.median()
        # control: an exposure fault warms sunny readings but leaves nights about the same
        night_change = night[day:].median() - night[:day - STEP].median()
        separated = (after > before.quantile(0.8)).mean()
        if (change < LIMITS["sun_bias_c"] or abs(night_change) > change / 2 or separated < 0.65):
            continue
        end = diff.dropna().index[-1]
        strong = diff[day:end][sun[day:end] > 400]
        # hide the suspect readings so they cannot later be reported as real weather
        data.loc[(data.index >= day) & (data.ghi_wm2 > 400), "temp_c"] = np.nan
        flags.add(sid, "temp_c", day, end, "warm bias in sunshine", "exclude",
                  f"Sunny readings rose {change:.1f} C against neighbours (nights changed {night_change:+.1f} C); "
                  f"exclude readings with ghi_wm2 above 400 ({len(strong)} rows), night values look usable; "
                  "cause not proven; start date is only good to within several days.")


# ---------------------------------------------------------------- odd but real

def check_real_events(stations, flags):
    """Things a simple range or jump test would reject, but other stations confirm."""
    temp = table(stations, "temp_c")
    change = temp - temp.shift(6)  # change over one hour
    # subtract the usual change for that time of day, so ordinary sunrise warming is not an "event"
    unusual = change - change.groupby(change.index.time).transform("median")
    sharp = unusual.abs() >= LIMITS["front_c_per_h"]
    around = sharp.astype(float).rolling("6h", center=True, min_periods=1).max()
    for sid in stations:
        confirmed = sharp[sid] & (around.drop(columns=sid).sum(axis=1) >= 1)
        for a, b in runs(confirmed, max_gap=pd.Timedelta("2h")):
            biggest = change[sid][a:b].loc[unusual[sid][a:b].abs().idxmax()]
            if abs(biggest) < LIMITS["front_c_per_h"]:
                continue
            others = int((around.drop(columns=sid)[a:b].max() > 0).sum())
            flags.add(sid, "temp_c", a - pd.Timedelta("1h"), b, "sharp change, real", "keep",
                      f"Changes {biggest:+.1f} C within an hour; {others} other station(s) also show a "
                      " change within 3 h; both are unusual for that time of day, so this looks like weather.")

    rain = table(stations, "rain_mm")
    wet_nearby = rain.rolling("6h", center=True, min_periods=1).sum()
    for sid in stations:
        heavy = (rain[sid] >= LIMITS["heavy_rain_mm"]) & (rain[sid] < LIMITS["burst_mm"])
        for a, b in runs(heavy, max_gap=pd.Timedelta("1h")):
            support = int((wet_nearby.drop(columns=sid)[a:b].max() >= 1.0).sum())
            if support >= 2:
                flags.add(sid, "rain_mm", a, b, "heavy rain, real", "keep",
                          f"Up to {rain[sid][a:b].max():g} mm per 10 min; {support} other stations "
                          "record at least 1 mm within about 3 h.")


# ---------------------------------------------------------------- main

def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    root = find_root(sys.argv[1])
    meta = pd.read_csv(root / "stations.csv").set_index("station_id")
    flags, stations = Flags(), {}

    for sid in meta.index:
        if not (root / "data" / f"{sid}.csv").exists():
            print(f"warning: no data file for {sid}", file=sys.stderr)
            continue
        data, positions = load_station(sid, root, flags)
        if data.empty:
            continue
        stations[sid] = data
        check_position(sid, meta.loc[sid], positions, flags, (data.index[0], data.index[-1]))

    # Order matters: remove obvious faults first so they do not distort neighbour comparisons
    for sid, data in stations.items():
        check_spikes(sid, data, flags)
        check_flatline(sid, data, flags)
        check_humidity(sid, data, flags)

    if len(stations) >= 4:
        check_rain(stations, flags)
        check_pressure_steps(stations, flags)
        check_wind(stations, flags)
        check_sun_bias(stations, flags)
        check_real_events(stations, flags)
    else:
        print("warning: fewer than 4 stations, neighbour checks skipped", file=sys.stderr)

    out = pd.DataFrame(flags, columns=COLUMNS).sort_values(["station_id", "start_utc", "channel"])
    out.to_csv("flags.csv", index=False)
    print(f"Wrote flags.csv with {len(out)} flags: {out.action.value_counts().to_dict()}")


if __name__ == "__main__":
    main()
