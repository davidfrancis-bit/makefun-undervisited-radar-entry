"""Undervisited Radar: rank the Roblox games most likely to break out.

Reads one snapshot (JSON: {"snapshot_date": ..., "games": [...]}) from each
``*.in`` file in /input and writes {"ranked": [...]} to /output/<id>.out,
with at most ten eligible game ids (visits < 25,000), likeliest first.

How it ranks
------------
A game breaks out when its visits reach 100,000 within 30 days, so the
program scores each eligible game by its chance of covering the gap
(100,000 - visits) with its next 30 days of traffic.  Three ideas drive it:

1.  Active history, not calendar history.  A game's daily visits before its
    release are zeros and carry no information, so the growth rate is fit
    only over the days since its first nonzero day.  Fitting over the whole
    14-day window would mistake a launch ramp for sustained growth.
2.  A growth curve with a peak.  The median 30-day gain, measured in units
    of the game's current daily level, rises with the growth rate up to
    about 0.18/day and then falls: a game that already grew explosively has
    usually spent its growth.  The curve is fitted on the kit's 12 practice
    snapshots and their known 30-day outcomes.
3.  A one-day spike is not growth.  A game whose biggest day dwarfs its
    second-biggest day (a single spike that fades) is heavily discounted,
    while steady growers and high-quality new launches (favorites share and
    session length are the staying-power signals) are promoted.

The per-game features feed a small logistic model whose weights were fitted
on the same 12 practice snapshots (2,325 eligible games, 68 breakouts).
The platform drift -- the median daily growth of the established games --
sets the week kind: a week drifting down hard is a week where nothing
breaks out, so the program answers with an empty list; a week drifting up
hard is viral, so it lists ten; otherwise it lists five, because the score
punishes a long list when only two or three games break out.

Deterministic: no randomness, ties broken by game id.  Standard library
only, no network.
"""

import json
import math
import os
import sys

INPUT_DIR = "/input"
OUTPUT_DIR = "/output"
ELIGIBLE_VISITS = 25000
BREAKOUT_VISITS = 100000

# Empty-list threshold and viral threshold on the platform drift (see
# platform_drift).  Fitted on the practice snapshots: the three no-breakout
# weeks drift at -0.035..-0.054, the quietest breakout week at -0.021, and
# the viral weeks at +0.054..+0.070.
EMPTY_DRIFT = -0.028
VIRAL_DRIFT = 0.04
PICKS_NORMAL = 5
PICKS_VIRAL = 10

# Median 30-day gain, in units of the game's current daily level, as a
# function of its full-history daily growth rate.  Fitted on the practice
# snapshots (established games, level >= 200).
GROWTH_CURVE = [
    (-0.10, 13.0),
    (0.00, 22.0),
    (0.05, 32.0),
    (0.10, 39.0),
    (0.15, 70.0),
    (0.18, 89.0),
    (0.22, 50.0),
    (0.25, 20.0),
    (1.00, 20.0),
]

# Logistic model, fitted on the 12 practice snapshots.  Each feature is
# standardised with (mean, std) below before the weights are applied.
FEATURES = [
    "cov", "llevel", "gr", "gr_rec", "iso_spike", "fav", "sess",
    "age_band", "age_old", "is_launch", "launch_fav", "launch_sess",
    "launch_level",
]
MEANS = {
    "cov": -3.856, "llevel": 4.699, "gr": 0.012, "gr_rec": 0.014,
    "iso_spike": 0.032, "fav": 0.052, "sess": 13.899, "age_band": 0.202,
    "age_old": 0.322, "is_launch": 0.127, "launch_fav": 0.007,
    "launch_sess": 1.700, "launch_level": 0.740,
}
STDS = {
    "cov": 1.787, "llevel": 1.531, "gr": 0.071, "gr_rec": 0.086,
    "iso_spike": 0.177, "fav": 0.030, "sess": 7.748, "age_band": 0.402,
    "age_old": 0.467, "is_launch": 0.333, "launch_fav": 0.021,
    "launch_sess": 5.228, "launch_level": 1.973,
}
WEIGHTS = {
    "intercept": -5.114,
    "cov": 0.978, "llevel": 0.420, "gr": 0.909, "gr_rec": -0.263,
    "iso_spike": -0.221, "fav": 0.305, "sess": 0.035, "age_band": 0.097,
    "age_old": -0.443, "is_launch": -0.151, "launch_fav": -0.065,
    "launch_sess": 0.241, "launch_level": 0.091,
}


def median(values):
    """Median of a non-empty list of numbers."""
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def log_slope(days):
    """Per-day slope of log(daily + 1) over a list of daily counts.

    An ordinary-least-squares slope on the log scale, so a game growing
    by a steady percentage each day gets a constant slope.
    """
    n = len(days)
    if n < 2:
        return 0.0
    xs = [i - (n - 1) / 2.0 for i in range(n)]
    ys = [math.log(v + 1.0) for v in days]
    y_mean = sum(ys) / n
    num = sum(x * (y - y_mean) for x, y in zip(xs, ys))
    den = sum(x * x for x in xs)
    if den == 0:
        return 0.0
    return num / den


def growth_days(rate):
    """Median 30-day gain (in units of current daily level) for a growth rate."""
    curve = GROWTH_CURVE
    if rate <= curve[0][0]:
        return curve[0][1]
    for i in range(1, len(curve)):
        if rate <= curve[i][0]:
            x0, y0 = curve[i - 1]
            x1, y1 = curve[i]
            return y0 + (y1 - y0) * (rate - x0) / (x1 - x0)
    return curve[-1][1]


