"""Offline tests for tools/emergency_alerts/build_exposure_ref.py using tiny synthetic fixtures."""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import sqlite3
import struct
import zipfile
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "build_exposure_ref", Path(__file__).resolve().parents[1] / "tools" / "emergency_alerts" / "build_exposure_ref.py")
ber = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ber)


# ---------------------------------------------------------------- fixtures

def gpkg_blob(env: tuple[float, float, float, float] | None, little: bool = True, srs: int = 7844) -> bytes:
    """GPKG header (+ optional xy envelope) followed by a dummy WKB body."""
    end = "<" if little else ">"
    flags = (1 if little else 0) | ((1 if env else 0) << 1)
    head = b"GP" + bytes([0, flags]) + struct.pack(end + "i", srs)
    return head + (struct.pack(end + "4d", *env) if env else b"") + b"\x01\x06\x00\x00\x00\x00\x00\x00\x00"


def make_gpkg(path: Path, feats: list[tuple[int, str, str, tuple | None, bool]], srs_org_id: int = 7844) -> None:
    """feats: (fid, code, name, envelope, envelope_in_header). Envelopes not in the header go in the R-tree."""
    con = sqlite3.connect(path)
    con.executescript(
        "CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT, srs_id INTEGER PRIMARY KEY, organization TEXT,"
        " organization_coordsys_id INTEGER, definition TEXT, description TEXT);"
        "CREATE TABLE gpkg_geometry_columns (table_name TEXT, column_name TEXT, geometry_type_name TEXT,"
        " srs_id INTEGER, z INTEGER, m INTEGER);"
        'CREATE TABLE "SAL_2021_AUST_GDA2020" (id INTEGER PRIMARY KEY, geom BLOB, SAL_CODE_2021 TEXT,'
        " SAL_NAME_2021 TEXT);"
        'CREATE VIRTUAL TABLE "rtree_SAL_2021_AUST_GDA2020_geom" USING rtree(id, minx, maxx, miny, maxy);')
    con.execute("INSERT INTO gpkg_spatial_ref_sys VALUES ('GDA2020', 7844, 'EPSG', ?, '', '')", (srs_org_id,))
    con.execute("INSERT INTO gpkg_geometry_columns VALUES ('SAL_2021_AUST_GDA2020', 'geom', 'MULTIPOLYGON', 7844, 0, 0)")
    for fid, code, name, env, in_header in feats:
        blob = None if env is None else gpkg_blob(env if in_header else None)
        con.execute('INSERT INTO "SAL_2021_AUST_GDA2020" VALUES (?, ?, ?, ?)', (fid, blob, code, name))
        if env is not None and not in_header:
            con.execute('INSERT INTO "rtree_SAL_2021_AUST_GDA2020_geom" VALUES (?, ?, ?, ?, ?)', (fid, *env))
    con.commit()
    con.close()


def make_census_zip(path: Path, rows: list[tuple[str, int]]) -> None:
    body = "SAL_CODE_2021,Tot_P_M,Tot_P_F,Tot_P_P\n" + "".join(f"{c},0,0,{p}\n" for c, p in rows)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("2021 Census GCP Suburbs and Localities for AUS/2021Census_G01_AUST_SAL.csv", body)
        z.writestr("2021 Census GCP Suburbs and Localities for AUS/2021Census_G02_AUST_SAL.csv", "x\n")


