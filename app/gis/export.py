"""Export the risk report as GIS files (OGR): GeoJSON, GeoPackage, KML, or zipped Shapefile.

Lets a company's GIS person open this week's at-risk sites in ArcGIS or QGIS,
or anyone open them in Google Earth.
"""

from __future__ import annotations

import io
import uuid
import zipfile

from app.gis import gdal, geo, ogr, require_gdal

FORMATS = {
    # format: (OGR driver, file extension, media type)
    "geojson": ("GeoJSON", "geojson", "application/geo+json"),
    "gpkg": ("GPKG", "gpkg", "application/geopackage+sqlite3"),
    "kml": ("KML", "kml", "application/vnd.google-earth.kml+xml"),
    "shp": ("ESRI Shapefile", "shp", "application/zip"),
}

FIELDS = [
    ("site_id", ogr.OFTInteger if ogr else None),
    ("name", ogr.OFTString if ogr else None),
    ("address", ogr.OFTString if ogr else None),
    ("risk_level", ogr.OFTString if ogr else None),
    ("risk_days", ogr.OFTString if ogr else None),
    ("issues", ogr.OFTString if ogr else None),
    ("alerts", ogr.OFTString if ogr else None),
    ("flood_zone", ogr.OFTString if ogr else None),
    ("rain72h_in", ogr.OFTReal if ogr else None),
    ("fcst_src", ogr.OFTString if ogr else None),
]


def _read_vsimem(path: str) -> bytes:
    handle = gdal.VSIFOpenL(path, "rb")
    try:
        size = gdal.VSIStatL(path).size
        return bytes(gdal.VSIFReadL(1, size, handle))
    finally:
        gdal.VSIFCloseL(handle)


def export_report(report: dict, fmt: str) -> tuple[bytes, str, str]:
    """Returns (content, media type, filename)."""
    require_gdal()
    if fmt not in FORMATS:
        raise ValueError(f"Unknown format {fmt!r}; choose from {sorted(FORMATS)}")
    driver_name, ext, media_type = FORMATS[fmt]
    folder = f"/vsimem/export_{uuid.uuid4().hex}"
    path = f"{folder}/job_site_risk.{ext}"
    gdal.Mkdir(folder, 0o755)
    try:
        ds = ogr.GetDriverByName(driver_name).CreateDataSource(path)
        # Shapefiles hold one geometry type per layer, so they get points only.
        geom_type = ogr.wkbPoint if fmt == "shp" else ogr.wkbUnknown
        layer = ds.CreateLayer("job_site_risk", srs=geo.srs(geo.WGS84), geom_type=geom_type)
        fields = list(FIELDS)
        if fmt == "kml":
            # KML maps "name" and "description" onto the Placemark, so Google
            # Earth's popup shows a readable summary. The other fields go in ExtendedData.
            fields.append(("description", ogr.OFTString))
        for name, ftype in fields:
            field = ogr.FieldDefn(name, ftype)
            if ftype == ogr.OFTString:
                field.SetWidth(254)
            layer.CreateField(field)

        for site in report["sites"]:
            risky_days = [d for d in site["days"] if d["level"] != "none"]
            issues = "; ".join(f'{d["date"]}: ' + ", ".join(h["message"] for h in d["hits"]) for d in risky_days)
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetField("site_id", site["id"])
            feature.SetField("name", site["name"])
            feature.SetField("address", site.get("address") or "")
            feature.SetField("risk_level", site["level"])
            feature.SetField("risk_days", ", ".join(d["date"] for d in risky_days))
            feature.SetField("issues", issues[:254])
            feature.SetField("alerts", ", ".join(a["event"] for a in site.get("alerts", []))[:254])
            feature.SetField("flood_zone", (site.get("flood") or {}).get("zone") or "")
            rain = ((site.get("observed_rain") or {}).get("72h") or {}).get("max_in")
            if rain is not None:
                feature.SetField("rain72h_in", rain)
            feature.SetField("fcst_src", site.get("forecast_source") or "")
            if fmt == "kml":
                summary = f"{site['level'].upper()} this week" + (f": {issues}" if issues else "")
                feature.SetField("description", summary)

            if site.get("footprint") and fmt != "shp":
                geometry = geo.to_ogr(site["footprint"])
            else:
                geometry = ogr.Geometry(ogr.wkbPoint)
                geometry.AddPoint_2D(site["longitude"], site["latitude"])
            feature.SetGeometry(geometry)
            layer.CreateFeature(feature)
        ds = None  # flush to /vsimem

        if fmt == "shp":
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
                for name in gdal.ReadDir(folder) or []:
                    zf.writestr(name, _read_vsimem(f"{folder}/{name}"))
            return buffer.getvalue(), media_type, "job_site_risk_shp.zip"
        return _read_vsimem(path), media_type, f"job_site_risk.{ext}"
    finally:
        gdal.RmdirRecursive(folder)
