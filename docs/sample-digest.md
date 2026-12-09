# Sample weekly digest

This is real output from a live run on December 9, 2026, using the 15 demo job sites
(`python -m app.seed`), that day's National Weather Service forecast, NOAA radar rainfall,
active NWS alerts, and FEMA flood zones. The site names and the company are made up.
The weather and the flood zones are real.

Sites in a FEMA 100-year floodplain have their rain watches raised to warnings, and the
line under each site name says why.

## Email

![Digest email](sample-digest-email.png)

Plain-text version (also what `python -m app.digest` prints):

```text
Subject: Summit Ridge Builders: 13 sites at risk this week (Dec 9–15)

Weather risk digest: 13 sites at risk this week
Dec 9–15 · 15 job sites checked

🔴 Brickell Event Lawn (Miami, FL)
    In FEMA flood zone AE (100-year floodplain)
    Fri Dec 11 [WATCH]: Wind gusts 26 mph (limit > 25 mph)
    Sun Dec 13 [WATCH]: Wind gusts 29 mph (limit > 25 mph)
    Mon Dec 14 [WARNING]: Rainfall 0.44 in (limit > 0.25 in), raised to a warning: flood zone AE; Wind gusts 30 mph (limit > 25 mph)
    Tue Dec 15 [WARNING]: Rainfall 0.95 in (limit > 0.25 in), raised to a warning: flood zone AE

🔴 Buffalo Bayou Trail Restoration (Houston, TX)
    In FEMA flood zone AE (100-year floodplain)
    Sun Dec 13 [WARNING]: Rainfall 0.61 in (limit > 0.25 in), raised to a warning: flood zone AE

🔴 Seaport Hotel Renovation (Boston, MA)
    In FEMA flood zone AE (100-year floodplain) · 0.71" of rain already fell in the past 72 h
    Mon Dec 14 [WARNING]: Rainfall 0.37 in (limit > 0.25 in), raised to a warning: flood zone AE
    Tue Dec 15 [WARNING]: Rainfall 0.58 in (limit > 0.25 in), raised to a warning: flood zone AE

🟠 Beltline Park Pavilion (Atlanta, GA)
    1.45" of rain already fell in the past 72 h
    Sun Dec 13 [WATCH]: Rainfall 0.28 in (limit > 0.25 in)
    Mon Dec 14 [WATCH]: Rainfall 0.78 in (limit > 0.25 in)

🟠 Canalside Medical Clinic (Buffalo, NY)
    0.55" of rain already fell in the past 72 h
    Wed Dec 9 [WATCH]: Low temperature 36°F (limit < 40°F)
    Thu Dec 10 [WATCH]: Low temperature 34°F (limit < 40°F)
    Fri Dec 11 [WATCH]: Low temperature 35°F (limit < 40°F)
    Sat Dec 12 [WATCH]: Low temperature 33°F (limit < 40°F)
    Tue Dec 15 [WATCH]: Low temperature 38°F (limit < 40°F)

🟠 Front Range Distribution Center (Denver, CO)
    Wed Dec 9 [WATCH]: Low temperature 33°F (limit < 40°F); Sustained wind 22 mph (limit > 20 mph)
    Thu Dec 10 [WATCH]: Low temperature 29°F (limit < 40°F)
    Fri Dec 11 [WATCH]: Low temperature 32°F (limit < 40°F)
    Sat Dec 12 [WATCH]: Low temperature 22°F (limit < 25°F)
    Sun Dec 13 [WATCH]: Low temperature 18°F (limit < 25°F)
    Mon Dec 14 [WATCH]: Low temperature 23°F (limit < 25°F)
    Tue Dec 15 [WATCH]: Low temperature 22°F (limit < 25°F)

🟠 Harborview Apartments (Seattle, WA)
    Thu Dec 10 [WATCH]: Rainfall 0.30 in (limit > 0.25 in)

🟠 Lakeshore Office Tower (Chicago, IL)
    0.34" of rain already fell in the past 72 h
    Sat Dec 12 [WATCH]: Sustained wind 21 mph (limit > 20 mph)

🟠 Music Row Studio Build (Nashville, TN)
    0.34" of rain already fell in the past 72 h
    Sun Dec 13 [WATCH]: Rainfall 0.68 in (limit > 0.25 in)
    Mon Dec 14 [WATCH]: Rainfall 0.47 in (limit > 0.25 in)

🟠 North Loop Townhomes (Minneapolis, MN)
    Sun Dec 13 [WATCH]: Low temperature 23°F (limit < 25°F)
    Mon Dec 14 [WATCH]: Low temperature 23°F (limit < 25°F)
    Tue Dec 15 [WATCH]: Low temperature 18°F (limit < 25°F)

🟠 Prairie Ridge Subdivision (Castle Rock, CO)
    Part of the site is in FEMA flood zone AE
    Wed Dec 9 [WATCH]: High temperature 43°F (limit < 50°F)
    Thu Dec 10 [WATCH]: Low temperature 22°F (limit < 25°F)
    Sat Dec 12 [WATCH]: Low temperature 15°F (limit < 25°F); High temperature 31°F (limit < 50°F)
    Sun Dec 13 [WATCH]: Low temperature 11°F (limit < 25°F); High temperature 27°F (limit < 50°F)
    Mon Dec 14 [WATCH]: Low temperature 17°F (limit < 25°F); High temperature 29°F (limit < 50°F)
    Tue Dec 15 [WATCH]: Low temperature 15°F (limit < 25°F); High temperature 35°F (limit < 50°F)

🟠 Trinity Grove Retail (Dallas, TX)
    Mon Dec 14 [WATCH]: High temperature 49°F (limit < 50°F)

🟠 Wasatch Front Warehouse (Salt Lake City, UT)
    Wed Dec 9 [WATCH]: Low temperature 34°F (limit < 40°F)
    Thu Dec 10 [WATCH]: Low temperature 32°F (limit < 40°F)
    Fri Dec 11 [WATCH]: Low temperature 27°F (limit < 40°F)
    Sat Dec 12 [WATCH]: Low temperature 20°F (limit < 25°F)
    Sun Dec 13 [WATCH]: Low temperature 19°F (limit < 25°F)
    Mon Dec 14 [WATCH]: Low temperature 26°F (limit < 40°F)
    Tue Dec 15 [WATCH]: Low temperature 26°F (limit < 40°F)

✅ 2 sites clear all week.

See the map: https://your-server/
```

