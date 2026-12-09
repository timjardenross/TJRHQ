# Exposure reference data: attribution

`exposure_ref.csv` is derived from the sources below (built 2026-12-08T20:52:54+00:00 by `tools/emergency_alerts/build_exposure_ref.py`). Changes were made: records were filtered, joined, reduced to one point each and re-classified (see `exposure_ref.manifest.json`).

## Census of Population and Housing 2021, General Community Profile DataPack, Suburbs and Localities (SAL) for Australia, short header (table G01)

- Based on Australian Bureau of Statistics, Census of Population and Housing 2021, General Community Profile DataPack (Suburbs and Localities), table G01, licensed under CC BY 4.0.
- Publisher: Australian Bureau of Statistics. Source: https://www.abs.gov.au/census/find-census-data/datapacks
- Licence: Creative Commons Attribution 4.0 International (page reads: 'All material presented on this website is provided under a Creative Commons Attribution 4.0 International licence', excluding listed third-party/branding items) (read from https://www.abs.gov.au/website-privacy-copyright-and-disclaimer, 2026-12-08T20:51:43+00:00). https://creativecommons.org/licenses/by/4.0/
- Currency: 2021-08-10 (Census night); values are ABS-perturbed counts; publisher last updated not stated; retrieved 2026-12-08T20:50:02+00:00.

## ASGS Edition 3 (2021-2025) Non ABS Structures boundaries, GeoPackage (layer SAL_2021_AUST_GDA2020)

- Based on Australian Bureau of Statistics, Australian Statistical Geography Standard (ASGS) Edition 3, Suburbs and Localities 2021 boundaries, licensed under CC BY 4.0.
- Publisher: Australian Bureau of Statistics. Source: https://data.gov.au/data/dataset/asgs-edition-3-2021-boundaries
- Licence: Creative Commons Attribution 4.0 International (read from https://data.gov.au/data/api/3/action/package_show?id=asgs-edition-3-2021-boundaries, 2026-12-08T20:51:44+00:00). https://creativecommons.org/licenses/by/4.0/
- Currency: ASGS Edition 3, SAL 2021 boundaries (GDA2020); publisher last updated 2026-08-17T03:51:15.678541; retrieved 2026-12-08T20:50:28+00:00.

## Liquid Fuel Terminals

- © Commonwealth of Australia (Geoscience Australia) 2023. Liquid Fuel Terminals, licensed under CC BY 4.0.
- Publisher: Geoscience Australia. Source: https://data.gov.au/data/dataset/liquid-fuel-terminals
- Licence: Creative Commons Attribution 4.0 International Licence (read from https://ecat.ga.gov.au/geonetwork/srv/api/search/records/_search (eCatId:147636), 2026-12-08T20:51:47+00:00). https://creativecommons.org/licenses/by/4.0/
- Currency: GA eCat publication 2023-01-19; publisher last updated 2025-10-16T06:50:58.844987; retrieved 2026-12-08T20:47:40+00:00.

## Key Freight Route Airports

- © Commonwealth of Australia (Department of Infrastructure, Transport, Regional Development, Communications, Sport and the Arts). Key Freight Route Airports, licensed under CC BY 4.0.
- Publisher: Department of Infrastructure, Transport, Regional Development, Communications, Sport and the Arts. Source: https://data.gov.au/data/dataset/key-freight-route-airports
- Licence: Creative Commons Attribution 4.0 International (read from https://data.gov.au/data/api/3/action/package_show?id=key-freight-route-airports, 2026-12-08T20:51:47+00:00). https://creativecommons.org/licenses/by/4.0/
- Currency: shapefile metadata date 2022-02-03; publisher last updated 2022-02-10T00:00:00; retrieved 2026-12-08T20:50:30+00:00.

## Key Freight Route Seaports

- © Commonwealth of Australia (Department of Infrastructure, Transport, Regional Development, Communications, Sport and the Arts). Key Freight Route Seaports, licensed under CC BY 4.0.
- Publisher: Department of Infrastructure, Transport, Regional Development, Communications, Sport and the Arts. Source: https://data.gov.au/data/dataset/key-freight-route-seaports
- Licence: Creative Commons Attribution 4.0 International (read from https://data.gov.au/data/api/3/action/package_show?id=key-freight-route-seaports, 2026-12-08T20:51:47+00:00). https://creativecommons.org/licenses/by/4.0/
- Currency: shapefile metadata date 2022-02-03; publisher last updated 2022-02-10T00:00:00; retrieved 2026-12-08T20:50:30+00:00.

## Not included

- Emergency Management Facilities Database (Geoscience Australia): licence read as 'notspecified' at https://data.gov.au/data/api/3/action/package_show?id=emergency-management-facilities-database, not CC BY 4.0; publisher catalogue reads 'Creative Commons Attribution 4.0 International Licence - Incorporates or developed using G-NAF © Geoscape Australia licensed by the Commonwealth of Australia under the Open Geo-coded National Address File (G-NAF) End User Licence Agreement.'; skipped (fail closed)

Population points are bounding-box centres of ABS SAL 2021 polygons, not true centroids. Census counts are ABS-perturbed values.
