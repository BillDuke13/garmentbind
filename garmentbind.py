"""Build, validate, and export the garmentbind multi-view product dataset."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from c2pa import has_c2pa
from load_checks import check_load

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
IMAGE_KEYS = ("width", "height", "sha256")
PRODUCT_ID = re.compile(r"p[0-9]{4}")
# Absolute local paths that must never reach public files.
PRIVATE_PATH = re.compile(
    r"/Users/[^/\s]+|/home/[^/\s]+|[A-Za-z]:\\Users\\"  # privacy: allow
    r"|~/|/private/|/var/folders/|/tmp/|/Volumes/|file://"  # privacy: allow
)
ALLOW_PRAGMA = "privacy: allow"  # skips one line of a tracked .py file in the privacy scan
IMAGE_FORMATS = {".jpg": "JPEG", ".png": "PNG"}
PNG_END = bytes.fromhex("0000000049454e44ae426082")  # Zero-length IEND and its CRC
DATA_FILES = {".gitattributes", "README.md", "LICENSE", "products.jsonl", "images/metadata.jsonl"}


class DataError(Exception):
    """A dataset file that cannot be read."""


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("duplicate JSON key")
    return values


def read_regular_text(path: Path, encoding: str) -> str:
    """Follow file links, but never wait for input from a special file."""
    if not stat.S_ISREG(path.stat().st_mode):
        raise OSError("expected a regular file")
    return path.read_text(encoding=encoding)


def read_jsonl(path: Path) -> list[dict]:
    try:
        text = read_regular_text(path, "utf-8")
    except FileNotFoundError as exc:
        raise DataError(f"{path.name} is missing") from exc
    except (OSError, UnicodeError) as exc:
        raise DataError(f"cannot read {path.name}: {exc}") from exc
    rows = []
    for n, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=unique_object)
        except (ValueError, RecursionError) as exc:
            raise DataError(f"{path.name} line {n}: invalid JSON: {exc}") from exc
        if not isinstance(row, dict):
            raise DataError(f"{path.name} line {n}: not a JSON object")
        rows.append(row)
    return rows


def dump_jsonl(rows: list[dict]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)


def caption(product: dict, view: str, lang: str) -> str:
    parts = (
        product["description"][lang],
        VIEW_PHRASES[lang][view],
        DISPLAY_PHRASES[lang][product["display"]],
    )
    return SEPARATORS[lang].join(parts)


def image_files(images: Path) -> dict[str, Path]:
    """Index exact names once, even on case-insensitive file systems."""
    if images.is_symlink():
        raise DataError("images must not be a directory symlink")
    if not images.is_dir():
        return {}
    files = {}
    for folder in images.iterdir():
        if not PRODUCT_ID.fullmatch(folder.name):
            continue
        if folder.is_symlink():
            raise DataError(f"images/{folder.name} must not be a directory symlink")
        if folder.is_dir():
            for path in folder.iterdir():
                if path.suffix in IMAGE_FORMATS and path.is_file():
                    files[f"{folder.name}/{path.name}"] = path
    return files


def view_path(files: dict[str, Path], pid: str, view: str) -> Path:
    names = [f"{pid}/{view}{suffix}" for suffix in IMAGE_FORMATS]
    matches = [files[name] for name in names if name in files]
    if not matches:
        raise DataError(f"{pid}/{view}: missing image (expected .jpg or .png)")
    if len(matches) > 1:
        raise DataError(f"{pid}/{view}: duplicate image (both .jpg and .png)")
    return matches[0]


def text_row(product: dict, view: str, image: Path) -> dict:
    pid = product["product_id"]
    row = {
        "file_name": f"{pid}/{image.name}",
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


def image_info(path: Path, blob: bytes, *, decode: bool = False) -> dict:
    try:
        with Image.open(io.BytesIO(blob)) as im:
            expected = IMAGE_FORMATS[path.suffix]
            if im.format != expected:
                raise DataError(f"expected {expected} for {path.name}, found {im.format}")
            width, height = im.size
            if expected == "PNG":
                if not blob.endswith(PNG_END):
                    raise DataError("missing or invalid PNG end chunk")
                im.verify()
            elif decode:
                im.load()
        if decode and expected == "PNG":
            # Pillow requires a fresh stream for pixel decoding after verify().
            with Image.open(io.BytesIO(blob)) as png:
                png.load()
    except (ValueError, SyntaxError, IndexError, struct.error) as exc:
        raise DataError(f"invalid image: {exc}") from exc
    return {
        "width": width,
        "height": height,
        "sha256": hashlib.sha256(blob).hexdigest(),
    }


def build_rows(data: Path, products: list[dict]) -> list[dict]:
    files = image_files(data / "images")
    rows = []
    for product in products:
        for view in VIEWS:
            image = view_path(files, product["product_id"], view)
            row = text_row(product, view, image)
            try:
                row.update(image_info(image, image.read_bytes()))
            except (OSError, DataError) as exc:
                raise DataError(f"{row['file_name']}: cannot read image: {exc}") from exc
            rows.append(row)
    return rows


def has_line_break(text: str) -> bool:
    return bool(text) and text.splitlines() != [text]


def check_products(products: list[dict]) -> list[str]:
    errors, seen = [], set()
    for n, p in enumerate(products, 1):
        where = f"products.jsonl line {n}"
        if set(p) != PRODUCT_KEYS:
            errors.append(f"{where}: expected exactly the keys {sorted(PRODUCT_KEYS)}")
            continue
        pid = p["product_id"]
        if not isinstance(pid, str) or not PRODUCT_ID.fullmatch(pid) or pid in seen:
            errors.append(f"{where}: bad or duplicate product_id (expected p and four digits)")
        else:
            seen.add(pid)
        for key, allowed in (
            ("role", ROLES),
            ("display", DISPLAYS),
            ("garment_type", GARMENT_TYPES),
        ):
            if p[key] not in allowed:
                errors.append(f"{where}: {key} must be one of {allowed}")
        for key, names in (("description", LANGS), ("prompts", VIEWS)):
            value = p[key]
            if not isinstance(value, dict) or set(value) != set(names):
                errors.append(f"{where}: {key} must have exactly the keys {list(names)}")
            elif not all(isinstance(v, str) and v.strip() for v in value.values()):
                errors.append(f"{where}: {key} has an empty or non-string value")
            elif any(has_line_break(v) for v in value.values()):
                errors.append(f"{where}: {key} has a value with a line break")
    ids = [str(p.get("product_id", "")) for p in products]
    if ids != sorted(ids):
        errors.append("products.jsonl: rows are not sorted by product_id")
    return errors


def same(a: object, b: object) -> bool:
    """Compare as JSON, so that false != 0 and 64.0 != 64."""
    return json.dumps(a) == json.dumps(b)


def check_metadata(
    data: Path, products: list[dict], rows: list[dict], with_images: bool
) -> tuple[list, list]:
    """Return (errors, warnings) for images/metadata.jsonl and, optionally, the image files."""
    expected = [(p, v) for p in products for v in VIEWS]
    if len(rows) != len(expected):
        return [f"metadata.jsonl has {len(rows)} rows, expected {len(expected)}: run build"], []
    errors, warnings = [], []
    files = image_files(data / "images")
    listed = DATA_FILES.copy()
    for row, (product, view) in zip(rows, expected, strict=True):
        try:
            image = view_path(files, product["product_id"], view)
        except DataError as exc:
            errors.append(str(exc))
            continue
        want = text_row(product, view, image)
        name = want["file_name"]
        listed.add(f"images/{name}")
        if set(row) != set(want) | set(IMAGE_KEYS):
            errors.append(f"metadata.jsonl {name}: unexpected or missing keys: run build")
        elif row["file_name"] != name:
            errors.append(f"metadata.jsonl {name}: incorrect file_name: run build")
        elif any(not same(row[k], v) for k, v in want.items()):
            errors.append(f"metadata.jsonl {name}: differs from products.jsonl: run build")
        else:
            for key in ("width", "height"):
                if type(row[key]) is not int or row[key] <= 0:
                    errors.append(f"metadata.jsonl {name}: {key} must be a positive integer")
            digest = row["sha256"]
            if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                errors.append(f"metadata.jsonl {name}: invalid sha256")
        if not with_images:
            continue
        try:
            blob = image.read_bytes()
            info = image_info(image, blob, decode=True)
        except (OSError, DataError) as exc:
            errors.append(f"{name}: cannot decode: {exc}")
            continue
        if any(not same(row.get(k), v) for k, v in info.items()):
            errors.append(f"{name}: width, height, or sha256 differs from the file")
        if not has_c2pa(blob):
            warnings.append(f"{name}: no C2PA manifest")
    if with_images:
        check_unlisted(data, listed, errors, warnings)
    return errors, warnings


def check_unlisted(data: Path, listed: set[str], errors: list, warnings: list) -> None:
    """Check the upload inventory without echoing arbitrary local filenames."""
    unexpected = 0
    pending = [data]
    while pending:
        for path in pending.pop().iterdir():
            rel = path.relative_to(data).as_posix()
            if rel == ".git":
                continue
            if rel in listed:
                if not path.is_file():
                    errors.append(f"{rel}: expected a regular file")
                continue
            if not path.is_symlink() and path.is_dir():
                if rel != ".cache/huggingface":
                    pending.append(path)
            elif path.name == ".DS_Store":
                warnings.append(".DS_Store: delete it before an upload")
            else:
                unexpected += 1
    if unexpected:
        errors.append(f"dataset contains {unexpected} unlisted file(s)")


def tracked_files() -> list[Path] | None:
    """Files tracked by git, or None when this is not a git checkout."""
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        if any((parent / ".git").exists() for parent in (ROOT, *ROOT.parents)):
            raise DataError("cannot enumerate tracked files for the privacy scan") from exc
        return None
    return [ROOT / name for name in out.split("\0") if name and name != "uv.lock"]


def strings(value: object) -> list[str]:
    """Walk JSON arrays and key-value pairs, including duplicate keys."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [s for item in value for s in strings(item)]
    return []


