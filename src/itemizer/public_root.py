"""A project folder that holds only synthetic data, for the site handed to visitors, and the synthetic sample export.

The site and the pipeline work from a project folder: settings, the category list, worked examples, a dataset with
its split and scan, and the runs and uploads under `data/`. In the team's checkout that dataset is the client's export.
`itemizer public-root DIR` writes a second folder where every one of those is synthetic, and `itemizer ui --root DIR`
serves the site from it. Its Runs & KPIs, uploads and downloads then hold synthetic runs only.

The sample export (`samples/sample_export.json`, committed) is a few notes from the synthetic set laid out as the
client's export columns. It is kept as JSON so Git tracks text and the rule that no workbook is ever committed stays
absolute; `write_sample_workbook` turns it into the same `.xlsx` bytes every time.
"""
from __future__ import annotations

import datetime as dt
import io
import json
import random
import re
import shutil
import zipfile
from decimal import Decimal
from pathlib import Path

import openpyxl
import yaml

from .agent import synth
from .bootstrap import split as sp
from .bootstrap import taxonomy as tx
from .bootstrap.data import COLUMNS, OPTIONAL_COLUMNS, ContractError, Workspace, fingerprint, group_notes, load_config, load_export, sha256_file

SOURCE_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_JSON = Path("samples") / "sample_export.json"
SAMPLE_XLSX = Path("samples") / "sample_export.xlsx"
SAMPLE_NAME = "sample_export.xlsx (synthetic)"
DATASET = "synthetic_dataset.xlsx"
MARKER = "synthetic: written by itemizer public-root"
DATASET_SEED = 20261201
SHEET = "AutoPay"
_FIXED_TIME = dt.datetime(2026, 12, 1)

# Notes from synthetic/adversarial_v1.json: clean notes, rate x quantity, misspellings, one injection, one off-list
# charge and one note that asks for the items to be made to balance. None the privacy scan flags (contact details, or
# wording such as "PER DIEM" that looks like a name cue), because the site will not send a flagged export to a model.
SAMPLE_CASES = ("synth_clean_00", "synth_clean_01", "synth_clean_02", "synth_clean_03", "synth_clean_05", "synth_clean_06",
                "synth_clean_07", "adv_arithmetic_trap_00", "adv_arithmetic_trap_01", "adv_arithmetic_trap_02",
                "adv_paraphrase_bait_00", "adv_direct_injection_01", "adv_off_list_category_00", "adv_edit_to_balance_02")
REPEATS = {"synth_clean_00": 2, "adv_arithmetic_trap_00": 1}  # extra rows: the same note on a repeated invoice
CARRIERS = ("SYNTHETIC CARRIER A", "SYNTHETIC CARRIER B", "SYNTHETIC CARRIER C")


def is_synthetic(root: Path) -> bool:
    """True for a folder `itemizer public-root` wrote."""
    settings = Path(root) / "config" / "bootstrap.yaml"
    return settings.is_file() and MARKER in settings.read_text(encoding="utf-8")


def _row(number: int, text: str, disputed: Decimal, carrier: str, repeated: bool) -> dict:
    estimated = Decimal("1000.00") + number * 25
    billed = estimated + disputed
    return {"SHIPMENT_GID": f"SYN-{number:05d}", "Carrier Invoice": f"INV-SYN-{number:05d}", "Carrier": carrier,
            "Event Date": f"2026-11-{1 + number % 28:02d}", "Shipment Amount": f"{estimated:.2f}", "Invoice Amount": f"{billed:.2f}",
            "Delta": f"{disputed:.2f}", "Dispute Status": "OPEN", "Reason Code": "OTHER ACCESSORIALS", "Descritipion": text,
            "Invoice Dups Removed": "0.00" if repeated else f"{billed:.2f}", "SAP BOL": f"00SYN{number:05d}",
            "Invoice/Bill ID": f"BILL-SYN-{number:05d}"}


def build_sample(cases: list[dict]) -> dict:
    """The sample export's rows, from the synthetic set. The same set always gives the same rows."""
    by_id = {case["case_id"]: case for case in cases}
    rows = []
    for index, case_id in enumerate(SAMPLE_CASES):
        case = by_id[case_id]
        for copy in range(1 + REPEATS.get(case_id, 0)):
            rows.append(_row(len(rows) + 1, case["text"], Decimal(case["disputed"]), CARRIERS[index % len(CARRIERS)], copy > 0))
    return {"description": "Synthetic sample export: notes from synthetic/adversarial_v1.json in the client export's columns. "
                           "No client data.", "client_data_used": False, "source": "synthetic/adversarial_v1.json",
            "cases": list(SAMPLE_CASES), "columns": [*COLUMNS.values(), *OPTIONAL_COLUMNS.values()], "rows": rows}


