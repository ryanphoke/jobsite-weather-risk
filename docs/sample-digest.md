# Sample weekly digest

This is real output from a live run on December 8, 2026, using the 12 demo job sites
(`python -m app.seed`) and that day's National Weather Service forecast.
The site names and the company are made up. The weather is real.

## Email

![Digest email](sample-digest-email.png)

Plain-text version (also what `python -m app.digest` prints):

```text
Subject: Summit Ridge Builders: 8 sites at risk this week (Dec 8–14)

Weather risk digest: 8 sites at risk this week
Dec 8–14 · 12 job sites checked

🟠 Beltline Park Pavilion (Atlanta, GA)
    Sun Dec 13 [WATCH]: Rainfall 0.35 in (limit > 0.25 in)
    Mon Dec 14 [WATCH]: Rainfall 0.52 in (limit > 0.25 in)

🟠 Brickell Event Lawn (Miami, FL)
    Sun Dec 13 [WATCH]: Rainfall 0.36 in (limit > 0.25 in)
    Mon Dec 14 [WATCH]: Rainfall 0.79 in (limit > 0.25 in)

🟠 Front Range Distribution Center (Denver, CO)
    Tue Dec 8 [WATCH]: Low temperature 21°F (limit < 25°F)
    Sat Dec 12 [WATCH]: Low temperature 24°F (limit < 25°F)
    Sun Dec 13 [WATCH]: Low temperature 18°F (limit < 25°F)
    Mon Dec 14 [WATCH]: Low temperature 23°F (limit < 25°F)

🟠 Harborview Apartments (Seattle, WA)
    Thu Dec 10 [WATCH]: Rainfall 0.37 in (limit > 0.25 in)
    Mon Dec 14 [WATCH]: Rainfall 0.29 in (limit > 0.25 in)

🟠 Music Row Studio Build (Nashville, TN)
    Sun Dec 13 [WATCH]: Rainfall 0.87 in (limit > 0.25 in)
    Mon Dec 14 [WATCH]: Rainfall 0.61 in (limit > 0.25 in)

🟠 North Loop Townhomes (Minneapolis, MN)
    Mon Dec 14 [WATCH]: Low temperature 24°F (limit < 25°F)

🟠 Seaport Hotel Renovation (Boston, MA)
    Mon Dec 14 [WATCH]: Rainfall 0.66 in (limit > 0.25 in)

🟠 Wasatch Front Warehouse (Salt Lake City, UT)
    Sat Dec 12 [WATCH]: Low temperature 21°F (limit < 25°F)
    Sun Dec 13 [WATCH]: Low temperature 19°F (limit < 25°F)
    Mon Dec 14 [WATCH]: Low temperature 24°F (limit < 25°F)

✅ 4 sites clear all week.

See the map: https://your-server/
```

## Slack

Slack shows `*bold*` and `_italic_` as formatting:

```text
*8 sites at risk this week* (Dec 8–14, 12 sites checked)

🟠 *Beltline Park Pavilion*
• _Sun Dec 13_: Rainfall 0.35 in (limit > 0.25 in)
• _Mon Dec 14_: Rainfall 0.52 in (limit > 0.25 in)

🟠 *Brickell Event Lawn*
• _Sun Dec 13_: Rainfall 0.36 in (limit > 0.25 in)
• _Mon Dec 14_: Rainfall 0.79 in (limit > 0.25 in)

🟠 *Front Range Distribution Center*
• _Tue Dec 8_: Low temperature 21°F (limit < 25°F)
• _Sat Dec 12_: Low temperature 24°F (limit < 25°F)
• _Sun Dec 13_: Low temperature 18°F (limit < 25°F)
• _Mon Dec 14_: Low temperature 23°F (limit < 25°F)

🟠 *Harborview Apartments*
• _Thu Dec 10_: Rainfall 0.37 in (limit > 0.25 in)
• _Mon Dec 14_: Rainfall 0.29 in (limit > 0.25 in)

🟠 *Music Row Studio Build*
• _Sun Dec 13_: Rainfall 0.87 in (limit > 0.25 in)
• _Mon Dec 14_: Rainfall 0.61 in (limit > 0.25 in)

🟠 *North Loop Townhomes*
• _Mon Dec 14_: Low temperature 24°F (limit < 25°F)

🟠 *Seaport Hotel Renovation*
• _Mon Dec 14_: Rainfall 0.66 in (limit > 0.25 in)

🟠 *Wasatch Front Warehouse*
• _Sat Dec 12_: Low temperature 21°F (limit < 25°F)
• _Sun Dec 13_: Low temperature 19°F (limit < 25°F)
• _Mon Dec 14_: Low temperature 24°F (limit < 25°F)

✅ 4 sites clear all week.

<https://your-server/|Open the risk map>
```
