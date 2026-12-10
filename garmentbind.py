"""Build, validate, and export the garmentbind multi-view product dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent
VIEWS = ("front", "back", "side", "angle45", "detail")
AZIMUTH = {"front": 0, "angle45": 45, "side": 90, "back": 180, "detail": None}
ROLES = ("garment", "accessory")
DISPLAYS = ("ghost_mannequin", "suspended_legs")
GARMENT_TYPES = (
    "bodysuit", "chemise", "dress", "garter_set", "robe_set", "romper",
    "skirt_set", "stockings", "swimsuit", "tights", "two_piece_set", "other",
)  # fmt: skip
LANGS = ("en", "ja", "zh")
TEXT_FIELDS = {"en": "text", "ja": "text_ja", "zh": "text_zh"}
VIEW_PHRASES = {
    "en": {
        "front": "front view",
        "back": "back view",
        "side": "side view",
        "angle45": "three-quarter front view",
        "detail": "close-up detail view",
    },
    "ja": {
        "front": "正面",
        "back": "背面",
        "side": "側面",
        "angle45": "斜め前45度",
        "detail": "ディテールのクローズアップ",
    },
    "zh": {
        "front": "正面",
        "back": "背面",
        "side": "侧面",
        "angle45": "前侧45度",
        "detail": "细节特写",
    },
}
DISPLAY_PHRASES = {
    "en": {
        "ghost_mannequin": "ghost-mannequin product photo on a pure white background",
        "suspended_legs": "product photo on invisible leg forms against a pure white background",
    },
    "ja": {
        "ghost_mannequin": "白背景のゴーストマネキン商品写真",
        "suspended_legs": "白背景の透明な脚型で見せる商品写真",
    },
    "zh": {
        "ghost_mannequin": "纯白背景隐形人台商品图",
        "suspended_legs": "纯白背景隐形腿模商品图",
    },
}
SEPARATORS = {"en": ", ", "ja": "、", "zh": "，"}
PRODUCT_KEYS = {"product_id", "role", "display", "garment_type", "description", "prompts"}
PRODUCT_ID = re.compile(r"^p\d{4}$")
PRIVATE_PATH = re.compile(r"/Users/[^/\s]+|/home/[^/\s]+|[A-Za-z]:\\Users\\")  # privacy: allow
IMAGE_SUFFIX = ".jpg"
ALLOW_PRAGMA = "privacy: allow"  # marks a line that must contain a path pattern


def read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def dump_jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def caption(product: dict, view: str, lang: str) -> str:
    parts = (
        product["description"][lang],
        VIEW_PHRASES[lang][view],
        DISPLAY_PHRASES[lang][product["display"]],
    )
    return SEPARATORS[lang].join(parts)


def text_row(product: dict, view: str) -> dict:
    """Metadata fields that come from products.jsonl alone."""
    pid = product["product_id"]
    row = {
        "file_name": f"{pid}/{view}{IMAGE_SUFFIX}",
        "product_id": pid,
        "view": view,
        "role": product["role"],
        "display": product["display"],
        "garment_type": product["garment_type"],
        "azimuth_deg": AZIMUTH[view],
        "derived_from": None if view == "front" else "front",
    }
    row.update({TEXT_FIELDS[lang]: caption(product, view, lang) for lang in LANGS})
    row["edit_prompt"] = product["prompts"][view]
    return row


def image_info(path: Path) -> dict:
    with Image.open(path) as im:
        width, height = im.size
    return {
        "width": width,
        "height": height,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def build_rows(data: Path, products: list[dict]) -> list[dict]:
    rows = []
    for product in products:
        for view in VIEWS:
            row = text_row(product, view)
            row.update(image_info(data / "images" / row["file_name"]))
            rows.append(row)
    return rows


def has_c2pa(blob: bytes) -> bool:
    """Return True when a JPEG carries a C2PA manifest in an APP11 (JUMBF) segment."""
    if blob[:2] != b"\xff\xd8":
        return False
    pos = 2
    while pos + 4 <= len(blob) and blob[pos] == 0xFF:
        marker = blob[pos + 1]
        if marker == 0xDA:  # start of scan: no more metadata segments
            break
        length = int.from_bytes(blob[pos + 2 : pos + 4], "big")
        if marker == 0xEB and b"c2pa" in blob[pos + 4 : pos + 2 + length]:
            return True
        pos += 2 + length
    return False


def check_products(products: list[dict]) -> list[str]:
    errors, seen = [], set()
    for n, p in enumerate(products, 1):
        where = f"products.jsonl line {n}"
        if set(p) != PRODUCT_KEYS:
            errors.append(f"{where}: keys {sorted(p)} != {sorted(PRODUCT_KEYS)}")
            continue
        pid = p["product_id"]
        if not PRODUCT_ID.match(pid) or pid in seen:
            errors.append(f"{where}: bad or duplicate product_id {pid!r}")
        seen.add(pid)
        for key, allowed in (
            ("role", ROLES),
            ("display", DISPLAYS),
            ("garment_type", GARMENT_TYPES),
        ):
            if p[key] not in allowed:
                errors.append(f"{where}: {key} {p[key]!r} not in {allowed}")
        for lang in LANGS:
            if not str(p["description"].get(lang, "")).strip():
                errors.append(f"{where}: empty description.{lang}")
        for view in VIEWS:
            if not str(p["prompts"].get(view, "")).strip():
                errors.append(f"{where}: empty prompts.{view}")
    ids = [str(p.get("product_id", "")) for p in products]
    if ids != sorted(ids):
        errors.append("products.jsonl: rows are not sorted by product_id")
    return errors


def check_metadata(data: Path, products: list[dict], with_images: bool) -> list[str]:
    path = data / "images" / "metadata.jsonl"
    if not path.is_file():
        return [f"{path} is missing: run build"]
    rows = read_jsonl(path)
    expected = [text_row(p, v) for p in products for v in VIEWS]
    if len(rows) != len(expected):
        return [f"metadata.jsonl has {len(rows)} rows, expected {len(expected)}: run build"]
    errors = []
    for row, want in zip(rows, expected, strict=True):
        got = {k: row.get(k) for k in want}
        if got != want:
            errors.append(
                f"metadata.jsonl {want['file_name']}: differs from products.jsonl: run build"
            )
        if not with_images:
            continue
        image = data / "images" / row["file_name"]
        if not image.is_file():
            errors.append(f"{row['file_name']}: missing image")
            continue
        try:
            with Image.open(image) as im:
                im.load()
        except OSError as exc:
            errors.append(f"{row['file_name']}: cannot decode: {exc}")
            continue
        info = image_info(image)
        if any(row.get(k) != v for k, v in info.items()):
            errors.append(f"{row['file_name']}: width, height, or sha256 differs from the file")
        if not has_c2pa(image.read_bytes()):
            errors.append(f"{row['file_name']}: no C2PA manifest")
    if with_images:
        listed = {row["file_name"] for row in rows}
        for image in sorted((data / "images").rglob(f"*{IMAGE_SUFFIX}")):
            rel = image.relative_to(data / "images").as_posix()
            if rel not in listed:
                errors.append(f"{rel}: image is not listed in metadata.jsonl")
    return errors


def scan_files(data: Path) -> list[Path]:
    files = []
    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
        files = [ROOT / name for name in out.splitlines() if name != "uv.lock"]
    except (OSError, subprocess.CalledProcessError):
        pass
    files += [data / "README.md", data / "products.jsonl", data / "images" / "metadata.jsonl"]
    return sorted({f for f in files if f.is_file()})


def display(path: Path, data: Path) -> str:
    for base, label in ((data, data.name), (ROOT, "")):
        if path.is_relative_to(base):
            rel = path.relative_to(base).as_posix()
            return f"{label}/{rel}" if label else rel
    return path.name


def check_privacy(data: Path, denylist: str | None) -> list[str]:
    terms = []
    if denylist:
        lines = Path(denylist).read_text(encoding="utf-8").splitlines()
        terms = [t.strip().lower() for t in lines if t.strip() and not t.startswith("#")]
    errors = []
    for path in scan_files(data):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for n, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            if ALLOW_PRAGMA in line:
                continue
            if PRIVATE_PATH.search(line) or any(t in low for t in terms):
                errors.append(f"{display(path, data)}:{n}: private path or denylisted term")
    return errors


def check_load(data: Path, products: list[dict]) -> list[str]:
    from datasets import load_dataset  # optional dependency group "load"

    images = load_dataset(str(data), "images", split="train")
    table = load_dataset("json", data_files=str(data / "products.jsonl"), split="train")
    errors = []
    if len(images) != len(products) * len(VIEWS):
        errors.append(f"load_dataset images: {len(images)} rows")
    if len(table) != len(products):
        errors.append(f"load_dataset products: {len(table)} rows")
    return errors


def cmd_build(args: argparse.Namespace) -> int:
    products = read_jsonl(args.data / "products.jsonl")
    errors = check_products(products)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    text = dump_jsonl(build_rows(args.data, products))
    path = args.data / "images" / "metadata.jsonl"
    if args.check:
        current = path.read_text(encoding="utf-8") if path.is_file() else ""
        if current != text:
            print(f"{path} is out of date: run build", file=sys.stderr)
            return 1
        print(f"{path} is up to date")
        return 0
    path.write_text(text, encoding="utf-8")
    print(f"wrote {len(products) * len(VIEWS)} rows to {path}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    errors = []
    products_path = args.data / "products.jsonl"
    if products_path.is_file():
        products = read_jsonl(products_path)
        errors += check_products(products)
        errors += check_metadata(args.data, products, args.images)
        if args.load and not errors:
            errors += check_load(args.data, products)
        summary = f"{len(products)} products, {len(products) * len(VIEWS)} images"
    else:
        summary = f"no dataset at {args.data}: checked repository files only"
    errors += check_privacy(args.data, args.denylist)
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    print(f"{'FAILED' if errors else 'OK'}: {summary}, {len(errors)} errors")
    return 1 if errors else 0


def square_png(src: Path, dst: Path, size: int = 1024) -> None:
    with Image.open(src) as im:
        im = im.convert("RGB")
        side = max(im.size)
        canvas = Image.new("RGB", (side, side), "white")
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    if side != size:
        canvas = canvas.resize((size, size), Image.Resampling.LANCZOS)
    canvas.save(dst, "PNG")


def place(src: Path, dst_stem: Path, square: bool) -> Path:
    dst_stem.parent.mkdir(parents=True, exist_ok=True)
    if square:
        dst = dst_stem.with_suffix(".png")
        square_png(src, dst)
    else:
        dst = dst_stem.with_suffix(src.suffix)
        shutil.copyfile(src, dst)
    return dst


def cmd_export(args: argparse.Namespace) -> int:
    out: Path = args.out
    if out.exists() and any(out.iterdir()):
        print(f"{out} is not empty", file=sys.stderr)
        return 1
    rows = read_jsonl(args.data / "images" / "metadata.jsonl")
    images = args.data / "images"
    prefix = f"{args.trigger}, " if args.trigger else ""
    pairs = []
    for row in rows:
        stem = f"{row['product_id']}_{row['view']}"
        if args.kind == "t2i":
            place(images / row["file_name"], out / stem, args.square_png)
            text = prefix + row[TEXT_FIELDS[args.lang]]
            (out / f"{stem}.txt").write_text(text + "\n", encoding="utf-8")
        elif row["derived_from"]:
            front = images / row["product_id"] / f"{row['derived_from']}{IMAGE_SUFFIX}"
            target = place(images / row["file_name"], out / "target" / stem, args.square_png)
            control = place(front, out / "control" / stem, args.square_png)
            text = prefix + row["edit_prompt"]
            target.with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
            pairs.append({"image_path": str(target), "control_path": str(control), "caption": text})
    if args.kind == "edit":
        (out / "pairs.jsonl").write_text(dump_jsonl(pairs), encoding="utf-8")
    count = len(pairs) if args.kind == "edit" else len(rows)
    print(f"exported {count} {'pairs' if args.kind == 'edit' else 'images'} to {out}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="garmentbind.py", description=__doc__)
    p.add_argument("--data", type=Path, default=ROOT / "data", help="dataset root (default: data/)")
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write images/metadata.jsonl from products.jsonl and images")
    b.add_argument("--check", action="store_true", help="fail if metadata.jsonl is out of date")
    b.set_defaults(func=cmd_build)
    v = sub.add_parser("validate", help="check schema, metadata, images, and privacy")
    v.add_argument("--images", action="store_true", help="also decode and hash every image")
    v.add_argument("--load", action="store_true", help="also load the dataset with datasets")
    v.add_argument("--denylist", default=os.environ.get("GARMENTBIND_DENYLIST"))
    v.set_defaults(func=cmd_validate)
    e = sub.add_parser("export", help="write a trainer folder")
    e.add_argument("kind", choices=("t2i", "edit"), help="t2i: image + caption; edit: pairs")
    e.add_argument("out", type=Path, help="empty output folder")
    e.add_argument("--lang", choices=LANGS, default="en", help="caption language for t2i")
    e.add_argument("--trigger", default="", help="trigger word to prepend to every caption")
    e.add_argument(
        "--square-png",
        action="store_true",
        help="pad to a white 1024x1024 PNG (drops C2PA; local training copies only)",
    )
    e.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