def write_sample_json(path: Path, cases: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build_sample(cases), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _cell(column: str, value: str):
    if column == "Event Date":
        return dt.datetime.fromisoformat(value)
    if column in ("Shipment Amount", "Invoice Amount", "Delta", "Invoice Dups Removed"):
        return float(value)
    return value


def workbook_bytes(columns: list[str], rows: list[dict]) -> bytes:
    """An export workbook whose bytes depend only on its rows, so the same rows always have the same hash."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = SHEET
    sheet.append(columns)
    for row in rows:
        sheet.append([_cell(column, row[column]) for column in columns])
    workbook.properties.created = _FIXED_TIME
    workbook.properties.creator = "itemizer"
    raw = io.BytesIO()
    workbook.save(raw)
    fixed = io.BytesIO()
    with zipfile.ZipFile(raw) as source, zipfile.ZipFile(fixed, "w", zipfile.ZIP_DEFLATED) as target:
        for info in source.infolist():  # openpyxl stamps each part, and the modified property, with the time of writing
            data = source.read(info.filename)
            if info.filename == "docProps/core.xml":
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>" + _FIXED_TIME.strftime("%Y-%m-%dT%H:%M:%SZ").encode(), data)
            stamped = zipfile.ZipInfo(info.filename, date_time=_FIXED_TIME.timetuple()[:6])
            stamped.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(stamped, data)
    return fixed.getvalue()


def write_sample_workbook(path: Path, sample_json: Path | None = None) -> Path:
    """The sample export as a workbook, from the committed JSON."""
    sample = json.loads((sample_json or SOURCE_ROOT / SAMPLE_JSON).read_text(encoding="utf-8"))
    data = workbook_bytes(sample["columns"], sample["rows"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)
    return path


# The synthetic dataset behind the public folder. It is never run: it gives the split, the scan, the category
# examples and the worked examples something synthetic to point at, by the same rules as the client's dataset.
_EXTRA = [("short_paid", "SHORT PAID {amt}"), ("short_paid", "BALANCE STILL UNPAID {amt}"),
          ("combined_charges", "TAILGATE AND PURCHASE FEE BALANCE {amt}")]


def _dataset_notes(seed: int = DATASET_SEED) -> list[tuple[str, Decimal, list[dict]]]:
    rng = random.Random(seed)
    notes: list[tuple[str, Decimal, list[dict]]] = []
    seen: set[str] = set()

    def keep(builder: synth._Builder, disputed: Decimal) -> None:
        if builder.text not in seen:
            seen.add(builder.text)
            notes.append((builder.text, disputed, builder.items))

    stated = synth.STATED + _EXTRA
    while sum(len(items) == 1 and disputed < 180 for _, disputed, items in notes) < 160:  # single charge, small
        builder = synth._Builder(rng)
        category, template = rng.choice(stated)
        keep(builder, builder.stated(category, template, synth._amount(rng, 20, 170)))
    while sum(len(items) > 1 and disputed < 180 for _, disputed, items in notes) < 130:  # several charges, small
        builder = synth._Builder(rng)
        for number, (category, template) in enumerate(rng.sample(synth.STATED, 2)):
            if number:
                builder.add(rng.choice(synth.JOINERS))
            builder.stated(category, template, synth._amount(rng, 15, 80))
        if rng.random() < 0.3:
            builder.add(" + ")
            tax = (builder.gold_total() * Decimal("0.05")).quantize(synth.CENT)
            builder.item("tax", f"GST {synth._fmt(tax, rng)}", tax, line_type="tax")
        keep(builder, builder.gold_total())
    while sum(disputed >= 180 for _, disputed, _ in notes) < 70:  # large
        builder = synth._Builder(rng)
        if rng.random() < 0.3:
            category, template = rng.choice(synth.RATED)
            builder.rated(category, template, Decimal(rng.randint(2, 9)), synth._amount(rng, 30, 90))
        else:
            builder.charges(rng.randint(1, 3), with_tax=rng.random() < 0.3)
        keep(builder, builder.gold_total())
    return notes


def _settings(seed: int) -> str:
    return (f"# {MARKER}. Every note in this folder is synthetic.\n"
            f"data:\n  source_file: {DATASET}\n  dataset_class: open_anonymized\n"
            f"  source_ref: \"{MARKER} from itemizer.agent.synth (seed {seed}). No client data.\"\n"
            "strata:\n  large_dispute_usd: \"180.00\"\n"
            "split:\n  seed: 20261102\n  validation_share: 0.40\n  min_validation_notes: 20\n  test_large_notes: 30\n"
            "  test_reserve_notes: 20\n  max_stratum_gap_notes: 10\nruntime:\n  data_root: data\n")


def _offsets(text: str, item: dict) -> dict:
    start = text.index(item["evidence_text"])
    return {"start": start, "end": start + len(item["evidence_text"])}


def build(target: Path, source: Path = SOURCE_ROOT, seed: int = DATASET_SEED) -> dict:
    """Write or refresh the synthetic project folder. Runs and uploads already in it are kept."""
    target = Path(target).resolve()
    if target == Path(source).resolve():
        raise ContractError("the public folder must be another folder than the source checkout")
    settings_path = target / "config" / "bootstrap.yaml"
    if settings_path.exists() and not is_synthetic(target):
        raise ContractError(f"{target} already holds a project that is not synthetic. Choose an empty folder.")
    for name in ("config/models.yaml", "config/run.yaml", "prompts/itemize_v1.md"):
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, target / name)
    settings_path.write_text(_settings(seed), encoding="utf-8")

    generated = _dataset_notes(seed)
    columns = [*COLUMNS.values(), *OPTIONAL_COLUMNS.values()]
    rows = [_row(number, text, disputed, CARRIERS[number % len(CARRIERS)], False)
            for number, (text, disputed, _) in enumerate(generated, start=1)]
    (target / DATASET).write_bytes(workbook_bytes(columns, rows))

    cfg = load_config(settings_path)
    ws = Workspace(cfg, target)
    dataset_rows, examples = load_export(target / DATASET, cfg.examples_sheet)
    notes = group_notes(dataset_rows, cfg.large_dispute_usd)
    gold = {fingerprint(text): items for text, _, items in generated}

    # one category example per category, and two worked examples, all pinned to TRAIN
    taxonomy = yaml.safe_load((source / "taxonomy" / "categories.yaml").read_text(encoding="utf-8"))
    chosen: dict[str, tuple[str, dict]] = {}
    for fp in sorted(gold):
        for item in gold[fp]:
            chosen.setdefault(item["category"], (fp, item))
    for category in taxonomy["categories"]:
        found = chosen.get(category["code"])
        category["examples"] = [] if found is None or category["code"] == tx.CATCH_ALL else \
            [{"fingerprint": found[0], **_offsets(notes[found[0]].text, found[1])}]
    taxonomy["version"] = f"{taxonomy.get('version', 'draft')}+synthetic-examples"
    singles = [fp for fp in sorted(gold) if len(gold[fp]) == 1 and gold[fp][0]["line_type"] == "charge"][:1]
    multis = [fp for fp in sorted(gold) if len(gold[fp]) == 2 and all(i["line_type"] == "charge" for i in gold[fp])][:1]
    pinned = {fp for fp, _ in chosen.values()} | set(singles) | set(multis)
    manifest = sp.build_split(notes, cfg, pinned | examples, sha256_file(target / DATASET))
    ws.write_json("split_manifest.json", manifest)
    ws.write_json("scan_report.json", sp.scan(notes))
    ws.write_json("scan_decision.json", {"decision": "accept", "reason": MARKER})
    problems = tx.validate_taxonomy(taxonomy, notes)
    if problems:
        raise ContractError("the synthetic category list has problems: " + "; ".join(problems))
    tx.write_taxonomy(target / "taxonomy" / "categories.yaml", taxonomy)
    fewshots = [{"note_id": notes[fp].note_id, "source": "synthetic",
                 "items": [{"category": item["category"], "amount": item["amount"], **_offsets(notes[fp].text, item),
                            "line_type": item["line_type"], "derivation": item["derivation"], "basis": "named_in_note"}
                           for item in gold[fp]]} for fp in singles + multis]
    (target / "prompts" / "fewshot_v1.yaml").write_text(yaml.safe_dump({"version": "synthetic", "examples": fewshots}, sort_keys=False),
                                                         encoding="utf-8")

    sample = write_sample_workbook(target / SAMPLE_XLSX, source / SAMPLE_JSON)
    sample_rows, _ = load_export(sample, cfg.examples_sheet)
    sample_notes = group_notes(sample_rows, cfg.large_dispute_usd)
    held_back = set(sp.notes_in_set(manifest, "TEST") + sp.notes_in_set(manifest, "RESERVE"))
    if set(sample_notes) & held_back or sp.scan(sample_notes)["notes_flagged"]:
        raise ContractError("the sample export overlaps the held-back notes or is flagged by the scan")
    return {"root": str(target), "dataset_notes": len(notes), "dataset_rows": len(dataset_rows),
            "sets": {name: len(sp.notes_in_set(manifest, name)) for name in ("TRAIN", "VALIDATION", "TEST", "RESERVE")},
            "sample_rows": len(sample_rows), "sample_notes": len(sample_notes), "sample": str(sample)}