## Slack

Slack shows `*bold*` and `_italic_` as formatting:

```text
*13 sites at risk this week* (Dec 9–15, 15 sites checked)

🔴 *Brickell Event Lawn*
_In FEMA flood zone AE (100-year floodplain)_
• _Fri Dec 11_: Wind gusts 26 mph (limit > 25 mph)
• _Sun Dec 13_: Wind gusts 29 mph (limit > 25 mph)
• _Mon Dec 14_: Rainfall 0.44 in (limit > 0.25 in), raised to a warning: flood zone AE; Wind gusts 30 mph (limit > 25 mph)
• _Tue Dec 15_: Rainfall 0.95 in (limit > 0.25 in), raised to a warning: flood zone AE

🔴 *Buffalo Bayou Trail Restoration*
_In FEMA flood zone AE (100-year floodplain)_
• _Sun Dec 13_: Rainfall 0.61 in (limit > 0.25 in), raised to a warning: flood zone AE

🔴 *Seaport Hotel Renovation*
_In FEMA flood zone AE (100-year floodplain) · 0.71" of rain already fell in the past 72 h_
• _Mon Dec 14_: Rainfall 0.37 in (limit > 0.25 in), raised to a warning: flood zone AE
• _Tue Dec 15_: Rainfall 0.58 in (limit > 0.25 in), raised to a warning: flood zone AE

🟠 *Beltline Park Pavilion*
_1.45" of rain already fell in the past 72 h_
• _Sun Dec 13_: Rainfall 0.28 in (limit > 0.25 in)
• _Mon Dec 14_: Rainfall 0.78 in (limit > 0.25 in)

🟠 *Canalside Medical Clinic*
_0.55" of rain already fell in the past 72 h_
• _Wed Dec 9_: Low temperature 36°F (limit < 40°F)
• _Thu Dec 10_: Low temperature 34°F (limit < 40°F)
• _Fri Dec 11_: Low temperature 35°F (limit < 40°F)
• _Sat Dec 12_: Low temperature 33°F (limit < 40°F)
• _Tue Dec 15_: Low temperature 38°F (limit < 40°F)

🟠 *Front Range Distribution Center*
• _Wed Dec 9_: Low temperature 33°F (limit < 40°F); Sustained wind 22 mph (limit > 20 mph)
• _Thu Dec 10_: Low temperature 29°F (limit < 40°F)
• _Fri Dec 11_: Low temperature 32°F (limit < 40°F)
• _Sat Dec 12_: Low temperature 22°F (limit < 25°F)
• _Sun Dec 13_: Low temperature 18°F (limit < 25°F)
• _Mon Dec 14_: Low temperature 23°F (limit < 25°F)
• _Tue Dec 15_: Low temperature 22°F (limit < 25°F)

🟠 *Harborview Apartments*
• _Thu Dec 10_: Rainfall 0.30 in (limit > 0.25 in)

🟠 *Lakeshore Office Tower*
_0.34" of rain already fell in the past 72 h_
• _Sat Dec 12_: Sustained wind 21 mph (limit > 20 mph)

🟠 *Music Row Studio Build*
_0.34" of rain already fell in the past 72 h_
• _Sun Dec 13_: Rainfall 0.68 in (limit > 0.25 in)
• _Mon Dec 14_: Rainfall 0.47 in (limit > 0.25 in)

🟠 *North Loop Townhomes*
• _Sun Dec 13_: Low temperature 23°F (limit < 25°F)
• _Mon Dec 14_: Low temperature 23°F (limit < 25°F)
• _Tue Dec 15_: Low temperature 18°F (limit < 25°F)

🟠 *Prairie Ridge Subdivision*
_Part of the site is in FEMA flood zone AE_
• _Wed Dec 9_: High temperature 43°F (limit < 50°F)
• _Thu Dec 10_: Low temperature 22°F (limit < 25°F)
• _Sat Dec 12_: Low temperature 15°F (limit < 25°F); High temperature 31°F (limit < 50°F)
• _Sun Dec 13_: Low temperature 11°F (limit < 25°F); High temperature 27°F (limit < 50°F)
• _Mon Dec 14_: Low temperature 17°F (limit < 25°F); High temperature 29°F (limit < 50°F)
• _Tue Dec 15_: Low temperature 15°F (limit < 25°F); High temperature 35°F (limit < 50°F)

🟠 *Trinity Grove Retail*
• _Mon Dec 14_: High temperature 49°F (limit < 50°F)

🟠 *Wasatch Front Warehouse*
• _Wed Dec 9_: Low temperature 34°F (limit < 40°F)
• _Thu Dec 10_: Low temperature 32°F (limit < 40°F)
• _Fri Dec 11_: Low temperature 27°F (limit < 40°F)
• _Sat Dec 12_: Low temperature 20°F (limit < 25°F)
• _Sun Dec 13_: Low temperature 19°F (limit < 25°F)
• _Mon Dec 14_: Low temperature 26°F (limit < 40°F)
• _Tue Dec 15_: Low temperature 26°F (limit < 40°F)

✅ 2 sites clear all week.

<https://your-server/|Open the risk map>
```