def make_point_shapefile_zip(path: Path, pts: list[tuple[float, float] | None], names: list[str], prj: str) -> None:
    recs = b""
    for i, p in enumerate(pts, 1):
        content = struct.pack("<i2d", 1, *p) if p else struct.pack("<i", 0)
        recs += struct.pack(">2i", i, len(content) // 2) + content
    shp = struct.pack(">7i", 9994, 0, 0, 0, 0, 0, (100 + len(recs)) // 2) + struct.pack("<2i", 1000, 1)
    shp += struct.pack("<8d", 0, 0, 0, 0, 0, 0, 0, 0) + recs
    flds = [("state", 3), ("name", 40)]
    rlen = 1 + sum(n for _, n in flds)
    hlen = 32 + 32 * len(flds) + 1
    dbf = struct.pack("<B3BIHH20x", 3, 26, 1, 1, len(names), hlen, rlen)
    for fname, ln in flds:
        dbf += fname.encode().ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([ln, 0]) + b"\0" * 14
    dbf += b"\r"
    for n in names:
        dbf += b" " + b"NSW".ljust(3) + n.encode().ljust(40)
    dbf += b"\x1a"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("X.shp", shp)
        z.writestr("X.dbf", dbf)
        z.writestr("X.prj", prj)


MERC_PRJ = 'PROJCS["WGS_1984_Web_Mercator_Auxiliary_Sphere",GEOGCS["GCS_WGS_1984"],PROJECTION["Mercator_Auxiliary_Sphere"]]'


# ---------------------------------------------------------------- GPKG envelope

def test_envelope_little_and_big_endian():
    env = (150.0, 151.0, -34.0, -33.0)
    assert ber.parse_gpkg_envelope(gpkg_blob(env, little=True)) == env
    assert ber.parse_gpkg_envelope(gpkg_blob(env, little=False)) == env


def test_envelope_absent_and_xyz():
    assert ber.parse_gpkg_envelope(gpkg_blob(None)) is None
    head = b"GP" + bytes([0, 1 | (2 << 1)]) + struct.pack("<i", 7844) + struct.pack("<6d", 1, 2, 3, 4, 5, 6)
    assert ber.parse_gpkg_envelope(head) == (1, 2, 3, 4)
    with pytest.raises(ValueError):
        ber.parse_gpkg_envelope(b"XX" + head[2:])


def test_read_sal_points_header_rtree_and_null(tmp_path):
    p = tmp_path / "t.gpkg"
    make_gpkg(p, [(1, "10001", "Alpha", (150.0, 152.0, -34.0, -32.0), True),
                  (2, "10002", "Beta (NSW)", (140.0, 141.0, -20.0, -10.0), False),
                  (3, "19499", "No usual address", None, False)])
    pts, st = ber.read_sal_points(p)
    assert pts["10001"] == (-33.0, 151.0, "Alpha")
    assert pts["10002"] == (-15.0, 140.5, "Beta (NSW)")
    assert "19499" not in pts
    assert st["from_header_envelope"] == 1 and st["from_rtree"] == 1 and st["no_geometry"] == 1


def test_read_sal_points_rejects_projected_crs(tmp_path):
    p = tmp_path / "t.gpkg"
    make_gpkg(p, [(1, "10001", "A", (0, 1, 0, 1), True)], srs_org_id=3577)
    with pytest.raises(ValueError):
        ber.read_sal_points(p)


# ---------------------------------------------------------------- Census + join

def test_census_join_drops_zero_and_unmatched(tmp_path):
    z = tmp_path / "c.zip"
    make_census_zip(z, [("SAL10001", 120), ("SAL10002", 0), ("SAL19499", 7)])
    census = ber.read_census_g01(z)
    assert census == {"10001": 120, "10002": 0, "19499": 7}
    rows, st = ber.build_population(census, {"10001": (-33.0, 151.0, "Alpha"), "10002": (-15.0, 140.5, "Beta")})
    assert rows == [{"lat": -33.0, "lon": 151.0, "kind": "population", "value": 120, "name": "Alpha",
                     "critical": False}]
    assert st["dropped_zero_persons"] == 1 and st["dropped_no_sal_geometry"] == 1
    assert st["persons_without_geometry"] == 7


# ---------------------------------------------------------------- GA sources

def test_parse_emf_csv(tmp_path):
    p = tmp_path / "emf.csv"
    with open(p, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["CLASS", "FACILITY_NAME", "FACILITY_OPERATIONALSTATUS", "FACILITY_ADDRESS", "FACILITY_LAT",
                    "FACILITY_LONG"])
        w.writerow(["POLICING FACILITY", "A POLICE STATION", "OPERATIONAL", "1 X ST", "-37.8", "145.0"])
        w.writerow(["RURAL/COUNTRY FIRE SERVICE FACILITY", "B RFS", "OPERATIONAL", "", "-33.1", "150.1"])
        w.writerow(["METRO FIRE FACILITY", "C FIRE", "OPERATIONAL", "", "-33.2", "151.1"])
        w.writerow(["SES FACILITY", "D SES", "OPERATIONAL", "", "-27.5", "153.0"])
        w.writerow(["AMBULANCE STATION", "E AMB", "NON-OPERATIONAL", "", "-27.5", "153.0"])
        w.writerow(["MYSTERY", "F", "OPERATIONAL", "", "-27.5", "153.0"])
    rows, st = ber.parse_emf_csv(p)
    assert [r["kind"] for r in rows] == ["police_station", "fire_station", "fire_station", "ses_unit"]
    assert all(r["critical"] is False and r["value"] == 1 for r in rows)
    assert "address" not in json.dumps(rows).lower()
    assert st == {"rows_in": 6, "non_operational": 1, "unknown_class": 1, "no_coords": 0}


def test_parse_lft_geojson_point_and_polygon(tmp_path):
    p = tmp_path / "lft.geojson"
    p.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"geometry": {"type": "Point", "coordinates": [151.2, -33.9]},
         "properties": {"NAME": "Pt", "OPERATIONALSTATUS": "Operational"}},
        {"geometry": {"type": "Polygon", "coordinates": [[[150, -34], [152, -34], [152, -32], [150, -32]]]},
         "properties": {"NAME": "Poly", "OPERATIONALSTATUS": "Operational"}},
        {"geometry": {"type": "Point", "coordinates": [140, -30]},
         "properties": {"NAME": "Old", "OPERATIONALSTATUS": "Decommissioned"}}]}))
    rows, st = ber.parse_lft_geojson(p)
    assert [(r["name"], r["lat"], r["lon"]) for r in rows] == [("Pt", -33.9, 151.2), ("Poly", -33.0, 151.0)]
    assert all(r["kind"] == "fuel_terminal" and r["critical"] for r in rows)
    assert st["dropped_not_operational_or_no_geometry"] == 1 and st["non_point_geometries_averaged"] == 1