def check_privacy(data: Path, denylist: str | None) -> tuple[list, list]:
    terms = []
    errors = []
    if denylist is not None:
        lines = read_regular_text(Path(denylist), "utf-8-sig").splitlines()
        terms = [t.strip().lower() for t in lines if t.strip() and not t.strip().startswith("#")]
        if not terms:
            errors.append("the configured denylist has no active terms")

    def private(text: str) -> bool:
        return bool(PRIVATE_PATH.search(text)) or any(term in text.lower() for term in terms)

    data_files = {data / name for name in DATA_FILES if (data / name).is_file()}
    tracked = tracked_files()
    warnings = [] if tracked is not None else ["not a git checkout: tracked files were not scanned"]
    repo_files = set(tracked or [])
    for path in sorted(repo_files | data_files):
        names = []
        if path in repo_files:
            names.append(path.relative_to(ROOT).as_posix())
        if path in data_files:
            names.append(path.relative_to(data).as_posix())
        if any(private(name) for name in names):
            errors.append("a public file path contains a denylisted term")
            continue
        name = names[0] if path in repo_files else f"data/{names[0]}"
        if path in repo_files and path.is_symlink():
            if private(os.readlink(path)):
                errors.append(f"{name}: private path or denylisted term in symlink")
            if path not in data_files:
                continue
        if not path.is_file():
            continue
        pragma_ok = path.suffix == ".py" and path in repo_files and path not in data_files
        for n, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
            if pragma_ok and ALLOW_PRAGMA in line:
                continue
            texts = [line]
            if path.suffix == ".jsonl" and line.strip():
                with contextlib.suppress(ValueError, RecursionError):
                    texts += strings(json.loads(line, object_pairs_hook=list))
            if any(private(t) for t in texts):
                errors.append(f"{name}:{n}: private path or denylisted term")
    return errors, warnings


