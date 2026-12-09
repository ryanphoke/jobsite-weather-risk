"""Address lookup using the free U.S. Census Bureau geocoder (no key needed)."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"


class GeocodeError(Exception):
    """The geocoding service could not be reached or returned an error."""


class AddressNotFound(GeocodeError):
    """The service worked but found no match for the address."""


@dataclass(frozen=True)
class GeocodeResult:
    matched_address: str
    latitude: float
    longitude: float


def geocode_address(address: str, http: httpx.Client) -> GeocodeResult:
    params = {"address": address, "benchmark": "Public_AR_Current", "format": "json"}
    try:
        response = http.get(CENSUS_URL, params=params, timeout=20)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise GeocodeError(f"Census geocoder unavailable: {exc}") from exc

    matches = (payload.get("result") or {}).get("addressMatches") or []
    if not matches:
        raise AddressNotFound(
            f"No match for '{address}'. Include street, city, and state, or enter coordinates."
        )
    best = matches[0]
    coords = best["coordinates"]
    return GeocodeResult(
        matched_address=best.get("matchedAddress", address),
        latitude=float(coords["y"]),
        longitude=float(coords["x"]),
    )