# ---------------------------------------------------------------- shapefile

def test_mercator_inverse():
    lon, lat = ber.mercator_to_lonlat(16832200.0, -4024000.0)
    assert abs(lon - 151.207) < 0.01 and abs(lat - -33.95) < 0.05


def test_parse_shapefile_zip_mercator(tmp_path):
    p = tmp_path / "a.zip"
    make_point_shapefile_zip(p, [(16832200.0, -4024000.0), None], ["Sydney Airport", "Null"], MERC_PRJ)
    rows, st = ber.parse_shapefile_zip(p, "airport")
    assert len(rows) == 1 and rows[0]["name"] == "Sydney Airport" and rows[0]["kind"] == "airport"
    assert rows[0]["critical"] is True and abs(rows[0]["lat"] + 33.95) < 0.05
    assert st["dropped_null"] == 1


def test_parse_shapefile_zip_geographic(tmp_path):
    p = tmp_path / "s.zip"
    make_point_shapefile_zip(p, [(115.75, -32.05)], ["Fremantle Port"], 'GEOGCS["GCS_GDA_1994"]')
    rows, _ = ber.parse_shapefile_zip(p, "seaport")
    assert (rows[0]["lat"], rows[0]["lon"]) == (-32.05, 115.75)


# ---------------------------------------------------------------- end to end (offline)

def test_build_offline_skips_unlicensed_and_writes_outputs(tmp_path):
    cache, out = tmp_path / "cache", tmp_path / "out"
    cache.mkdir()
    S = ber.SOURCES
    make_census_zip(cache / S["census_g01_sal"]["file"], [("SAL10001", 100), ("SAL10002", 0)])
    make_gpkg(cache / S["asgs_sal_2021"]["file"], [(1, "10001", "Alpha", (150.0, 152.0, -34.0, -32.0), False)])
    make_point_shapefile_zip(cache / S["airports"]["file"], [(16832200.0, -4024000.0)], ["Sydney Airport"], MERC_PRJ)
    make_point_shapefile_zip(cache / S["seaports"]["file"], [(115.75, -32.05)], ["Fremantle Port"], 'GEOGCS["X"]')
    ok = {"checked_at": "2026-12-09T00:00:00+00:00",
          "primary": {"ok": True, "licence_title": "Creative Commons Attribution 4.0 International", "read_from": "t"}}
    no = {"checked_at": "2026-12-09T00:00:00+00:00",
          "primary": {"ok": False, "licence_title": "notspecified", "read_from": "t"},
          "publisher_catalogue": {"plain_cc_by_4": False, "licence_title": "CC BY 4.0 plus other terms"}}
    lic = {k: (no if k in ("emergency_facilities", "fuel_terminals") else ok) for k in S}
    (cache / "licence_checks.json").write_text(json.dumps(lic))
    args = argparse.Namespace(cache_dir=str(cache), out_dir=str(out), offline=True, refresh=False,
                              publisher_licence_fallback=True, accept_licence=None)
    m = ber.build(args)
    assert m["output"]["rows_by_kind"] == {"airport": 1, "population": 1, "seaport": 1}
    assert m["output"]["population_sum"] == 100
    assert not m["sources"]["fuel_terminals"]["included"] and "skip_reason" in m["sources"]["fuel_terminals"]
    assert len(m["sources"]["airports"]["sha256"]) == 64
    with open(out / "exposure_ref.csv", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == ber.HEADER
    assert {r["kind"]: r["critical"] for r in rows} == {"airport": "true", "population": "false", "seaport": "true"}
    att = (out / "ATTRIBUTION.md").read_text()
    assert "Not included" in att and "Key Freight Route Airports" in att
