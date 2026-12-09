# NDFD GRIB2 vs. the NWS API: cross-check

The app can build each site's daily forecast two ways:

- **API** (`FORECAST_SOURCE=api`): JSON from `api.weather.gov/gridpoints`, one request per 2.5 km grid cell.
- **NDFD** (`FORECAST_SOURCE=ndfd`): the National Digital Forecast Database GRIB2 files, read with GDAL straight from NOAA's public S3 bucket (`/vsis3/noaa-ndfd-pds`) and sampled at each site's grid cells. Outlined and linear sites use every cell they touch.

Both come from the same NWS forecast, so they should agree. This table compares them for the 15 demo sites on December 9, 2026. Run it again any time with:

```bash
docker compose exec api python -m app.gis.compare
```

## Summary

Mean absolute difference over all site-days where both sources have a value:

| Value | Difference | Site-days |
|---|---|---|
| High temperature | 1.0 °F | 105 |
| Low temperature | 1.6 °F | 105 |
| Peak gust | 1.0 mph | 105 |
| Sustained wind | 0.5 mph | 105 |
| Rainfall | 0.006 in | 60 |

Why the two don't match exactly:

- **Day 1 lows.** The API still returns the hours of today that have already passed. NDFD starts at the next forecast hour, so it misses the overnight low and reads warmer.
- **Outlined sites.** Prairie Ridge and the I-35 corridor take the worst cell over the whole footprint (22 and 9 cells). The API uses only the representative point. That explains the higher gusts at Prairie Ridge.
- **Rain coverage.** NDFD 6-hour rain totals (QPF) only go out 3 days, so days 4–7 show `–`. The API's rainfall for those days is still used for the rain rules. NDFD drives temperature, wind, and gusts for all 7 days.
- **Timing.** The API and the S3 mirror can be a forecast cycle apart.

## Every site-day (API / NDFD)

