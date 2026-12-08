"""Build the static "potential exposure" reference file for the emergency-alert redesign.

Output (consumed by tools/emergency_alerts/situation_replay.py ``load_ref()`` and
intelligence/emergency_situations.py ``RefPoint``/``ExposureIndex``):

    data/reference/exposure_ref.csv            lat,lon,kind,value,name,critical
    data/reference/exposure_ref.manifest.json  per-source provenance, licence, currency, sha256, row counts
    data/reference/ATTRIBUTION.md              human-readable attribution and currency lines

If the CSV would exceed 8 MB it is written as ``exposure_ref.csv.gz`` instead.

Sources (only these; each licence is re-read before download and a source whose licence
does not read CC BY 4.0 is skipped and recorded as skipped in the manifest):

  population     ABS Census 2021 GCP DataPack, Suburbs and Localities (SAL), table G01
                 ``Tot_P_P``, joined on SAL code to ASGS Edition 3 SAL_2021 polygons
                 (Non ABS Structures GeoPackage). One point per SAL with persons > 0.
                 The point is the CENTRE OF THE POLYGON'S BOUNDING BOX (read from the GPKG
                 geometry-header envelope, or the GPKG R-tree index when the blob carries no
                 envelope). It is not a true centroid and can fall outside an irregular SAL.
  emergency_facilities  GA Emergency Management Facilities (CSV) -> fire_station,
                 police_station, ambulance_station, ses_unit, emergency_facility; critical=false.
  fuel_terminals GA Liquid Fuel Terminals (GeoJSON) -> fuel_terminal; critical=true.
  airports / seaports  DITRDCSA Key Freight Route Airports / Seaports (zipped shapefile,
                 Web Mercator, parsed with struct) -> airport / seaport; critical=true.

Licence checks: data.gov.au CKAN ``package_show`` ``license_id``/``license_title``; the ABS
copyright page for the Census DataPack. The GA datasets read ``notspecified`` on data.gov.au;
their publisher catalogue (GA eCat, which data.gov.au harvests) is consulted and recorded,
but is only accepted with ``--publisher-licence-fallback``, and only when it reads plain
CC BY 4.0 with no added terms. ``--accept-licence KEY`` is an explicit operator override,
recorded as such in the manifest.

Usage:
    python3 tools/emergency_alerts/build_exposure_ref.py            # verify licences, download missing files, build
    python3 tools/emergency_alerts/build_exposure_ref.py --refresh  # re-download everything
    python3 tools/emergency_alerts/build_exposure_ref.py --offline  # cache only; reuses the cached licence reads

Python 3.12 stdlib only. Downloads go to the cache dir (default
/root/work/transform-out/exposure-ref-src/), never into the repo.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import io
import json
import math
import os
import re
import sqlite3
import struct
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = Path("/root/work/transform-out/exposure-ref-src")
DEFAULT_OUT = REPO / "data" / "reference"
MAX_PLAIN_BYTES = 8 * 1024 * 1024
UA = "exposure-ref-builder/1.0 (stdlib urllib)"
CKAN = "https://data.gov.au/data/api/3/action/package_show?id="
GA_ECAT_SEARCH = "https://ecat.ga.gov.au/geonetwork/srv/api/search/records/_search"
ABS_COPYRIGHT = "https://www.abs.gov.au/website-privacy-copyright-and-disclaimer"
ABS_CC_PHRASE = "provided under a Creative Commons Attribution 4.0 International licence"
CC_BY_4_TEXT = "Creative Commons Attribution 4.0 International"
HEADER = ["lat", "lon", "kind", "value", "name", "critical"]

SOURCES: dict[str, dict] = {
    "census_g01_sal": {
        "title": "Census of Population and Housing 2021, General Community Profile DataPack, "
                 "Suburbs and Localities (SAL) for Australia, short header (table G01)",
        "publisher": "Australian Bureau of Statistics",
        "landing_url": "https://www.abs.gov.au/census/find-census-data/datapacks",
        "download_url": "https://www.abs.gov.au/census/find-census-data/datapacks/download/"
                        "2021_GCP_SAL_for_AUS_short-header.zip",
        "file": "2021_GCP_SAL_for_AUS_short-header.zip",
        "licence_check": "abs_page",
        "reference_date": "2021-08-10 (Census night); values are ABS-perturbed counts",
        "attribution": "Based on Australian Bureau of Statistics, Census of Population and Housing 2021, "
                       "General Community Profile DataPack (Suburbs and Localities), table G01, "
                       "licensed under CC BY 4.0.",
    },
    "asgs_sal_2021": {
        "title": "ASGS Edition 3 (2021-2025) Non ABS Structures boundaries, GeoPackage (layer SAL_2021_AUST_GDA2020)",
        "publisher": "Australian Bureau of Statistics",
        "landing_url": "https://data.gov.au/data/dataset/asgs-edition-3-2021-boundaries",
        "download_url": "https://data.gov.au/data/dataset/3101b4cc-eff9-4ec7-af8e-ac9eb785ca64/resource/"
                        "94a4dd7b-ee57-4626-8955-cac2c4eafdab/download/"
                        "asgs_ed3_non_abs_structures_gda2020_updated_2025.gpkg",
        "file": "asgs_ed3_non_abs_structures_gda2020_updated_2025.gpkg",
        "licence_check": "ckan",
        "ckan_id": "asgs-edition-3-2021-boundaries",
        "reference_date": "ASGS Edition 3, SAL 2021 boundaries (GDA2020)",
        "attribution": "Based on Australian Bureau of Statistics, Australian Statistical Geography Standard (ASGS) "
                       "Edition 3, Suburbs and Localities 2021 boundaries, licensed under CC BY 4.0.",
    },
    "emergency_facilities": {
        "title": "Emergency Management Facilities Database",
        "publisher": "Geoscience Australia",
        "landing_url": "https://data.gov.au/data/dataset/emergency-management-facilities-database",
        "download_url": "https://d28rz98at9flks.cloudfront.net/147776/147776_01_2.csv",
        "file": "147776_01_2.csv",
        "licence_check": "ckan",
        "ckan_id": "emergency-management-facilities-database",
        "ga_ecat_id": "147776",
        "reference_date": "GA eCat publication 2023-10-17",
        "attribution": "© Commonwealth of Australia (Geoscience Australia). Emergency Management Facilities "
                       "Database, licensed under CC BY 4.0.",
    },
    "fuel_terminals": {
        "title": "Liquid Fuel Terminals",
        "publisher": "Geoscience Australia",
        "landing_url": "https://data.gov.au/data/dataset/liquid-fuel-terminals",
        "download_url": "https://d28rz98at9flks.cloudfront.net/147636/147636_00_0.geojson",
        "file": "147636_00_0.geojson",
        "licence_check": "ckan",
        "ckan_id": "liquid-fuel-terminals",
        "ga_ecat_id": "147636",
        "reference_date": "GA eCat publication 2023-01-19",
        "attribution": "© Commonwealth of Australia (Geoscience Australia) 2023. Liquid Fuel Terminals, "
                       "licensed under CC BY 4.0.",
    },
    "airports": {
        "title": "Key Freight Route Airports",
        "publisher": "Department of Infrastructure, Transport, Regional Development, Communications, Sport and the Arts",
        "landing_url": "https://data.gov.au/data/dataset/key-freight-route-airports",
        "download_url": "https://data.gov.au/data/dataset/4899654c-a162-4e84-8789-e689f03dc48f/resource/"
                        "04871e4a-3784-47b9-b308-645383686f3f/download/major_airport.zip",
        "file": "major_airport.zip",
        "licence_check": "ckan",
        "ckan_id": "key-freight-route-airports",
        "reference_date": "shapefile metadata date 2022-02-03",
        "attribution": "© Commonwealth of Australia (Department of Infrastructure, Transport, Regional Development, "
                       "Communications, Sport and the Arts). Key Freight Route Airports, licensed under CC BY 4.0.",
    },
    "seaports": {
        "title": "Key Freight Route Seaports",
        "publisher": "Department of Infrastructure, Transport, Regional Development, Communications, Sport and the Arts",
        "landing_url": "https://data.gov.au/data/dataset/key-freight-route-seaports",
        "download_url": "https://data.gov.au/data/dataset/070adadb-e0be-4585-9748-4c0f1822d782/resource/"
                        "7260f104-167d-47e1-aab6-c0635274b604/download/major_seaport.zip",
        "file": "major_seaport.zip",
        "licence_check": "ckan",
        "ckan_id": "key-freight-route-seaports",
        "reference_date": "shapefile metadata date 2022-02-03",
        "attribution": "© Commonwealth of Australia (Department of Infrastructure, Transport, Regional Development, "
                       "Communications, Sport and the Arts). Key Freight Route Seaports, licensed under CC BY 4.0.",
    },
}
# The population layer needs both of these; if either is skipped no population rows are built.
POPULATION_SOURCES = ("census_g01_sal", "asgs_sal_2021")

EMF_KIND = {
    "POLICING FACILITY": "police_station",
    "AMBULANCE STATION": "ambulance_station",
    "METRO FIRE FACILITY": "fire_station",
    "RURAL/COUNTRY FIRE SERVICE FACILITY": "fire_station",
    "SES FACILITY": "ses_unit",
    "OTHER EMERGENCY MANAGEMENT FACILITY": "emergency_facility",
}
GEOGRAPHIC_EPSG = {4283, 4326, 4939, 7843, 7844}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------- network

def _https(url: str) -> str:
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-https URL: {url[:80]}")
    return url


_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ident(name: str) -> str:
    """SQL identifier read from the GeoPackage's own metadata: allow plain identifiers only."""
    if not _IDENT.match(str(name)):
        raise ValueError(f"unexpected identifier in GeoPackage: {name!r}")
    return str(name)


