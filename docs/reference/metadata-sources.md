# `vordb.metadata.naturalearth` and `vordb.metadata.unm49`: source downloads

Both modules fetch one authoritative spatial-reference source through
`vordb.storage.download`, verify its SHA-256, unpack or parse it beside a
`provenance.json` manifest, and make the result loadable by metadata builders.
They are the provenance start of the metadata pipeline.

## Where it fits

You are here: provider URL → **download, checksum, unpack/parse** →
`provenance.json` + extracted shapefile or `un_m49.json` → [Metadata build](metadata-build.md)
→ Iceberg. See the [package overview](../overview.md#where-it-fits).

Callers: `metadata.commands.download`, `metadata.commands.download_m49`,
`MetadataBuilder.build_polities` (reads `Download`), `MetadataBuilder.build_un_m49`
(receives rows from `UnM49Download`), CLI `vordb metadata download`,
`vordb metadata download-m49`, `vordb metadata build`. Tests:
[`tests/test_metadata.py`](../../tests/test_metadata.py) and
[`tests/test_unm49.py`](../../tests/test_unm49.py).

## Try it

Offline with injected fetchers; no network. This builds the minimal ZIP and
HTML fixtures in memory/temp:

```python
import io
import json
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from vordb.metadata.naturalearth import NaturalEarthSource
from vordb.metadata.unm49 import COLUMNS, parse

with TemporaryDirectory() as tmp:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("ne_10m_admin_0_countries.shp", b"shape")
        bundle.writestr("ne_10m_admin_0_countries.VERSION.txt", "5.1.1\n")

    def fetch_ne(_url: str, path: Path) -> None:
        path.write_bytes(archive.getvalue())

    ne = NaturalEarthSource().download(Path(tmp) / "ne", fetch=fetch_ne)
    manifest = json.loads((Path(tmp) / "ne" / "provenance.json").read_text())
    print(ne.shapefile.read_bytes(), ne.version, manifest["product"], len(ne.checksum))

rows = []
for number in range(1, 201):
    cells = [f"cell-{number}-{index}" for index in range(len(COLUMNS))]
    cells[9] = f"{number:03d}"
    rows.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
html = '<table id="downloadTableEN">' + "".join(rows) + "</table>"
parsed = parse(html)
print(len(parsed), parsed[0]["m49_code"], sorted(parsed[0]) == sorted(COLUMNS))
```

Expected output:

```text
b'shape' 5.1.1 ne_10m_admin_0_countries 64
200 001 True
```

The natural-earth example writes only inside the temporary directory. The
UN M49 parser requires a table with id `downloadTableEN` holding 200-400 rows
of 15 cells with unique non-empty `m49_code` values; the synthetic rows satisfy
that shape but are not real data.

## Contract

### Natural Earth (`vordb.metadata.naturalearth`)

Constants: `SOURCE_URL` (NACIS CDN `ne_10m_admin_0_countries.zip`),
`SOURCE_VERSION = "5.1.1"`, `ARCHIVE_NAME =
"ne_10m_admin_0_countries.zip"`, `SHAPEFILE_NAME =
"ne_10m_admin_0_countries.shp"`, `Fetcher = Callable[[str, Path], None]`,
`checksum` (alias of `hashing.file_sha256`).

- `Download(directory, shapefile, checksum, version, url)` — frozen dataclass
  describing one verified download. `to_manifest()` returns a mapping with
  `source: "naturalearth"`, `product: "ne_10m_admin_0_countries"`, `version`,
  `url`, `sha256`, `shapefile`. `Download.load(manifest)` reads
  `provenance.json`; a missing/unreadable/incomplete file raises
  `ValidationError` naming the path or missing key, and reconstructs
  `directory = manifest.parent / Path(shapefile).stem`.
- `NaturalEarthSource(url=SOURCE_URL, version=SOURCE_VERSION,
  archive_name=ARCHIVE_NAME)` — frozen dataclass with `download(target, *,
  fetch=None) -> Download`. Creates `target`, fetches to `target/<archive_name>`
  (`fetch` defaults to `storage.download`), computes `checksum`, extracts the
  ZIP into `target/<archive stem>` after checking every member resolves inside
  the destination (path traversal raises `ValidationError`), requires
  `SHAPEFILE_NAME` (missing raises `ValidationError`) and, if a VERSION file
  exists in the extracted directory, requires its stripped text to equal
  `self.version` (`ValidationError` on mismatch). Writes `provenance.json` with
  `to_manifest()` JSON indentation 2 and trailing newline.
- Repeating `download` with the same target overwrites files and manifest
  deterministically; it always fetches (no cache check).

### UN M49 (`vordb.metadata.unm49`)

Constants: `SOURCE_URL`
(`https://unstats.un.org/unsd/methodology/m49/overview/`), `TABLE_ID =
"downloadTableEN"`, `HTML_NAME = "m49_overview.html"`, `ROWS_NAME =
"un_m49.json"`, `COLUMNS` (15-column tuple: global, region, subregion,
intermediate region codes/names, country name, `m49_code`, `iso_a2`, `iso_a3`,
`ldc`, `lldc`, `sids`), `Fetcher`, `checksum` alias.

- `UnM49Download(directory, html, checksum, url, rows)` — frozen dataclass.
  `to_manifest()` returns `source: "un_m49"`, `product: "m49_overview"`, `url`,
  `sha256`, `html`, `rows`, `count`. `rows_file` property returns
  `directory / ROWS_NAME`.
- `download(target, *, fetch=None) -> UnM49Download`: creates target, fetches
  HTML to `HTML_NAME` (default `storage.download`), parses it with `parse`,
  computes checksum, writes `un_m49.json` (indent 2, `ensure_ascii=False`,
  trailing newline) and `provenance.json`; returns the record. Parse failure
  raises `ValidationError` and leaves no parsed rows file? It writes after
  parse, so parse errors happen before writes.
- `load(manifest) -> UnM49Download`: reads `provenance.json` and the referenced
  rows JSON; unreadable/incomplete/not-list raises `ValidationError`.
- `parse(payload) -> list[dict[str, str]]`: HTMLParser over the table with id
  `downloadTableEN`. Skips a first row whose first cell lowercases to `"global
  code"`; requires every row to have exactly 15 cells (`ValidationError`),
  200-400 rows, non-empty unique `m49_code` values. Collapses whitespace in
  cell text (`" ".join("".join(...).split())`) and unescapes character refs.
  Returns rows in document order mapped by `COLUMNS`.

## What to avoid

- **Do not skip the manifest and build from an unrecorded file.** Builders take
  a `Download` loaded from `provenance.json` so `source_version` and
  `source_checksum` land in Iceberg; a missing manifest raises
  `ValidationError`.
- **Do not unpack archives without the member path check.** `NaturalEarthSource`
  rejects members escaping the destination; do not replace it with
  `ZipFile.extractall` directly.
- **Do not edit the downloaded HTML table or bump `SOURCE_VERSION` without a
  new checksum test.** Version mismatch raises `ValidationError`; provenance
  records exact archive checksum and URL.
- **Do not parse M49 with a CSV reader.** The UN page is server-rendered HTML
  with one table id `downloadTableEN`; `parse()` validates row count, cell count
  and unique codes before the builder writes it.
- **Do not call the fetch helpers in unit tests.** Inject `fetch=` as shown;
  real downloads need network access and are covered by CLI/smoke use.

## Extend or change it

- Add a source by following the same shape: declared URL/version constants,
  dataclass with `to_manifest`/`load`, download that hashes and validates, and
  a builder in [Metadata build](metadata-build.md). Add parser tests in
  [`tests/test_unm49.py`](../../tests/test_unm49.py) or download tests in
  [`tests/test_metadata.py`](../../tests/test_metadata.py).
- If Natural Earth member names or version file change with a new release,
  update constants and fixture tests together; keep path-escape validation.
- Regression tests: [`tests/test_metadata.py`](../../tests/test_metadata.py)
  covers archive unpack, checksum, manifest, missing shapefile, escaping member,
  repeat stability, declared version and version mismatch;
  [`tests/test_unm49.py`](../../tests/test_unm49.py) covers table parsing,
  short/duplicate/malformed rejection, page/rows/manifest round trip and
  missing manifest errors.

Next: turn these downloads into Iceberg rows in [Metadata build](metadata-build.md)
or run the CLI in [Metadata commands](metadata-commands.md).