def report(errors: list[str], warnings: list[str], summary: str) -> int:
    for warning in warnings:
        print(f"WARN {warning}", file=sys.stderr)
    for error in errors:
        print(f"FAIL {error}", file=sys.stderr)
    status = "FAILED" if errors else "OK"
    print(f"{status}: {summary}, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def cmd_build(args: argparse.Namespace) -> int:
    products = read_jsonl(args.data / "products.jsonl")
    errors = check_products(products)
    if errors:
        return report(errors, [], "products.jsonl is invalid")
    text = dump_jsonl(build_rows(args.data, products))
    path = args.data / "images" / "metadata.jsonl"
    if args.check:
        if not path.is_file():
            return report([f"{path.name} is missing: run build"], [], "build --check")
        if path.read_text(encoding="utf-8") != text:
            return report([f"{path.name} is out of date: run build"], [], "build --check")
        print(f"{path.name} is up to date")
        return 0
    # Replace the directory entry without truncating a linked file or a shared cache blob.
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".build-") as tmp:
        pending = Path(tmp) / path.name
        pending.write_text(text, encoding="utf-8")
        if not path.is_symlink() and path.is_file():
            pending.chmod(path.stat().st_mode & 0o777)
        pending.replace(path)
    print(f"wrote {len(products) * len(VIEWS)} rows to {path}")
    return 0


