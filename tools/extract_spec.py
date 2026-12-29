"""Takes the schemas, the examples and the matrix out of the spec, so that nobody retypes them.

    python tools/extract_spec.py            writes the schemas and the test fixtures
    python tools/extract_spec.py --check    writes nothing, exits with 1 if a file differs from the spec
    python tools/extract_spec.py --matrix   prints the 71 rows of the matrix as JSON
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "spec" / "MASTER_SPEC_MATRIX.md"
SCHEMAS = ROOT / "karoptimus" / "schemas"
FIXTURES = ROOT / "tests" / "fixtures"

SOURCES = [
    ("## 7.", SCHEMAS / "report.schema.json", FIXTURES / "report.example.json"),
    ("## 8.", SCHEMAS / "telemetry.schema.json", FIXTURES / "telemetry.example.jsonl"),
    ("## 9.", SCHEMAS / "measurement.schema.json", FIXTURES / "measurements.example.jsonl"),
]
COLUMNS = ["id", "part", "name", "failure", "metric", "threshold_text",
           "linux", "windows", "macos", "android", "web", "adapter", "plant_text"]
PLATFORMS = ["linux", "windows", "macos", "android", "web"]


def section(heading: str) -> str:
    """The text of one chapter, from its heading to the next one of the same level."""
    text = SPEC.read_text(encoding="utf-8")
    found = [part for part in re.split(r"^(?=## )", text, flags=re.M) if part.startswith(heading)]
    if len(found) != 1:
        raise SystemExit(f"expected one heading '{heading}', found {len(found)}")
    return found[0]


def json_blocks(heading: str) -> list[str]:
    return re.findall(r"^```json\n(.*?)^```$", section(heading), flags=re.M | re.S)


def table(heading: str) -> list[list[str]]:
    """The cells of the first table in a chapter, without its two header lines."""
    lines = section(heading).splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| "))
    rows = []
    for line in lines[start + 2:]:
        if not line.startswith("| "):
            break
        rows.append([cell.strip() for cell in line.strip().strip("|").split(" | ")])
    return rows


def matrix() -> list[dict]:
    rows = []
    for cells in table("## 3."):
        if len(cells) != len(COLUMNS):
            raise SystemExit(f"row {cells[0]} has {len(cells)} cells, expected {len(COLUMNS)}")
        row = dict(zip(COLUMNS, cells, strict=True))
        row["platforms"] = {name: None if row[name] == "–" else row[name] for name in PLATFORMS}
        rows.append(row)
    return rows


def wanted_files() -> dict[Path, str]:
    files = {}
    for heading, schema_path, example_path in SOURCES:
        schema, example = json_blocks(heading)[:2]
        json.loads(schema)
        files[schema_path], files[example_path] = schema, example
    return files


def main(arguments: list[str]) -> int:
    if arguments == ["--matrix"]:
        print(json.dumps(matrix(), indent=1, ensure_ascii=False))
        return 0
    differs = 0
    for path, text in wanted_files().items():
        if arguments == ["--check"]:
            same = path.exists() and path.read_text(encoding="utf-8") == text
            differs += not same
            print("same   " if same else "DIFFERS", path.relative_to(ROOT).as_posix())
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print("written", path.relative_to(ROOT).as_posix())
    return 1 if differs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