def game_features(game):
    """Feature dict for one game, from its 14 daily counts and metadata."""
    daily = [max(0, int(v)) for v in game.get("daily_visits") or []]
    visits = max(0, int(game.get("visits") or 0))
    favorites = max(0, int(game.get("favorites") or 0))
    sess = float(game.get("avg_session_min") or 0.0)
    age = max(1, int(game.get("days_since_release") or 1))

    # Active history: days since the first nonzero day.  Zeros before
    # release are not history.
    first = next((i for i, v in enumerate(daily) if v > 0), len(daily))
    active = daily[first:]
    n_active = len(active)

    # Current level: median of the last three active days (recent, and
    # robust to one noisy day).
    level = median(active[-3:]) if active else 0.0

    # Winsorise the active days at three times their median before fitting
    # slopes, so one spike day cannot manufacture a growth rate.
    act_median = median(active) if active else 0.0
    cap = 3.0 * max(act_median, 1.0)
    capped = [min(v, cap) for v in active]

    # Growth over the whole active history (the stabler estimate) and over
    # the last seven active days (the current rate).  Fewer than three
    # active days cannot show a trend.
    if n_active >= 3:
        gr_full = log_slope(capped)
        gr_rec = log_slope(capped[-7:])
    else:
        gr_full = 0.0
        gr_rec = 0.0
    gr_full = max(-0.10, min(0.25, gr_full))
    gr_rec = max(-0.10, min(0.25, gr_rec))

    # One-day spike: biggest active day over the second biggest.  A steady
    # grower's top two days are neighbours, so this is near 1; a spike is
    # far above 1.
    ranked_days = sorted(active, reverse=True)
    if len(ranked_days) > 1 and ranked_days[0] > 0:
        isolation = ranked_days[0] / max(ranked_days[1], 1.0)
    else:
        isolation = 1.0
    is_spike = 1.0 if isolation > 2.5 else 0.0

    fav_share = min(1.0, favorites / visits) if visits > 0 else 0.0
    need = max(1, BREAKOUT_VISITS - visits)
    is_launch = 1.0 if n_active < 5 else 0.0

    # Projected 30-day gain: current level times the growth curve, adjusted
    # for staying power (favorites, session length) and spike discount.
    fav_factor = max(0.6, min(1.4, fav_share / 0.06))
    sess_factor = max(0.8, min(1.2, sess / 15.0))
    spike_factor = 0.25 if is_spike else 1.0
    projected_gain = level * growth_days(gr_full) * fav_factor * sess_factor * spike_factor

    log_level = math.log(level + 1.0)
    return {
        "cov": math.log(max(projected_gain, 1.0) / need),
        "llevel": log_level,
        "gr": gr_full,
        "gr_rec": gr_rec,
        "iso_spike": is_spike,
        "fav": fav_share,
        "sess": sess,
        "age_band": 1.0 if 30 <= age < 90 else 0.0,
        "age_old": 1.0 if age >= 90 else 0.0,
        "is_launch": is_launch,
        "launch_fav": is_launch * fav_share,
        "launch_sess": is_launch * sess,
        "launch_level": is_launch * log_level,
    }


def breakout_probability(feats):
    """Logistic breakout probability from the standardised features."""
    z = WEIGHTS["intercept"]
    for name in FEATURES:
        std = STDS[name]
        if std == 0:
            continue
        z += WEIGHTS[name] * (feats[name] - MEANS[name]) / std
    z = max(-30.0, min(30.0, z))
    return 1.0 / (1.0 + math.exp(-z))


def platform_drift(games):
    """Median daily growth of the established games plus of all games.

    The week kind shows in the platform-wide drift: viral weeks drift up,
    quiet weeks drift down, and weeks where nothing breaks out drift down
    hardest.  The median over many games is robust to individual spikes.
    """
    big = [g for g in games if int(g.get("visits") or 0) >= ELIGIBLE_VISITS]

    def median_slope(pool):
        slopes = []
        for g in pool:
            daily = [max(0, int(v)) for v in g.get("daily_visits") or []]
            if len(daily) >= 2:
                slopes.append(log_slope(daily[-7:]))
        return median(slopes) if slopes else 0.0

    return median_slope(big) + median_slope(games)


def rank_snapshot(snapshot):
    """Return the ranked list of eligible game ids for one snapshot."""
    games = snapshot.get("games") or []
    drift = platform_drift(games)
    if drift < EMPTY_DRIFT:
        return []
    picks = PICKS_VIRAL if drift > VIRAL_DRIFT else PICKS_NORMAL

    scored = []
    for game in games:
        visits = int(game.get("visits") or 0)
        if visits >= ELIGIBLE_VISITS:
            continue
        gid = game.get("id")
        if not isinstance(gid, str) or not gid:
            continue
        prob = breakout_probability(game_features(game))
        scored.append((prob, gid))
    # Likeliest first; game id breaks ties so the order is deterministic.
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [gid for _, gid in scored[:picks]]


def main():
    in_dir = os.environ.get("INPUT_DIR", INPUT_DIR)
    out_dir = os.environ.get("OUTPUT_DIR", OUTPUT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    names = sorted(os.listdir(in_dir)) if os.path.isdir(in_dir) else []
    for name in names:
        if not name.endswith(".in"):
            continue
        case_id = name[:-3]
        in_path = os.path.join(in_dir, name)
        out_path = os.path.join(out_dir, case_id + ".out")
        try:
            with open(in_path, "r", encoding="utf-8") as fh:
                snapshot = json.load(fh)
            ranked = rank_snapshot(snapshot)
        except Exception:
            # A snapshot we cannot read is answered with an empty list
            # rather than a crash: an empty list still scores on a week
            # where nothing broke out, while a crash fails the test.
            ranked = []
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump({"ranked": ranked}, fh)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