| Site | Date | High °F | Low °F | Gust mph | Wind mph | Rain in |
|---|---|---|---|---|---|---|
| Harborview Apartments | 2026-12-09 | 56 / 56 | 48 / 50 | 26 / 26 | 16 / 16          0. | 07 / 0.06 |
| Harborview Apartments | 2026-12-10 | 54 / 54 | 44 / 45 | 31 / 31 | 17 / 17          0. | 30 / 0.30 |
| Harborview Apartments | 2026-12-11 | 48 / 48 | 42 / 42 | 22 / 22 | 14 / 14          0. | 01 / 0.01 |
| Harborview Apartments | 2026-12-12 | 45 / 45 | 38 / 39 | 20 / 19 | 14 / 14          0. | 03 / 0.00 |
| Harborview Apartments | 2026-12-13 | 49 / 48 | 44 / 45 | 23 / 21 | 15 / 14 | 0.13 / – |
| Harborview Apartments | 2026-12-14 | 49 / 49 | 45 / 46 | 21 / 21 | 14 / 14 | 0.20 / – |
| Harborview Apartments | 2026-12-15 | 48 / 48 | 44 / 46 | 16 / 16 | 12 / 11 | 0.01 / – |
| Front Range Distribution Center | 2026-12-09 | 46 / 46 | 26 / 33 | 36 / 36 | 22 / 22          0. | 00 / 0.00 |
| Front Range Distribution Center | 2026-12-10 | 51 / 51 | 29 / 29 | 16 / 16 | 9 / 9          0. | 00 / 0.00 |
| Front Range Distribution Center | 2026-12-11 | 55 / 55 | 31 / 32 | 22 / 25 | 12 / 11          0. | 00 / 0.00 |
| Front Range Distribution Center | 2026-12-12 | 33 / 34 | 22 / 22 | 24 / 32 | 13 / 10          0. | 02 / 0.02 |
| Front Range Distribution Center | 2026-12-13 | 34 / 31 | 17 / 18 | 18 / 21 | 12 / 10 | 0.00 / – |
| Front Range Distribution Center | 2026-12-14 | 35 / 32 | 22 / 23 | 17 / 17 | 8 / 8 | 0.00 / – |
| Front Range Distribution Center | 2026-12-15 | 40 / 37 | 22 / 22 | 22 / 21 | 12 / 10 | 0.00 / – |
| Lakeshore Office Tower | 2026-12-09 | 47 / 47 | 34 / 38 | 15 / 15 | 10 / 10          0. | 00 / 0.00 |
| Lakeshore Office Tower | 2026-12-10 | 42 / 42 | 35 / 35 | 24 / 24 | 16 / 16          0. | 01 / 0.01 |
| Lakeshore Office Tower | 2026-12-11 | 42 / 42 | 31 / 31 | 17 / 16 | 14 / 13          0. | 00 / 0.00 |
| Lakeshore Office Tower | 2026-12-12 | 54 / 52 | 38 / 38 | 33 / 29 | 23 / 21          0. | 00 / 0.00 |
| Lakeshore Office Tower | 2026-12-13 | 45 / 45 | 36 / 39 | 22 / 22 | 16 / 16 | – / – |
| Lakeshore Office Tower | 2026-12-14 | 43 / 42 | 34 / 35 | 17 / 16 | 13 / 11 | – / – |
| Lakeshore Office Tower | 2026-12-15 | 39 / 38 | 32 / 32 | 13 / 13 | 9 / 9 | – / – |
| Canalside Medical Clinic | 2026-12-09 | 44 / 44 | 36 / 36 | 20 / 11 | 13 / 10          0. | 00 / 0.00 |
| Canalside Medical Clinic | 2026-12-10 | 46 / 46 | 34 / 34 | 8 / 8 | 7 / 7          0. | 00 / 0.00 |
| Canalside Medical Clinic | 2026-12-11 | 42 / 42 | 34 / 35 | 17 / 17 | 9 / 9          0. | 00 / 0.00 |
| Canalside Medical Clinic | 2026-12-12 | 46 / 46 | 32 / 33 | 17 / 15 | 8 / 8          0. | 00 / 0.00 |
| Canalside Medical Clinic | 2026-12-13 | 54 / 53 | 42 / 42 | 24 / 24 | 12 / 11 | 0.00 / – |
| Canalside Medical Clinic | 2026-12-14 | 51 / 50 | 43 / 43 | 17 / 17 | 8 / 9 | – / – |
| Canalside Medical Clinic | 2026-12-15 | 45 / 46 | 37 / 38 | 16 / 16 | 9 / 9 | – / – |
| Seaport Hotel Renovation | 2026-12-09 | 49 / 49 | 35 / 36 | 24 / 21 | 13 / 13          0. | 00 / 0.00 |
| Seaport Hotel Renovation | 2026-12-10 | 45 / 45 | 32 / 32 | 8 / 8 | 6 / 6          0. | 00 / 0.00 |
| Seaport Hotel Renovation | 2026-12-11 | 44 / 44 | 36 / 36 | 16 / 16 | 12 / 11          0. | 00 / 0.00 |
| Seaport Hotel Renovation | 2026-12-12 | 45 / 43 | 34 / 34 | 22 / 21 | 14 / 14          0. | 00 / 0.00 |
| Seaport Hotel Renovation | 2026-12-13 | 50 / 48 | 34 / 35 | 14 / 14 | 8 / 8 | 0.00 / – |
| Seaport Hotel Renovation | 2026-12-14 | 58 / 56 | 45 / 46 | 29 / 25 | 22 / 16 | 0.37 / – |
| Seaport Hotel Renovation | 2026-12-15 | 56 / 56 | 48 / 52 | 30 / 30 | 23 / 23 | 0.58 / – |
| Trinity Grove Retail | 2026-12-09 | 64 / 64 | 42 / 48 | 15 / 15 | 8 / 8          0. | 00 / 0.00 |
| Trinity Grove Retail | 2026-12-10 | 62 / 62 | 44 / 44 | 21 / 21 | 12 / 11          0. | 00 / 0.00 |
| Trinity Grove Retail | 2026-12-11 | 69 / 69 | 40 / 40 | 30 / 30 | 16 / 16          0. | 00 / 0.00 |
| Trinity Grove Retail | 2026-12-12 | 74 / 70 | 52 / 54 | 31 / 31 | 17 / 17          0. | 00 / 0.00 |
| Trinity Grove Retail | 2026-12-13 | 56 / 55 | 40 / 46 | 26 / 24 | 14 / 14 | 0.11 / – |
| Trinity Grove Retail | 2026-12-14 | 52 / 49 | 35 / 36 | 14 / 14 | 8 / 8 | 0.00 / – |
| Trinity Grove Retail | 2026-12-15 | 53 / 50 | 35 / 35 | 16 / 15 | 8 / 8 | 0.00 / – |
| Desert Ridge School Addition | 2026-12-09 | 67 / 67 | 41 / 50 | 10 / 8 | 7 / 6          0. | 00 / 0.00 |
| Desert Ridge School Addition | 2026-12-10 | 72 / 72 | 45 / 45 | 8 / 8 | 7 / 7          0. | 00 / 0.00 |
| Desert Ridge School Addition | 2026-12-11 | 69 / 69 | 45 / 45 | 9 / 9 | 5 / 5          0. | 00 / 0.00 |
| Desert Ridge School Addition | 2026-12-12 | 66 / 63 | 45 / 45 | 10 / 10 | 6 / 6          0. | 00 / 0.00 |
| Desert Ridge School Addition | 2026-12-13 | 62 / 59 | 40 / 42 | 21 / 18 | 10 / 9 | 0.00 / – |
| Desert Ridge School Addition | 2026-12-14 | 61 / 59 | 38 / 39 | 7 / 7 | 5 / 5 | 0.00 / – |
| Desert Ridge School Addition | 2026-12-15 | 63 / 61 | 39 / 40 | 8 / 8 | 6 / 6 | 0.00 / – |
| Brickell Event Lawn | 2026-12-09 | 82 / 82 | 75 / 79 | 12 / 11 | 8 / 8          0. | 00 / 0.00 |
| Brickell Event Lawn | 2026-12-10 | 85 / 85 | 73 / 73 | 21 / 21 | 16 / 16          0. | 00 / 0.00 |
| Brickell Event Lawn | 2026-12-11 | 72 / 72 | 63 / 64 | 26 / 26 | 20 / 19          0. | 00 / 0.00 |
| Brickell Event Lawn | 2026-12-12 | 77 / 76 | 62 / 62 | 22 / 21 | 16 / 15          0. | 00 / 0.00 |
| Brickell Event Lawn | 2026-12-13 | 81 / 79 | 74 / 75 | 29 / 29 | 22 / 21 | 0.12 / – |
| Brickell Event Lawn | 2026-12-14 | 81 / 81 | 77 / 78 | 31 / 30 | 23 / 23 | 0.44 / – |
| Brickell Event Lawn | 2026-12-15 | 80 / 80 | 74 / 76 | 20 / 19 | 14 / 14 | 0.95 / – |
| North Loop Townhomes | 2026-12-09 | 45 / 45 | 34 / 38 | 21 / 21 | 12 / 11          0. | 00 / 0.00 |
| North Loop Townhomes | 2026-12-10 | 40 / 40 | 29 / 29 | 23 / 23 | 13 / 13          0. | 00 / 0.00 |
| North Loop Townhomes | 2026-12-11 | 47 / 47 | 28 / 28 | 20 / 19 | 10 / 10          0. | 00 / 0.00 |
| North Loop Townhomes | 2026-12-12 | 41 / 41 | 29 / 37 | 23 / 22 | 14 / 13          0. | 08 / 0.00 |
| North Loop Townhomes | 2026-12-13 | 33 / 32 | 23 / 26 | 28 / 24 | 16 / 14 | 0.00 / – |
| North Loop Townhomes | 2026-12-14 | 34 / 33 | 23 / 25 | 16 / 15 | 8 / 7 | 0.00 / – |
| North Loop Townhomes | 2026-12-15 | 29 / 29 | 18 / 20 | 16 / 14 | 8 / 7 | 0.00 / – |
| Music Row Studio Build | 2026-12-09 | 54 / 54 | 33 / 39 | 10 / 10 | 6 / 6          0. | 00 / 0.00 |
| Music Row Studio Build | 2026-12-10 | 53 / 53 | 33 / 33 | 23 / 23 | 16 / 16          0. | 02 / 0.02 |
| Music Row Studio Build | 2026-12-11 | 51 / 51 | 29 / 30 | 15 / 15 | 9 / 9          0. | 00 / 0.00 |
| Music Row Studio Build | 2026-12-12 | 56 / 55 | 35 / 33 | 25 / 23 | 16 / 14          0. | 01 / 0.00 |
| Music Row Studio Build | 2026-12-13 | 56 / 54 | 44 / 44 | 24 / 24 | 15 / 15 | 0.68 / – |
| Music Row Studio Build | 2026-12-14 | 53 / 52 | 37 / 45 | 18 / 18 | 12 / 11 | 0.47 / – |
| Music Row Studio Build | 2026-12-15 | 48 / 46 | 31 / 31 | 13 / 13 | 8 / 7 | 0.00 / – |
| Wasatch Front Warehouse | 2026-12-09 | 42 / 42 | 30 / 34 | 6 / 6 | 2 / 2          0. | 00 / 0.00 |
| Wasatch Front Warehouse | 2026-12-10 | 47 / 47 | 32 / 32 | 13 / 13 | 7 / 7          0. | 00 / 0.00 |
| Wasatch Front Warehouse | 2026-12-11 | 39 / 39 | 27 / 27 | 18 / 18 | 9 / 9          0. | 06 / 0.06 |
| Wasatch Front Warehouse | 2026-12-12 | 31 / 29 | 20 / 20 | 12 / 7 | 5 / 3          0. | 11 / 0.02 |
| Wasatch Front Warehouse | 2026-12-13 | 32 / 30 | 18 / 19 | 10 / 10 | 5 / 5 | 0.01 / – |
| Wasatch Front Warehouse | 2026-12-14 | 34 / 32 | 25 / 26 | 10 / 8 | 3 / 3 | 0.05 / – |
| Wasatch Front Warehouse | 2026-12-15 | 37 / 35 | 26 / 26 | 10 / 9 | 5 / 5 | 0.00 / – |
| Beltline Park Pavilion | 2026-12-09 | 56 / 56 | 44 / 52 | 8 / 8 | 3 / 3          0. | 16 / 0.16 |
| Beltline Park Pavilion | 2026-12-10 | 56 / 56 | 44 / 44 | 29 / 29 | 16 / 16          0. | 00 / 0.00 |
| Beltline Park Pavilion | 2026-12-11 | 50 / 50 | 38 / 38 | 28 / 28 | 15 / 15          0. | 00 / 0.00 |
| Beltline Park Pavilion | 2026-12-12 | 55 / 53 | 32 / 33 | 13 / 11 | 7 / 6          0. | 00 / 0.00 |
| Beltline Park Pavilion | 2026-12-13 | 58 / 56 | 40 / 42 | 22 / 22 | 12 / 11 | 0.28 / – |
| Beltline Park Pavilion | 2026-12-14 | 62 / 61 | 51 / 54 | 22 / 23 | 10 / 13 | 0.78 / – |
| Beltline Park Pavilion | 2026-12-15 | 53 / 56 | 42 / 45 | 21 / 19 | 13 / 11 | 0.03 / – |
| Buffalo Bayou Trail Restoration | 2026-12-09 | 58 / 58 | 49 / 50 | 9 / 9 | 6 / 6          0. | 01 / 0.01 |
| Buffalo Bayou Trail Restoration | 2026-12-10 | 63 / 63 | 45 / 45 | 13 / 13 | 8 / 8          0. | 00 / 0.00 |
| Buffalo Bayou Trail Restoration | 2026-12-11 | 68 / 68 | 40 / 40 | 14 / 14 | 9 / 9          0. | 03 / 0.03 |
| Buffalo Bayou Trail Restoration | 2026-12-12 | 72 / 71 | 57 / 57 | 15 / 15 | 10 / 10          0. | 19 / 0.08 |
| Buffalo Bayou Trail Restoration | 2026-12-13 | 68 / 66 | 52 / 63 | 25 / 21 | 16 / 11 | 0.61 / – |
| Buffalo Bayou Trail Restoration | 2026-12-14 | 54 / 52 | 44 / 45 | 22 / 22 | 16 / 16 | 0.02 / – |
| Buffalo Bayou Trail Restoration | 2026-12-15 | 54 / 52 | 40 / 41 | 12 / 11 | 6 / 6 | 0.00 / – |
| I-35 Corridor Resurfacing | 2026-12-09 | 64 / 66 | 43 / 44 | 15 / 15 | 9 / 9          0. | 00 / 0.00 |
| I-35 Corridor Resurfacing | 2026-12-10 | 63 / 64 | 42 / 41 | 21 / 21 | 13 / 14          0. | 00 / 0.00 |
| I-35 Corridor Resurfacing | 2026-12-11 | 67 / 68 | 36 / 35 | 28 / 29 | 18 / 19          0. | 00 / 0.00 |
| I-35 Corridor Resurfacing | 2026-12-12 | 77 / 73 | 52 / 52 | 28 / 28 | 18 / 18          0. | 00 / 0.00 |
| I-35 Corridor Resurfacing | 2026-12-13 | 57 / 58 | 40 / 48 | 28 / 31 | 20 / 19 | 0.10 / – |
| I-35 Corridor Resurfacing | 2026-12-14 | 52 / 51 | 33 / 33 | 17 / 17 | 12 / 11 | 0.00 / – |
| I-35 Corridor Resurfacing | 2026-12-15 | 53 / 52 | 34 / 33 | 16 / 17 | 10 / 10 | 0.00 / – |
| Prairie Ridge Subdivision | 2026-12-09 | 43 / 43 | 17 / 26 | 33 / 34 | 20 / 21          0. | 00 / 0.00 |
| Prairie Ridge Subdivision | 2026-12-10 | 49 / 50 | 23 / 22 | 13 / 16 | 8 / 9          0. | 00 / 0.00 |
| Prairie Ridge Subdivision | 2026-12-11 | 52 / 53 | 28 / 28 | 22 / 23 | 14 / 15          0. | 00 / 0.00 |
| Prairie Ridge Subdivision | 2026-12-12 | 30 / 31 | 16 / 15 | 15 / 21 | 7 / 8          0. | 04 / 0.02 |
| Prairie Ridge Subdivision | 2026-12-13 | 32 / 27 | 10 / 11 | 17 / 18 | 9 / 8 | 0.01 / – |
| Prairie Ridge Subdivision | 2026-12-14 | 33 / 29 | 17 / 17 | 14 / 18 | 8 / 9 | 0.00 / – |
| Prairie Ridge Subdivision | 2026-12-15 | 37 / 35 | 16 / 15 | 16 / 19 | 10 / 11 | 0.00 / – |