def cmd_validate(args: argparse.Namespace) -> int:
    errors, warnings = [], []
    if not args.data.is_dir():
        return report(["--data must point to an existing directory"], [], "validate")
    if args.denylist is None:
        warnings.append("GARMENTBIND_DENYLIST is not set: the private denylist was not checked")
    if args.load or (args.data / "products.jsonl").exists() or (args.data / "images").exists():
        products = read_jsonl(args.data / "products.jsonl")
        errors += check_products(products)
        summary = f"{len(products)} products, {len(products) * len(VIEWS)} images"
        if not errors:
            rows = read_jsonl(args.data / "images" / "metadata.jsonl")
            found, warned = check_metadata(args.data, products, rows, args.images)
            errors += found
            warnings += warned
            if args.load and not errors:
                errors += check_load(args.data, products, rows)
    else:
        summary = "no dataset: checked repository files only"
        warnings.append("dataset files are absent, so the data checks did not run")
        if args.images:
            check_unlisted(args.data, DATA_FILES, errors, warnings)
    found, warned = check_privacy(args.data, args.denylist)
    return report(errors + found, warnings + warned, summary)


def square_png(src: Path | io.BytesIO, dst: Path, size: int = 1024) -> None:
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
        scale = size / max(im.size)
        dimensions = (max(1, round(im.width * scale)), max(1, round(im.height * scale)))
        if im.size != dimensions:
            im = im.resize(dimensions, Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (size, size), "white")
        canvas.paste(im, ((size - im.width) // 2, (size - im.height) // 2), mask=im)
    canvas.save(dst, "PNG")


def place(images: Path, row: dict, dst_stem: Path, square: bool) -> Path:
    src = images / row["file_name"]
    blob = src.read_bytes()
    if hashlib.sha256(blob).hexdigest() != row["sha256"]:
        raise DataError(f"{row['file_name']}: image changed during export")
    dst_stem.parent.mkdir(parents=True, exist_ok=True)
    if square:
        dst = dst_stem.with_suffix(".png")
        try:
            square_png(io.BytesIO(blob), dst)
        except (SyntaxError, ValueError, TypeError, IndexError, struct.error) as exc:
            raise DataError(f"{row['file_name']}: invalid image metadata") from exc
    else:
        dst = dst_stem.with_suffix(src.suffix)
        dst.write_bytes(blob)
    return dst


def with_trigger(trigger: str, text: str, lang: str) -> str:
    return f"{trigger}{SEPARATORS[lang]}{text}" if trigger else text


def write_export(args: argparse.Namespace, rows: list[dict], out: Path) -> int:
    images = args.data / "images"
    trigger = args.trigger.strip()
    pairs = []
    fronts = {r["product_id"]: r for r in rows if r["view"] == "front"}
    for row in rows:
        stem = f"{row['product_id']}_{row['view']}"
        if args.kind == "t2i":
            place(images, row, out / stem, args.square_png)
            text = with_trigger(trigger, row[TEXT_FIELDS[args.lang]], args.lang)
            (out / f"{stem}.txt").write_text(text + "\n", encoding="utf-8")
        elif row["derived_from"]:
            front = fronts[row["product_id"]]
            target = place(images, row, out / "target" / stem, args.square_png)
            control = place(images, front, out / "control" / stem, args.square_png)
            text = with_trigger(trigger, row["edit_prompt"], "en")
            target.with_suffix(".txt").write_text(text + "\n", encoding="utf-8")
            pairs.append(
                {
                    "image_path": target.relative_to(out).as_posix(),
                    "control_path": control.relative_to(out).as_posix(),
                    "caption": text,
                }
            )
    if args.kind == "edit":
        (out / "pairs.jsonl").write_text(dump_jsonl(pairs), encoding="utf-8")
        return len(pairs)
    return len(rows)


def cmd_export(args: argparse.Namespace) -> int:
    out = args.out.resolve()
    if any(parent.exists() and parent.samefile(args.data) for parent in (out, *out.parents)):
        return report([f"{args.out} is inside the dataset folder"], [], "export")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        return report([f"{args.out} is not an empty folder"], [], "export")
    if has_line_break(args.trigger) or any(c in args.trigger for c in ",、，"):
        return report(["--trigger must not contain separators or line breaks"], [], "export")
    products = read_jsonl(args.data / "products.jsonl")
    errors = check_products(products)
    if not errors:
        rows = read_jsonl(args.data / "images" / "metadata.jsonl")
        errors, _ = check_metadata(args.data, products, rows, with_images=True)
    if errors:
        return report(errors, [], "export stopped before writing; fix the dataset first")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    umask = os.umask(0)
    os.umask(umask)
    try:
        tmp.chmod(out.stat().st_mode & 0o7777 if out.exists() else 0o777 & ~umask)
        count = write_export(args, rows, tmp)
        if out.exists():
            out.rmdir()
        tmp.rename(out)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    print(f"exported {count} {'pairs' if args.kind == 'edit' else 'images'} to {args.out}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="garmentbind.py", description=__doc__)
    p.add_argument(
        "--data",
        type=Path,
        default=ROOT / "data",
        help="dataset folder (default: data/ next to this script)",
    )
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="write images/metadata.jsonl from products.jsonl and images")
    b.add_argument("--check", action="store_true", help="fail if metadata.jsonl is out of date")
    b.set_defaults(func=cmd_build)
    v = sub.add_parser("validate", help="check schema, metadata, images, and privacy")
    v.add_argument("--images", action="store_true", help="also decode and hash every image")
    v.add_argument(
        "--load",
        action="store_true",
        help="also load the dataset with datasets (needs: uv run --group load)",
    )
    v.add_argument(
        "--denylist",
        default=os.environ.get("GARMENTBIND_DENYLIST"),
        help="file of private terms, one per line (default: $GARMENTBIND_DENYLIST)",
    )
    v.set_defaults(func=cmd_validate)
    e = sub.add_parser("export", help="write a trainer folder")
    e.add_argument("kind", choices=("t2i", "edit"), help="t2i: image + caption; edit: pairs")
    e.add_argument("out", type=Path, help="new or empty folder outside the dataset folder")
    e.add_argument("--lang", choices=LANGS, default="en", help="caption language (t2i only)")
    e.add_argument("--trigger", default="", help="trigger word to prepend to every caption")
    e.add_argument(
        "--square-png",
        action="store_true",
        help="pad onto white and resize to 1024x1024 PNG (drops C2PA; local training copies only)",
    )
    e.set_defaults(func=cmd_export)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except DataError as exc:
        return report([str(exc)], [], "cannot read the dataset")
    except (OSError, UnicodeError, Image.DecompressionBombError) as exc:
        return report([str(exc)], [], args.command)


if __name__ == "__main__":
    raise SystemExit(main())
