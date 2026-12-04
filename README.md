# Undervisited Radar

[![Undervisited Radar: Rank the Next Roblox Breakout](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Rank](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/davidfrancis-bit/makefun-undervisited-radar-entry/rank.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
[![Reward](https://make.fun/badge/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4/davidfrancis-bit/makefun-undervisited-radar-entry/reward.svg)](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)

An offline program that ranks the under-visited Roblox games most likely to
break out, built for the
[Undervisited Radar bounty](https://make.fun/bounty/u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4)
($500, 15 places paid).

## What it does

For each snapshot it reads `/input/<id>.in` (one JSON object with a
`snapshot_date` and a list of games) and writes `{"ranked": [...]}` to
`/output/<id>.out`: at most ten eligible game ids (total visits under
25,000), likeliest first, where a game breaks out when its visits reach
100,000 within the following 30 days.

The ranking is a small logistic model fitted on the kit's 12 practice
snapshots and their known 30-day outcomes (2,325 eligible games, 68
breakouts). It scores each game by its chance of covering the gap to
100,000 visits, from three ideas:

- **Active history, not calendar history.** The growth rate is fit only
  over the days since a game's first nonzero day, so a launch ramp is not
  mistaken for sustained growth. The 30-day gain is projected from the
  game's current daily level times a growth curve that peaks near
  0.18/day and then falls: a game that already grew explosively has
  usually spent its growth.
- **A one-day spike is not growth.** A game whose biggest day dwarfs its
  second-biggest day is heavily discounted; steady growers are promoted,
  and for new launches the staying-power signals (favorites share and
  session length) decide.
- **The week kind sets the list length.** The platform drift (the median
  daily growth of the established games) tells quiet, normal and viral
  weeks apart. A week drifting down hard is a week where nothing breaks
  out, so the program answers with an empty list; a viral week gets ten
  picks, and any other week gets five, because the score punishes a long
  list when only two or three games break out.

## Run it

```sh
python3 main.py
```

It reads every `*.in` file in `/input` and writes the matching `*.out`
file to `/output`. Standard library only, no network, deterministic
(no randomness; ties broken by game id), about 50 ms per snapshot.

## Local verification

Scored with the kit's own checker on all 13 public examples
(`node examples/reference/checker/pack/main.ts`): 12 of 13 pass at the
0.4 bar (92 of 100 dev points). The brief example scores 1.0, the three
no-breakout weeks score 1.0 with empty lists, and the viral weeks score
0.40–0.87. The one miss is a quiet week with two breakouts, one of them a
three-day-old launch.

| Case | Week | Score | Bar | Result |
| --- | --- | --- | --- | --- |
| ex1 | brief example | 1.00 | 1.00 | pass |
| p01 | quiet | 0.15 | 0.40 | fail |
| p02 | quiet | 0.55 | 0.40 | pass |
| p03 | quiet | 0.55 | 0.40 | pass |
| p04 | normal | 0.49 | 0.40 | pass |
| p05 | normal | 0.51 | 0.40 | pass |
| p06 | normal | 0.55 | 0.40 | pass |
| p07 | viral | 0.40 | 0.40 | pass |
| p08 | viral | 0.87 | 0.40 | pass |
| p09 | viral | 0.65 | 0.40 | pass |
| p10 | no-breakout | 1.00 | 0.40 | pass |
| p11 | no-breakout | 1.00 | 0.40 | pass |
| p12 | no-breakout | 1.00 | 0.40 | pass |

Each run takes about 50 ms per snapshot, well inside the 2-second cap,
and two runs produce byte-identical output.

## License

MIT. See [LICENSE](LICENSE).
