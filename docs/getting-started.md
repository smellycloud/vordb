# Getting started: setup, connect, space and time

Run the snippets on this page in one Python session from the workspace root with
the Core + Compute stack running. They install the client, configure endpoints
and credentials, connect to ArcadeDB, build space and time anchors, save a
`Data` record, read it back, and query the Iceberg metadata tables.

## Where it fits

You are here: **`Vordb.connect`** → build space and time → save a `Data` record
→ read it back or query metadata. See the [package map](overview.md#package-map)
and [architecture](architecture.md) for the full pipeline.

```mermaid
flowchart LR
    accTitle: Getting started path
    accDescr: Start the Core and Compute stack, configure settings and netrc credentials, connect to ArcadeDB, build space and time anchors, construct and save a Data record, read it back, and query Iceberg metadata.
    Stack["Start Core + Compute"] -->|config.toml| Settings["Settings and login"]
    Settings -->|netrc| Here["You are here: Vordb.connect"]
    Here -->|Point, Polity, Priogrid, H3, Time| Record["Build a Data record"]
    Record -->|save| Graph[(ArcadeDB)]
    Graph -->|GraphReader.by_identity| Read["Read back the record"]
    Here -->|MetadataIndex or MetadataRetriever| Iceberg[(Iceberg metadata)]
```

## 1. Install and start the stack

```bash
python -m pip install -e "./vordb"
./vordb-setup/start.sh spark
```

`start.sh spark` starts the Core + Compute services: ArcadeDB for the graph,
RustFS for objects, and Spark Connect for Iceberg metadata. The first start
creates `vordb-setup/.env` with local credentials. Keep that file private.

Print the installed version and effective settings:

```python
from vordb import Settings, __version__

settings = Settings.load()
print(__version__)
print(settings)
```

Example output when the defaults are unchanged:

```text
0.1.0
Settings(url='http://127.0.0.1:2480', database='vordb', spark_connect='sc://127.0.0.1:15002', catalog='vordb', s3_endpoint='http://127.0.0.1:9000', bucket='vordb')
```

## 2. Settings and login

Settings are non-secret and live in `~/vordb/config.toml`. Print them with:

```bash
vordb config
```

Change one value by naming it:

```bash
vordb url http://127.0.0.1:2480
vordb database vordb
vordb spark sc://127.0.0.1:15002
vordb catalog vordb
vordb s3 http://127.0.0.1:9000
vordb bucket vordb
```

Credentials are separate. `vordb login` writes one `~/.netrc` entry keyed by
the ArcadeDB `host:port`:

```bash
vordb login you@example.com
```

The password is prompted and the file is written with mode `0600`; nothing is
read from environment variables. Use `--host` when the login belongs to a
different endpoint than the configured one:

```bash
vordb login you@example.com --host 127.0.0.1:2480
```

## 3. Connect

`connect()` reads the settings and the matching `~/.netrc` entry. It returns a
`Vordb` object with `reader`, `writer`, `query`, `save`, `save_many`,
`ensure_schema` and the Iceberg `index`.

If no credential is stored yet, the snippet prints the command to run and
leaves `vordb` as `None`; the later graph snippets check that flag.

```python
from vordb import AuthenticationError, connect

try:
    vordb = connect()
except AuthenticationError as error:
    vordb = None
    print(f"Not connected: {error}")
else:
    print(f"Connected to {settings.url} / {settings.database}")
```

Example output after login:

```text
Connected to http://127.0.0.1:2480 / vordb
```

Ensure the schema exists before the first write:

```python
if vordb is None:
    print("Skipped: run `vordb login you@example.com`, then rerun this snippet.")
else:
    print(f"{vordb.ensure_schema()} schema statements applied")
```

The count is the number of statements that changed the schema; a subsequent
run reports `0 schema statements applied`.

## 4. Spatial classes

`Point`, `Priogrid` and `H3` are arithmetic. No lookup and no network call is
needed to build one:

- `Point(lat, lon)` keeps a coordinate pair rounded to six decimals.
- `Priogrid.at(lat, lon)` returns the 0.5-degree PRIO-GRID cell.
- `H3.at(lat, lon, resolution)` returns the H3 cell at resolutions 0-6.

Each entity exposes `identity()` (the natural key), `denormalized()` (the
scalars copied onto `Data`), `centroid()` and `geometry()`.

```python
from vordb import H3, Point, Priogrid

lat, lon = 48.8566, 2.3522
point = Point(lat, lon)
priogrid = Priogrid.at(lat, lon)
h3_cell = H3.at(lat, lon, 4)

print(repr(point))
print(repr(priogrid))
print(repr(h3_cell))
print(priogrid.bounds, len(priogrid.neighbours()), h3_cell.resolution)
```

Example output:

```text
Point(lat=48.8566, lon=2.3522)
Priogrid(gid=199805)
H3(h3_index=595032912445833215)
(48.5, 2.0, 49.0, 2.5) 8 4
```

### Polity

`Polity` is keyed by Natural Earth's `adm0_a3`. It can also be initialised from
any identifier you already have:

```python
from vordb import Polity

france = Polity(iso_a3="FRA")
print(france.adm0_a3, france.iso_a2, france.iso_a3, france.un_m49)

norway = Polity(un_m49=578)
print(norway.adm0_a3, norway.iso_a2, norway.iso_a3, norway.un_m49)
```

Example output when the metadata tables are built:

```text
FRA FR FRA 250
NOR NO NOR 578
```

The non-`adm0_a3` forms resolve through the Iceberg metadata index. `-99`,
`-099` and malformed codes are rejected. When a dependency shares a sovereign's
ISO code, the sovereign wins; a genuine ambiguity raises with the candidate
codes.

### Moving between levels

`polity.priogrids` and `polity.h3(resolution)` yield every cell assigned to the
polity, including border cells it shares with another polity. Both directions
read the Iceberg tables in keyset pages, so a large polity does not load every
cell at once.

The reverse property, `cell.polity`, returns the **dominant** polity of one
cell because a single cell can overlap several polities.

```python
from itertools import islice

first_priogrids = list(islice(france.priogrids, 5))
first_h3 = list(islice(france.h3(4), 5))

print(first_priogrids)
print(first_h3)
print(priogrid.polity, h3_cell.polity)
```

Example output:

```text
[Priogrid(gid=99111), Priogrid(gid=99112), Priogrid(gid=99831), Priogrid(gid=99832), Priogrid(gid=111331)]
[H3(h3_index=594901804274155519), H3(h3_index=594902044792324095), H3(h3_index=594902053382258687), H3(h3_index=594902061972193279), H3(h3_index=594902070562127871)]
Polity(adm0_a3='FRA') Polity(adm0_a3='FRA')
```

## 5. Temporal class

`Time` normalizes a datetime, a year/month/day, an ISO week, or a precomputed
id into one anchor. It creates no vertex. Its values are denormalized onto
`Data`.

Ids count from 1980: `month_id` is `(year - 1980) * 12 + month`, `day_id`
counts days from 1980-01-01, and `week_id` counts ISO weeks from the first ISO
week of 1980.

```python
from datetime import UTC, datetime

from vordb import Time

day = Time(datetime(2024, 3, 15, 12, 0, tzinfo=UTC))
month = Time(year=2024, month=3)
week = Time(week=(2024, 11))
year = Time(year=2024)

print(day, month, week, year, sep="\n")
print(
    {
        "day": day.to_properties(),
        "month_id": month.month_id,
        "week_id": week.week_id,
        "year_precision": year.precision,
    }
)
```

Example output:

```text
Time(precision=day, year=2024, month=3, day=15)
Time(precision=month, year=2024, month=3, day=None)
Time(precision=week, year=2024, month=3, day=None)
Time(precision=year, year=2024, month=None, day=None)
{'day': {'precision': 'day', 'month': 3, 'month_id': 531, 'iso_week': 11, 'iso_week_year': 2024, 'week_id': 2307, 'day': 15, 'day_id': 16146, 'year_id': 2024}, 'month_id': 531, 'week_id': 2307, 'year_precision': 'year'}
```

## 6. Put space and time on a `Data` record

`Data` is one source row. `Numeric`, `Text` and `ImageData` hold one value;
subclass `Data` for a multi-column record.

- `dataset` names the identity namespace; declare it on the class or pass
  `Provenance(dataset=...)`.
- `space` and `time` are optional; at least one data value is required.
- `identity_key` locates an existing vertex; `hash_value` fingerprints the
  content so an unchanged row is skipped.
- `stamps` holds the denormalized scalars that make filtering cheap:
  coordinates, PRIO-GRID id and all seven H3 ids.

```python
from vordb import Numeric, Provenance

record = Numeric(
    value=12.5,
    space=point,
    time=Time(year=2024, month=3),
    provenance=Provenance(dataset="vordb_tutorial", source="getting-started"),
)

print(record.identity_key)
print(record.hash_value)
print(record.stamps)
print(
    record.to_properties()["source"],
    record.to_properties()["dataset"],
    record.to_properties()["value"],
)
```

Example output (the hash is stable because provenance is outside the content
hash):

```text
{"dataset":"vordb_tutorial","key":{"space":{"lat":48.8566,"lon":2.3522},"time":{"month_id":531,"precision":"month","year":2024}}}
d39cb495bc38e6f527b0854f15e8b8994b446fdcec5702bc433310a3c0cb4d04
{'lat': 48.8566, 'lon': 2.3522, 'priogrid_gid': 199805, 'h3_r00': 576918149140578303, 'h3_r01': 581522903837704191, 'h3_r02': 586025953709260799, 'h3_r03': 590529347178201087, 'h3_r04': 595032912445833215, 'h3_r05': 599536505630752767, 'h3_r06': 604040104855470079}
getting-started vordb_tutorial 12.5
```

## 7. Save and read

`Vordb.save(record)` returns `inserted`, `updated` or `skipped`. A known
`identity_key` with the same `hash_value` is skipped; a changed one is updated
in place.

The writer links the record to its `Point` or `Polity` with a `where` edge,
and the point to its PRIO-GRID and H3 cells with `located_in`.

This snippet is skipped when no credential is stored.

```python
if vordb is None:
    print("Skipped: run `vordb login you@example.com`, then rerun this snippet.")
else:
    action = vordb.save(record)
    stored = vordb.reader.by_identity(record.identity_key)
    print(action)
    print(stored["dataset"], stored["value"], stored["lat"], stored["lon"])
```

Example output on the first save, then on a repeat save with the same record:

```text
inserted
vordb_tutorial 12.5 48.8566 2.3522
```

```text
skipped
vordb_tutorial 12.5 48.8566 2.3522
```

## 8. Metadata tables

The spatial lookups read these Iceberg tables under the `metadata` namespace:

- `polities` — one row per polity, with ISO, M49, region and geometry columns;
- `un_m49` — the UN Statistics Division code table;
- `polity_priogrid` — every polity-to-PRIO-GRID overlap with `share` and
  `is_dominant`;
- `polity_h3_r00` … `polity_h3_r06` — every polity-to-H3 overlap per
  resolution.

Build them with the CLI:

```bash
vordb metadata download
vordb metadata upload ~/vordb/naturalearth/ne_10m_admin_0_countries --key naturalearth/ne_10m_admin_0_countries
vordb metadata build polities --manifest ~/vordb/naturalearth/provenance.json --source s3a://vordb/naturalearth/ne_10m_admin_0_countries/ne_10m_admin_0_countries.shp
vordb metadata build priogrid
vordb metadata build h3 --resolution 0..6

vordb metadata download-m49
vordb metadata build m49
```

To pre-populate the graph's spatial vertices from those tables:

```bash
vordb graph ingest polities
vordb graph ingest priogrid
vordb graph ingest h3 --resolution 0..6
vordb graph ingest all --resolution 0..6
```

`graph ingest h3` stores `h3_index` and `resolution` for the full domain;
centroid and boundary arrive when a `Data` record touches the cell. `priogrid`
and `h3` also add one `Polity -[:located_in]-> cell` edge per cell, using the
`is_dominant` row; it carries `share`, `is_dominant`, `overlap_area_km2` and
`resolution`. Ingest polities first: grid ingest fails with the command to run
when no `Polity` vertices or no source Iceberg table exists. Iceberg keeps every
overlap for share analysis.

The same metadata is available as lazy DataFrames:

```python
from vordb import MetadataRetriever, Time

md = MetadataRetriever()
print(md.priogrid_polity_assignments(Time(year=2024, month=1), Time(year=2024, month=12)).columns)
print(md.h3_polity_assignments(4, Time(year=2024), Time(year=2024)).columns)
print(md.polity_neighbours("NOR").limit(3).collect())
```

The panel key is the `Time` id for the precision used (`year_id`, `month_id`,
`week_id` or `day_id`). Assignment panels include the full spatial domain by
default, attach only the dominant polity, and add `dominance_score`. H3 r06
panels are very large; they stay lazy. See the
[metadata retriever walkthrough](metadata-retrievers.md) for complete examples.

`MetadataIndex` is the Python reader for single-object lookups.
`default_index()` returns the process-wide one used by `Polity(iso_a3=...)`.

```python
from vordb import default_index

index = default_index()
usa = index.polity(iso_a3="USA")
print(usa.adm0_a3, usa.name, usa.un_m49)

count = 0
for _i in usa.h3(6):
    count += 1
print(count)
```

Example output:

```text
USA United States of America 840
257833
```

## 9. Close

Call `close()` when you are done, or use `with connect() as vordb:`.

```python
if vordb is not None:
    vordb.close()

print("Walkthrough complete.")
```

## Next

- [Query metadata and time panels](metadata-retrievers.md) for the
  `MetadataRetriever` walkthrough.
- [Space reference](reference/space.md), [Time reference](reference/time.md) and
  [Data reference](reference/data.md) for every constructor and contract.
- [Runtime reference](reference/runtime.md) for `Vordb` and `ContextClosable`.
