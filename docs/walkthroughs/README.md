# Walk-throughs

One file per issue, written before its PR is opened. See
`.claude/skills/issue-walkthrough/SKILL.md` for what goes in one and
`docs/14-workflow.md` for where it sits in the workflow.

These exist because a diff records what changed and not what we learned, and in
this project the second one is the point. If you want to know why a number is
what it is, or what we abandoned to get it, start here rather than in the commit
log.

| Issue | What it asked | Short answer |
|---|---|---|
| [NVB-76](NVB-76.md) | Can we profile a beer from its text and numbers well enough to trust? | Yes, but barely — style-average alone is worth r = 0.53–0.84 and text adds ~+0.03 |
| [NVB-96](NVB-96.md) | Can the profiler tell two beers of the *same style* apart? | Barely — same-style pair accuracy 0.608 on Bitter, 0.566 on Hoppy, ~chance elsewhere |
| [NVB-77](NVB-77.md) | How many dimensions is taste, really? | About five — 5 of 11 components carry 80%, only 3 clear a noise null, and PC2 is sourness rather than the hop axis we predicted |
| [NVB-115](NVB-115.md) | Can the loop run end to end from Claude, and does the model personalise? | It runs. On 1,000 other drinkers it beats own-style average easily and the crowd by only 4% MAE |
| [NVB-116](NVB-116.md) | Can local and unknown beers be more than a guess? | 197 local beers built in, the rest looked up once and kept. Style and ABV only: flavour is still the style's average |