def _get(url: str, *, data: bytes | None = None, headers: dict | None = None, timeout: int = 120) -> bytes:
    req = urllib.request.Request(_https(url), data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - https enforced by _https
        return r.read()


def download(url: str, dest: Path) -> dict:
    """Stream ``url`` to ``dest`` via a .part file; return HTTP Last-Modified (if any)."""
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(_https(url), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=1800) as r, open(tmp, "wb") as fh:  # nosec B310 - https enforced
        last_mod = r.headers.get("Last-Modified")
        while chunk := r.read(1 << 20):
            fh.write(chunk)
    os.replace(tmp, dest)
    return {"http_last_modified": last_mod}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- licence checks

def check_ckan(pkg: str) -> dict:
    d = json.loads(_get(CKAN + pkg))
    r = d["result"]
    return {
        "licence_id": r.get("license_id"),
        "licence_title": r.get("license_title"),
        "read_from": CKAN + pkg,
        "ok": r.get("license_id") == "cc-by-4.0",
        "metadata_modified": r.get("metadata_modified"),
        "resources_last_modified": {x.get("url"): x.get("last_modified") for x in r.get("resources", [])},
    }


def check_abs_page() -> dict:
    text = html.unescape(re.sub(r"<[^>]+>", " ", _get(ABS_COPYRIGHT).decode("utf-8", "replace")))
    text = re.sub(r"\s+", " ", text)
    ok = ABS_CC_PHRASE.lower() in text.lower()
    return {"licence_title": f"{CC_BY_4_TEXT} (page reads: 'All material presented on this website is "
                             f"{ABS_CC_PHRASE}', excluding listed third-party/branding items)" if ok else "not found",
            "read_from": ABS_COPYRIGHT, "ok": ok}


def check_ga_ecat(ecat_id: str) -> dict:
    body = json.dumps({"query": {"query_string": {"query": f"eCatId:{ecat_id}"}}, "size": 1,
                       "_source": ["legalconstraints", "legalconstraintslinkage", "resourceDate", "eCatId"]})
    d = json.loads(_get(GA_ECAT_SEARCH, data=body.encode(),
                        headers={"Content-Type": "application/json", "Accept": "application/json"}))
    hits = d.get("hits", {}).get("hits", [])
    src = hits[0]["_source"] if hits else {}
    text = src.get("legalconstraints") or ""
    if isinstance(text, list):
        text = " | ".join(map(str, text))
    plain = text.strip().rstrip(".").lower() in {"creative commons attribution 4.0 international licence",
                                                  "creative commons attribution 4.0 international license"}
    return {"licence_title": text, "linkage": src.get("legalconstraintslinkage"),
            "resource_dates": src.get("resourceDate"), "read_from": f"{GA_ECAT_SEARCH} (eCatId:{ecat_id})",
            "plain_cc_by_4": plain}


def verify_licence(key: str, src: dict, *, publisher_fallback: bool, accept: set[str]) -> dict:
    out: dict = {"checked_at": _now()}
    try:
        if src["licence_check"] == "abs_page":
            out["primary"] = check_abs_page()
        else:
            out["primary"] = check_ckan(src["ckan_id"])
    except (OSError, ValueError, KeyError) as exc:  # network/parse failure fails closed
        out["primary"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    accepted = bool(out["primary"].get("ok"))
    basis = "primary" if accepted else None
    if not accepted and src.get("ga_ecat_id"):
        try:
            out["publisher_catalogue"] = check_ga_ecat(src["ga_ecat_id"])
        except (OSError, ValueError, KeyError) as exc:
            out["publisher_catalogue"] = {"plain_cc_by_4": False, "error": f"{type(exc).__name__}: {exc}"}
        if publisher_fallback and out["publisher_catalogue"].get("plain_cc_by_4"):
            accepted, basis = True, "publisher_catalogue (--publisher-licence-fallback)"
    if not accepted and key in accept:
        accepted, basis = True, "operator override (--accept-licence)"
    out["accepted"], out["basis"] = accepted, basis
    return out


# ---------------------------------------------------------------- GeoPackage

def parse_gpkg_envelope(blob: bytes) -> tuple[float, float, float, float] | None:
    """Return (minx, maxx, miny, maxy) from a GeoPackage geometry blob header, or None if no envelope.

    Header: 'GP', version byte, flags byte, int32 srs_id, then the envelope. Flags bit 0 is byte
    order (1 = little endian); bits 1-3 the envelope code: 0 none, 1 xy (4 doubles), 2 xyz and
    3 xym (6), 4 xyzm (8). The first four doubles are always minx, maxx, miny, maxy.
    """
    if len(blob) < 8 or blob[:2] != b"GP":
        raise ValueError("not a GeoPackage geometry blob")
    flags = blob[3]
    code = (flags >> 1) & 0x07
    if code == 0:
        return None
    if code > 4:
        raise ValueError(f"invalid envelope code {code}")
    end = "<" if flags & 1 else ">"
    minx, maxx, miny, maxy = struct.unpack(end + "4d", blob[8:40])
    return minx, maxx, miny, maxy


def read_sal_points(gpkg: Path, table: str = "SAL_2021_AUST_GDA2020") -> tuple[dict[str, tuple[float, float, str]], dict]:
    """Map SAL code (5 digits, no prefix) -> (lat, lon, name) from envelope centres. Returns (points, stats)."""
    con = sqlite3.connect(f"file:{gpkg}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT column_name, srs_id FROM gpkg_geometry_columns WHERE table_name = ?",
                          (table,)).fetchone()
        if not row:
            raise ValueError(f"{table} not in gpkg_geometry_columns")
        gcol, srs_id = _ident(row[0]), row[1]
        table = _ident(table)
        org = con.execute("SELECT organization, organization_coordsys_id FROM gpkg_spatial_ref_sys WHERE srs_id = ?",
                          (srs_id,)).fetchone()
        if not org or str(org[0]).upper() != "EPSG" or int(org[1]) not in GEOGRAPHIC_EPSG:
            raise ValueError(f"{table} srs {srs_id} {org} is not a supported geographic CRS")
        pk = _ident(next((r[1] for r in con.execute(f'PRAGMA table_info("{table}")') if r[5]), "rowid"))
        rtree = f"rtree_{table}_{gcol}"
        has_rtree = con.execute("SELECT 1 FROM sqlite_master WHERE name = ?", (rtree,)).fetchone() is not None
        stats = {"features": 0, "from_header_envelope": 0, "from_rtree": 0, "no_geometry": 0,
                 "crs": f"EPSG:{org[1]}"}
        pts: dict[str, tuple[float, float, str]] = {}
        for fid, blob, code, name in con.execute(
                f'SELECT "{pk}", "{gcol}", SAL_CODE_2021, SAL_NAME_2021 FROM "{table}"'):  # nosec B608 - identifiers checked by _ident
            stats["features"] += 1
            env = parse_gpkg_envelope(blob) if blob else None
            if env:
                stats["from_header_envelope"] += 1
            elif blob and has_rtree:
                r = con.execute(f'SELECT minx, maxx, miny, maxy FROM "{rtree}" WHERE id = ?', (fid,)).fetchone()  # nosec B608
                env = tuple(r) if r else None
                stats["from_rtree"] += bool(env)
            if not env:
                stats["no_geometry"] += 1
                continue
            minx, maxx, miny, maxy = env
            pts[str(code)] = ((miny + maxy) / 2, (minx + maxx) / 2, str(name))
        return pts, stats
    finally:
        con.close()


# ---------------------------------------------------------------- Census G01

def read_census_g01(zip_path: Path) -> dict[str, int]:
    """SAL code (5 digits) -> Tot_P_P from the DataPack's G01 SAL CSV."""
    with zipfile.ZipFile(zip_path) as z:
        names = [n for n in z.namelist() if re.search(r"G01_AUST?_SAL\.csv$", n)]
        if len(names) != 1:
            raise ValueError(f"expected one G01 SAL csv in {zip_path.name}, found {names}")
        with z.open(names[0]) as fh:
            out = {}
            for r in csv.DictReader(io.TextIOWrapper(fh, encoding="utf-8-sig")):
                out[r["SAL_CODE_2021"].removeprefix("SAL")] = int(float(r["Tot_P_P"] or 0))
            return out


def build_population(census: dict[str, int], sal_pts: dict[str, tuple[float, float, str]]) -> tuple[list[dict], dict]:
    rows, zero, unmatched, unmatched_pop = [], 0, 0, 0
    for code, persons in census.items():
        if persons <= 0:
            zero += 1
            continue
        p = sal_pts.get(code)
        if not p:
            unmatched += 1
            unmatched_pop += persons
            continue
        rows.append({"lat": p[0], "lon": p[1], "kind": "population", "value": persons, "name": p[2],
                     "critical": False})
    return rows, {"census_rows": len(census), "dropped_zero_persons": zero,
                  "dropped_no_sal_geometry": unmatched, "persons_without_geometry": unmatched_pop}


# ---------------------------------------------------------------- GA sources

def parse_emf_csv(path: Path) -> tuple[list[dict], dict]:
    rows, skipped = [], {"non_operational": 0, "unknown_class": 0, "no_coords": 0}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        n = 0
        for r in csv.DictReader(fh):
            n += 1
            if (r.get("FACILITY_OPERATIONALSTATUS") or "").strip().upper() != "OPERATIONAL":
                skipped["non_operational"] += 1
                continue
            kind = EMF_KIND.get((r.get("CLASS") or "").strip().upper())
            if not kind:
                skipped["unknown_class"] += 1
                continue
            try:
                lat, lon = float(r["FACILITY_LAT"]), float(r["FACILITY_LONG"])
            except (TypeError, ValueError):
                skipped["no_coords"] += 1
                continue
            rows.append({"lat": lat, "lon": lon, "kind": kind, "value": 1,
                         "name": (r.get("FACILITY_NAME") or "").strip(), "critical": False})
    return rows, {"rows_in": n, **skipped}


def _coords_mean(geom: dict) -> tuple[float, float] | None:
    flat: list[list[float]] = []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            flat.append(c)
        else:
            for x in c:
                walk(x)

    walk(geom.get("coordinates") or [])
    if not flat:
        return None
    return sum(p[1] for p in flat) / len(flat), sum(p[0] for p in flat) / len(flat)


def parse_lft_geojson(path: Path) -> tuple[list[dict], dict]:
    with open(path, encoding="utf-8") as fh:
        fc = json.load(fh)
    rows, dropped, polys = [], 0, 0
    feats = fc.get("features", [])
    for f in feats:
        p = f.get("properties") or {}
        if str(p.get("OPERATIONALSTATUS") or "").strip().lower() != "operational":
            dropped += 1
            continue
        g = f.get("geometry") or {}
        polys += g.get("type") != "Point"
        ll = _coords_mean(g)
        if not ll:
            dropped += 1
            continue
        rows.append({"lat": ll[0], "lon": ll[1], "kind": "fuel_terminal", "value": 1,
                     "name": str(p.get("NAME") or "").strip(), "critical": True})
    return rows, {"rows_in": len(feats), "dropped_not_operational_or_no_geometry": dropped,
                  "non_point_geometries_averaged": polys}


# ---------------------------------------------------------------- shapefile (points)

R_MERC = 6378137.0


def mercator_to_lonlat(x: float, y: float) -> tuple[float, float]:
    lon = math.degrees(x / R_MERC)
    lat = math.degrees(2 * math.atan(math.exp(y / R_MERC)) - math.pi / 2)
    return lon, lat


def read_dbf(data: bytes) -> list[dict[str, str]]:
    n, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields = []
    for i in range(32, hlen - 1, 32):
        if data[i] == 0x0D:
            break
        fields.append((data[i:i + 11].split(b"\0")[0].decode("ascii"), data[i + 16]))
    out = []
    for k in range(n):
        rec = data[hlen + k * rlen: hlen + (k + 1) * rlen]
        if rec[:1] == b"*":  # deleted
            out.append({})
            continue
        pos, row = 1, {}
        for name, ln in fields:
            row[name] = rec[pos:pos + ln].decode("utf-8", "replace").strip()
            pos += ln
        out.append(row)
    return out


def read_shp_points(data: bytes) -> list[tuple[float, float] | None]:
    """(x, y) per record for Point/PointZ/PointM (mean for MultiPoint); None for null shapes."""
    if struct.unpack(">i", data[:4])[0] != 9994:
        raise ValueError("not a shapefile")
    out, pos = [], 100
    while pos + 8 <= len(data):
        clen = struct.unpack(">i", data[pos + 4:pos + 8])[0] * 2
        body = data[pos + 8: pos + 8 + clen]
        st = struct.unpack("<i", body[:4])[0]
        if st in (1, 11, 21):
            out.append(struct.unpack("<2d", body[4:20]))
        elif st in (8, 18, 28):
            npts = struct.unpack("<i", body[36:40])[0]
            xy = [struct.unpack("<2d", body[40 + 16 * i: 56 + 16 * i]) for i in range(npts)]
            out.append((sum(p[0] for p in xy) / npts, sum(p[1] for p in xy) / npts) if npts else None)
        elif st == 0:
            out.append(None)
        else:
            raise ValueError(f"unsupported shape type {st}")
        pos += 8 + clen
    return out


def parse_shapefile_zip(path: Path, kind: str, critical: bool = True) -> tuple[list[dict], dict]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()

        def member(ext: str) -> bytes:
            m = [n for n in names if n.lower().endswith(ext)]
            if len(m) != 1:
                raise ValueError(f"expected one {ext} in {path.name}")
            return z.read(m[0])

        shp, dbf = member(".shp"), member(".dbf")
        prj = member(".prj").decode("latin-1") if any(n.lower().endswith(".prj") for n in names) else ""
    merc = "mercator" in prj.lower()
    if prj.startswith("PROJCS") and not merc:
        raise ValueError(f"unsupported projection in {path.name}: {prj[:80]}")
    pts, attrs = read_shp_points(shp), read_dbf(dbf)
    if len(pts) != len(attrs):
        raise ValueError(f"{path.name}: shp/dbf record count mismatch")
    rows, dropped = [], 0
    for xy, a in zip(pts, attrs):
        if not xy or not a:
            dropped += 1
            continue
        lon, lat = mercator_to_lonlat(*xy) if merc else xy
        rows.append({"lat": lat, "lon": lon, "kind": kind, "value": 1, "name": a.get("name", ""),
                     "critical": critical})
    return rows, {"rows_in": len(pts), "dropped_null": dropped,
                  "crs_in": "WGS84 Web Mercator (EPSG:3857), inverse-projected" if merc else "geographic"}


# ---------------------------------------------------------------- build

def in_australia_bbox(r: dict) -> bool:
    return -55.0 <= r["lat"] <= -9.0 and 72.0 <= r["lon"] <= 168.0


def write_csv(rows: list[dict], out_dir: Path) -> Path:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HEADER)
    for r in rows:
        w.writerow([f"{r['lat']:.5f}", f"{r['lon']:.5f}", r["kind"], int(r["value"]), r["name"],
                    "true" if r["critical"] else "false"])
    data = buf.getvalue().encode("utf-8")
    plain, gz = out_dir / "exposure_ref.csv", out_dir / "exposure_ref.csv.gz"
    if len(data) > MAX_PLAIN_BYTES:
        with gzip.GzipFile(gz, "wb", mtime=0) as fh:
            fh.write(data)
        plain.unlink(missing_ok=True)
        return gz
    plain.write_bytes(data)
    gz.unlink(missing_ok=True)
    return plain


def write_attribution(manifest: dict, out_dir: Path) -> None:
    lines = ["# Exposure reference data: attribution", "",
             (f"`{manifest['output']['file']}` is derived from the sources below (built {manifest['built_at']} by "
              "`tools/emergency_alerts/build_exposure_ref.py`). Changes were made: records were filtered, joined, "
              "reduced to one point each and re-classified (see `exposure_ref.manifest.json`)."), ""]
    for s in manifest["sources"].values():
        if not s["included"]:
            continue
        lines += [f"## {s['title']}", "",
                  f"- {s['attribution']}",
                  f"- Publisher: {s['publisher']}. Source: {s['landing_url']}",
                  (f"- Licence: {s['licence']['summary']} (read from {s['licence']['read_from']}, "
                   f"{s['licence']['checked_at']}). https://creativecommons.org/licenses/by/4.0/"),
                  (f"- Currency: {s['currency']['reference_date']}; publisher last updated "
                   f"{s['currency'].get('last_updated') or 'not stated'}; retrieved {s['retrieved_at']}."), ""]
    skipped = [(k, s) for k, s in manifest["sources"].items() if not s["included"]]
    if skipped:
        lines += ["## Not included", ""]
        lines += [f"- {s['title']} ({s['publisher']}): {s['skip_reason']}" for _, s in skipped]
        lines.append("")
    lines += [("Population points are bounding-box centres of ABS SAL 2021 polygons, not true centroids. "
               "Census counts are ABS-perturbed values."), ""]
    (out_dir / "ATTRIBUTION.md").write_text("\n".join(lines), encoding="utf-8")


def _licence_summary(lic: dict) -> tuple[str, str]:
    p = lic.get("primary", {})
    pub = lic.get("publisher_catalogue") or {}
    if lic.get("basis", "") and lic["basis"].startswith("publisher_catalogue"):
        return pub.get("licence_title", ""), pub.get("read_from", "")
    title = p.get("licence_title") or p.get("error") or ""
    return title, p.get("read_from", "")


def build(args: argparse.Namespace) -> dict:
    cache, out_dir = Path(args.cache_dir), Path(args.out_dir)
    cache.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    lic_cache_path = cache / "licence_checks.json"
    fetch_cache_path = cache / "fetch_log.json"
    lic_cache = json.loads(lic_cache_path.read_text()) if lic_cache_path.exists() else {}
    fetch_log = json.loads(fetch_cache_path.read_text()) if fetch_cache_path.exists() else {}
    accept = set(args.accept_licence or [])

    srcs: dict[str, dict] = {}
    for key, src in SOURCES.items():
        if args.offline:
            lic = lic_cache.get(key)
            if not lic:
                raise SystemExit(f"--offline: no cached licence check for {key}; run online once")
            lic = {**lic, "from_cache": True}
            if lic["primary"].get("ok"):
                lic["accepted"], lic["basis"] = True, "primary"
            elif args.publisher_licence_fallback and (lic.get("publisher_catalogue") or {}).get("plain_cc_by_4"):
                lic["accepted"], lic["basis"] = True, "publisher_catalogue (--publisher-licence-fallback)"
            elif key in accept:
                lic["accepted"], lic["basis"] = True, "operator override (--accept-licence)"
            else:
                lic["accepted"], lic["basis"] = False, None
        else:
            lic = verify_licence(key, src, publisher_fallback=args.publisher_licence_fallback, accept=accept)
            lic_cache[key] = lic
        entry = {k: src[k] for k in ("title", "publisher", "landing_url", "download_url", "attribution")}
        summary, read_from = _licence_summary(lic)
        entry["licence"] = {"summary": summary, "read_from": read_from, "checked_at": lic.get("checked_at"),
                            "accepted": bool(lic["accepted"]), "basis": lic.get("basis"), "detail": lic}
        entry["included"] = bool(lic["accepted"])
        if not entry["included"]:
            pub = (lic.get("publisher_catalogue") or {}).get("licence_title")
            entry["skip_reason"] = (f"licence read as '{summary}' at {read_from}, not CC BY 4.0"
                                    + (f"; publisher catalogue reads '{pub}'" if pub else "")
                                    + "; skipped (fail closed)")
        path = cache / src["file"]
        if entry["included"]:
            if args.offline:
                if not path.exists():
                    raise SystemExit(f"--offline: {path} missing")
            elif args.refresh or not path.exists():
                fetch_log[key] = {**download(src["download_url"], path), "retrieved_at": _now()}
            fetch_log.setdefault(key, {"retrieved_at": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
                                       .replace(microsecond=0).isoformat(), "http_last_modified": None,
                                       "note": "retrieved_at taken from cache file mtime"})
            entry["retrieved_at"] = fetch_log[key]["retrieved_at"]
            entry["sha256"] = sha256_file(path)
            entry["bytes"] = path.stat().st_size
        else:
            entry["retrieved_at"] = None
        res_mod = (lic.get("primary") or {}).get("resources_last_modified", {}).get(src["download_url"])
        pub_dates = (lic.get("publisher_catalogue") or {}).get("resource_dates")
        entry["currency"] = {"reference_date": src["reference_date"],
                             "last_updated": res_mod or (lic.get("primary") or {}).get("metadata_modified")
                             or (fetch_log.get(key) or {}).get("http_last_modified"),
                             "http_last_modified": (fetch_log.get(key) or {}).get("http_last_modified"),
                             **({"publisher_catalogue_dates": pub_dates} if pub_dates else {})}
        srcs[key] = entry

    if not args.offline:
        lic_cache_path.write_text(json.dumps(lic_cache, indent=2, default=str))
        fetch_cache_path.write_text(json.dumps(fetch_log, indent=2))

    rows: list[dict] = []
    pop_ok = all(srcs[k]["included"] for k in POPULATION_SOURCES)
    if pop_ok:
        census = read_census_g01(cache / SOURCES["census_g01_sal"]["file"])
        sal_pts, gstats = read_sal_points(cache / SOURCES["asgs_sal_2021"]["file"])
        pop_rows, pstats = build_population(census, sal_pts)
        rows += pop_rows
        srcs["census_g01_sal"]["rows"] = {"in": pstats["census_rows"], "out": len(pop_rows), **pstats}
        srcs["census_g01_sal"]["transformation"] = (
            "Tot_P_P per SAL joined on SAL_CODE_2021 (DataPack 'SAL' prefix stripped) to ASGS SAL_2021 features; "
            "SALs with 0 persons dropped; SAL codes with no ASGS geometry (e.g. migratory/no usual address) dropped.")
        srcs["asgs_sal_2021"]["rows"] = {"in": gstats["features"], "out": len(pop_rows), **gstats}
        srcs["asgs_sal_2021"]["transformation"] = (
            "APPROXIMATION: one point per SAL at the centre of its bounding box (minx..maxx, miny..maxy), read from "
            "the GPKG geometry-header envelope or, where the blob has none (this file), the GPKG R-tree spatial "
            "index. Not a true centroid; for irregular or multi-part SALs the point can lie outside the polygon. "
            f"CRS {gstats['crs']} (GDA2020 geographic) used directly as lat/lon. name = SAL_NAME_2021.")
    else:
        for k in POPULATION_SOURCES:
            srcs[k]["rows"] = {"out": 0, "note": "population layer not built: a required source was skipped"}

    parsers = {
        "emergency_facilities": (lambda p: parse_emf_csv(p),
                                 ("CLASS mapped: POLICING FACILITY->police_station, AMBULANCE STATION->ambulance_station, "
                                 "METRO FIRE FACILITY and RURAL/COUNTRY FIRE SERVICE FACILITY->fire_station, "
                                 "SES FACILITY->ses_unit, OTHER EMERGENCY MANAGEMENT FACILITY->emergency_facility; "
                                 "non-operational dropped; FACILITY_LAT/FACILITY_LONG used; critical=false; "
                                 "addresses not carried.")),
        "fuel_terminals": (lambda p: parse_lft_geojson(p),
                           ("Operational terminals only; Point coordinates used (any polygon -> mean of its "
                           "vertices); kind fuel_terminal; critical=true; operator/owner/address not carried.")),
        "airports": (lambda p: parse_shapefile_zip(p, "airport"),
                     "Shapefile points inverse-projected from Web Mercator to WGS84 lat/lon; kind airport; critical=true."),
        "seaports": (lambda p: parse_shapefile_zip(p, "seaport"),
                     "Shapefile points inverse-projected from Web Mercator to WGS84 lat/lon; kind seaport; critical=true."),
    }
    for key, (fn, note) in parsers.items():
        if not srcs[key]["included"]:
            srcs[key]["rows"] = {"in": 0, "out": 0}
            continue
        got, st = fn(cache / SOURCES[key]["file"])
        rows += got
        srcs[key]["rows"] = {"out": len(got), **st}
        srcs[key]["transformation"] = note

    bad = [r for r in rows if not in_australia_bbox(r)]
    rows = [r for r in rows if in_australia_bbox(r)]
    rows.sort(key=lambda r: (r["kind"], r["name"], r["lat"], r["lon"]))
    out_path = write_csv(rows, out_dir)

    by_kind: dict[str, int] = {}
    for r in rows:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    manifest = {
        "built_at": _now(),
        "builder": "tools/emergency_alerts/build_exposure_ref.py",
        "mode": "offline" if args.offline else "online",
        "output": {"file": out_path.name, "bytes": out_path.stat().st_size, "sha256": sha256_file(out_path),
                   "rows": len(rows), "columns": HEADER, "rows_by_kind": dict(sorted(by_kind.items())),
                   "population_sum": sum(r["value"] for r in rows if r["kind"] == "population"),
                   "critical_rows": sum(1 for r in rows if r["critical"]),
                   "dropped_outside_australia_bbox": len(bad),
                   "coordinate_note": "lat/lon decimal degrees, 5 dp; GDA2020/GDA94/WGS84 treated as equivalent "
                                      "(<2 m difference, below the precision of these points)."},
        "sources": srcs,
    }
    (out_dir / "exposure_ref.manifest.json").write_text(json.dumps(manifest, indent=2, default=str) + "\n",
                                                        encoding="utf-8")
    write_attribution(manifest, out_dir)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cache-dir", default=str(DEFAULT_CACHE))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    ap.add_argument("--offline", action="store_true", help="use cached downloads and cached licence reads only")
    ap.add_argument("--refresh", action="store_true", help="re-download files even if cached")
    ap.add_argument("--publisher-licence-fallback", action="store_true",
                    help="accept a GA eCat licence that reads plain CC BY 4.0 when data.gov.au reads 'notspecified'")
    ap.add_argument("--accept-licence", action="append", metavar="SOURCE_KEY",
                    help=f"operator override, recorded in the manifest (keys: {', '.join(SOURCES)})")
    args = ap.parse_args(argv)
    m = build(args)
    o = m["output"]
    print(f"wrote {o['file']} ({o['bytes']} bytes, {o['rows']} rows); population sum {o['population_sum']}")
    print("rows by kind:", json.dumps(o["rows_by_kind"]))
    for k, s in m["sources"].items():
        print(f"  {k}: {'included' if s['included'] else 'SKIPPED'}; licence '{s['licence']['summary']}'"
              f" [{s['licence']['basis'] or 'not accepted'}]; rows out {s.get('rows', {}).get('out')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
