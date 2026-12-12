"""Tests for garmentbind.py with generated fixture images."""

import hashlib
import io
import os
from pathlib import Path

import pytest
from PIL import Image
from test_c2pa import app11, chunk, store

import garmentbind as gb

PRODUCTS = [
    {
        "product_id": "p0001",
        "role": "garment",
        "display": "ghost_mannequin",
        "garment_type": "dress",
        "description": {
            "en": "red satin slip dress",
            "ja": "赤いサテンのスリップドレス",
            "zh": "红色缎面吊带裙",
        },
        "prompts": {v: f"Show the {v} view of the same dress." for v in gb.VIEWS},
    },
    {
        "product_id": "p0002",
        "role": "accessory",
        "display": "suspended_legs",
        "garment_type": "stockings",
        "description": {
            "en": "black sheer stockings",
            "ja": "黒いシアーストッキング",
            "zh": "黑色透明丝袜",
        },
        "prompts": {v: f"Show the {v} view of the same stockings." for v in gb.VIEWS},
    },
]


def signed_jpeg(size: tuple[int, int]) -> bytes:
    """Embed a structural fixture without a real signature."""
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "JPEG")
    raw = buf.getvalue()
    return raw[:2] + app11(store()) + raw[2:]


def fixture_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (80, 40), "white").save(buf, "PNG")
    raw = buf.getvalue()
    return raw[:33] + chunk(store()) + raw[33:]  # After IHDR


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the maintainer's private denylist and the repository files out of the tests."""
    monkeypatch.delenv("GARMENTBIND_DENYLIST", raising=False)
    monkeypatch.setattr(gb, "tracked_files", lambda: [])


@pytest.fixture
def data(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    for product in PRODUCTS:
        size = (64, 64) if product["role"] == "garment" else (96, 48)
        for view in gb.VIEWS:
            path = root / "images" / product["product_id"] / f"{view}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(signed_jpeg(size))
    (root / "products.jsonl").write_text(gb.dump_jsonl(PRODUCTS), encoding="utf-8")
    assert gb.main(["--data", str(root), "build"]) == 0
    return root


def test_build_writes_one_row_per_view(data: Path) -> None:
    rows = gb.read_jsonl(data / "images" / "metadata.jsonl")
    assert [r["file_name"] for r in rows[:2]] == ["p0001/front.jpg", "p0001/back.jpg"]
    assert len(rows) == len(PRODUCTS) * len(gb.VIEWS)
    side = rows[2]
    assert side["azimuth_deg"] == 90 and side["derived_from"] == "front"
    assert side["text"] == (
        "red satin slip dress, side view, ghost-mannequin product photo on a pure white background"
    )
    assert side["text_zh"] == "红色缎面吊带裙，侧面，纯白背景隐形人台商品图"
    assert gb.main(["--data", str(data), "build", "--check"]) == 0


def test_validate_passes_on_clean_data(data: Path, capsys: pytest.CaptureFixture) -> None:
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    assert "no C2PA manifest" not in capsys.readouterr().err


def test_validate_catches_changed_image(data: Path) -> None:
    (data / "images" / "p0001" / "back.jpg").write_bytes(signed_jpeg((32, 32)))
    assert gb.main(["--data", str(data), "validate", "--images"]) == 1


def test_validate_warns_on_missing_c2pa(data: Path, capsys: pytest.CaptureFixture) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, "JPEG")
    (data / "images" / "p0001" / "front.jpg").write_bytes(buf.getvalue())
    gb.main(["--data", str(data), "build"])
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    assert "p0001/front.jpg: no C2PA manifest" in capsys.readouterr().err


def test_validate_reports_malformed_rows_without_crashing(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    del products[0]["prompts"]
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    (data / "products.jsonl").write_text("{not json\n", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    (data / "products.jsonl").unlink()
    assert gb.main(["--data", str(data), "validate"]) == 1  # images without products
    products[0]["prompts"] = {v: "x" for v in gb.VIEWS}
    products[0]["product_id"] = ["p0001"]
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1


def test_validate_rejects_line_breaks_in_text(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0]["description"]["en"] = "red satin\u2028slip dress"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.read_jsonl(data / "products.jsonl")[0]["description"]["en"].count("\u2028") == 1
    assert gb.main(["--data", str(data), "validate"]) == 1
    for text in ("red satin slip dress\n", "red satin slip dress\r\n", "\nred satin slip dress"):
        products[0]["description"]["en"] = text
        errors = gb.check_products(products)
        assert any("line break" in e for e in errors), (text, errors)


def test_validate_compares_values_as_json(data: Path) -> None:
    path = data / "images" / "metadata.jsonl"
    rows = gb.read_jsonl(path)
    rows[0]["azimuth_deg"] = False
    path.write_text(gb.dump_jsonl(rows), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1


def test_validate_rejects_extra_metadata_keys_and_orphans(data: Path) -> None:
    path = data / "images" / "metadata.jsonl"
    rows = gb.read_jsonl(path)
    rows[0]["source_url"] = "unreviewed"
    path.write_text(gb.dump_jsonl(rows), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    gb.main(["--data", str(data), "build"])
    (data / ".DS_Store").write_bytes(b"x")
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    (data / ".gitattributes").write_text("*.jpg filter=lfs\n", encoding="utf-8")
    cache = data / ".cache" / "huggingface"
    cache.mkdir(parents=True)
    (cache / ".gitignore").write_text("*\n", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    (data / "notes.txt").write_text("x", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate", "--images"]) == 1


def test_validate_rejects_loose_product_ids(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    for bad in ("p0001\n", "p\uff10\uff10\uff10\uff11"):
        products[0]["product_id"] = bad
        errors = gb.check_products(products)
        assert any("bad or duplicate product_id" in e for e in errors), (bad, errors)


def test_validate_catches_stale_metadata(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0]["description"]["en"] = "blue satin slip dress"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    assert gb.main(["--data", str(data), "build", "--check"]) == 1


def test_validate_catches_private_path_and_denylist(data: Path, tmp_path: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    private = "Use /Users/someone/photo.jpg as the source."  # privacy: allow
    products[1]["prompts"]["detail"] = private
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    gb.main(["--data", str(data), "build"])
    assert gb.main(["--data", str(data), "validate"]) == 1
    products[1]["prompts"]["detail"] = "Made for ExampleShop."
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    gb.main(["--data", str(data), "build"])
    assert gb.main(["--data", str(data), "validate"]) == 0
    denylist = tmp_path / "denylist.txt"
    denylist.write_text("exampleshop\n# private terms\n", encoding="utf-8-sig")
    assert gb.main(["--data", str(data), "validate", "--denylist", str(denylist)]) == 1


def test_validate_rejects_bad_product_fields(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0]["garment_type"] = "hat"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1


@pytest.mark.parametrize("key", ["product_id", "role", "display", "garment_type", "ExampleShop"])
def test_product_errors_hide_private_input(
    data: Path, tmp_path: Path, key: str, capsys: pytest.CaptureFixture
) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0][key] = "unexpected" if key == "ExampleShop" else "ExampleShop"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    denylist = tmp_path / "terms"
    denylist.write_text("exampleshop\n", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate", "--denylist", str(denylist)]) == 1
    output = capsys.readouterr()
    assert "products.jsonl line 1" in output.err
    assert "exampleshop" not in (output.out + output.err).lower()


def test_export_t2i_copies_originals_with_captions(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "t2i"
    previous = os.umask(0o022)
    try:
        assert gb.main(["--data", str(data), "export", "t2i", str(out), "--trigger", "gbnd"]) == 0
    finally:
        os.umask(previous)
    assert len(list(out.glob("*.jpg"))) == len(list(out.glob("*.txt"))) == 10
    text = (out / "p0002_front.txt").read_text(encoding="utf-8")
    assert text.startswith("gbnd, black sheer stockings, front view")
    original = data / "images" / "p0002" / "front.jpg"
    assert (out / "p0002_front.jpg").read_bytes() == original.read_bytes()
    assert out.stat().st_mode & 0o777 == 0o755
    assert gb.main(["--data", str(data), "export", "t2i", str(out)]) == 1  # not empty


def test_export_t2i_uses_the_language_separator(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "ja"
    assert (
        gb.main(
            ["--data", str(data), "export", "t2i", str(out), "--lang", "ja", "--trigger", " gbnd "]
        )
        == 0
    )
    assert (out / "p0001_side.txt").read_text(encoding="utf-8").startswith("gbnd、赤いサテン")


def test_export_refuses_bad_targets_and_stale_data(data: Path, tmp_path: Path) -> None:
    assert gb.main(["--data", str(data), "export", "t2i", str(data / "out")]) == 1
    trigger = ["--trigger", "a、b"]
    assert gb.main(["--data", str(data), "export", "t2i", str(tmp_path / "x"), *trigger]) == 1
    (data / "images" / "p0002" / "side.jpg").unlink()
    out = tmp_path / "partial"
    assert gb.main(["--data", str(data), "export", "t2i", str(out)]) == 1
    assert not out.exists()


def test_export_edit_pairs_front_with_other_views(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "edit"
    assert gb.main(["--data", str(data), "export", "edit", str(out), "--square-png"]) == 0
    targets = sorted(p.name for p in (out / "target").glob("*.png"))
    controls = sorted(p.name for p in (out / "control").glob("*.png"))
    assert targets == controls and len(targets) == 8
    assert "p0001_front.png" not in targets
    with Image.open(out / "control" / "p0002_back.png") as im:
        assert im.size == (1024, 1024)
    pairs = gb.read_jsonl(out / "pairs.jsonl")
    assert len(pairs) == 8
    assert pairs[0]["caption"] == "Show the back view of the same dress."
    assert pairs[0]["image_path"] == "target/p0001_back.png"
    assert pairs[0]["control_path"] == "control/p0001_back.png"
    assert (out / pairs[0]["control_path"]).is_file()


@pytest.mark.parametrize("name", sorted(gb.DATA_FILES))
def test_privacy_covers_external_public_files(data: Path, tmp_path: Path, name: str) -> None:
    denylist = tmp_path / "exclude.txt"
    denylist.write_text("unlistedExample\n", encoding="utf-8")
    (data / name).write_text('{"value":"UnlistedExample"}\n', encoding="utf-8")
    errors, _ = gb.check_privacy(data, str(denylist))
    assert errors == [f"data/{name}:1: private path or denylisted term"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("width", 0),
        ("width", True),
        ("width", 64.0),
        ("width", "64"),
        ("height", -1),
        ("height", False),
        ("height", None),
        ("sha256", 1),
        ("sha256", "f" * 63),
        ("sha256", "a" * 65),
        ("sha256", "A" * 64),
        ("sha256", "g" * 64),
        ("sha256", "a" * 64 + "\n"),
    ],
)
def test_default_validate_checks_image_fields(
    data: Path, key: str, value: object, capsys: pytest.CaptureFixture
) -> None:
    path = data / "images" / "metadata.jsonl"
    rows = gb.read_jsonl(path)
    rows[0][key] = value
    path.write_text(gb.dump_jsonl(rows), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    assert key in capsys.readouterr().err


@pytest.mark.parametrize("name", ["products.jsonl", "images/metadata.jsonl"])
def test_jsonl_failures_include_context(
    data: Path, name: str, capsys: pytest.CaptureFixture
) -> None:
    path = data / name
    path.write_bytes(b"\xff")
    with pytest.raises(gb.DataError, match=path.name) as err:
        gb.read_jsonl(path)
    assert isinstance(err.value.__cause__, UnicodeDecodeError)
    assert gb.main(["--data", str(data), "validate"]) == 1
    assert f"FAIL cannot read {path.name}" in capsys.readouterr().err
    path.unlink()
    path.mkdir()
    with pytest.raises(gb.DataError, match=path.name) as err:
        gb.read_jsonl(path)
    assert isinstance(err.value.__cause__, OSError)


def test_build_check_requires_a_file_even_if_empty(
    data: Path, capsys: pytest.CaptureFixture
) -> None:
    (data / "products.jsonl").write_bytes(b"")
    (data / "images" / "metadata.jsonl").unlink()
    args = ["--data", str(data), "build"]
    assert gb.main([*args, "--check"]) == 1
    assert "metadata.jsonl is missing" in capsys.readouterr().err
    assert gb.main(args) == 0
    assert gb.main([*args, "--check"]) == 0


def test_cli_handles_denylist_and_build_io_errors(
    data: Path, capsys: pytest.CaptureFixture
) -> None:
    args = ["--data", str(data)]
    assert gb.main([*args, "validate", "--denylist", str(data / "missing")]) == 1
    path = data / "images" / "metadata.jsonl"
    path.write_bytes(b"\xff")
    assert gb.main([*args, "build", "--check"]) == 1
    path.unlink()
    path.mkdir()
    assert gb.main([*args, "build"]) == 1
    output = capsys.readouterr()
    assert output.err.count("FAIL ") == output.out.count("FAILED:") == 3


def test_export_io_failure_leaves_no_partial_files(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    def fail(dst: Path, blob: bytes) -> None:
        raise OSError("write failure")

    monkeypatch.setattr(Path, "write_bytes", fail)
    out = tmp_path / "incomplete"
    assert gb.main(["--data", str(data), "export", "edit", str(out)]) == 1
    assert "FAIL write failure" in capsys.readouterr().err
    assert not out.exists() and not list(tmp_path.glob(".incomplete-*"))


@pytest.mark.parametrize("break_char", ["\r", "\n", "\v", "\f", "\x1c", "\x85", "\u2028", "\u2029"])
def test_trigger_rejects_trailing_line_breaks(data: Path, tmp_path: Path, break_char: str) -> None:
    out = tmp_path / "invalid"
    args = ["--data", str(data), "export", "edit", str(out), "--trigger", "tag" + break_char]
    assert gb.main(args) == 1
    assert not out.exists()


@pytest.mark.parametrize(
    "problem", ["missing", "duplicate", "wrong case", "png as jpg", "jpg as png"]
)
def test_invalid_views_stop_build_validation_and_export(
    data: Path, tmp_path: Path, problem: str, capsys: pytest.CaptureFixture
) -> None:
    jpg = data / "images" / "p0001" / "front.jpg"
    png = jpg.with_suffix(".png")
    if problem == "missing":
        jpg.unlink()
    elif problem == "duplicate":
        png.write_bytes(fixture_png())
    elif problem == "wrong case":
        jpg.rename(jpg.with_suffix(".JpG"))
    elif problem == "png as jpg":
        jpg.write_bytes(fixture_png())
    else:
        jpg.rename(png)
    args = ["--data", str(data)]
    if " as " not in problem:
        assert gb.main([*args, "validate"]) == 1
    for command in (["build"], ["validate", "--images"], ["export", "t2i", str(tmp_path / "x")]):
        assert gb.main([*args, *command]) == 1
        if " as " in problem:
            assert "found " in capsys.readouterr().err
    assert not (tmp_path / "x").exists()


def test_mixed_formats_keep_real_paths_and_bytes(
    data: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    args = ["--data", str(data)]
    for name in ("p0001/front.jpg", "p0002/back.jpg"):
        original = data / "images" / name
        original.unlink()
        original.with_suffix(".png").write_bytes(fixture_png())
    assert gb.main([*args, "validate"]) == 1  # Stale JPEG paths
    assert gb.main([*args, "build"]) == 0
    assert gb.main([*args, "build", "--check"]) == 0
    assert gb.main([*args, "validate"]) == 0
    assert gb.main([*args, "validate", "--images"]) == 0
    assert "no C2PA manifest" not in capsys.readouterr().err
    rows = gb.read_jsonl(data / "images" / "metadata.jsonl")
    assert (rows[0]["width"], rows[0]["height"]) == (80, 40)
    t2i, edit = tmp_path / "t2i", tmp_path / "edit"
    assert gb.main([*args, "export", "t2i", str(t2i)]) == 0
    assert gb.main([*args, "export", "edit", str(edit)]) == 0
    pairs = gb.read_jsonl(edit / "pairs.jsonl")
    assert len(pairs) == 8
    for index, pid, target, front in ((0, "p0001", ".jpg", ".png"), (4, "p0002", ".png", ".jpg")):
        stem = pid + "_back"
        assert pairs[index]["image_path"] == "target/" + stem + target
        assert pairs[index]["control_path"] == "control/" + stem + front
        for key, name in (("image_path", "back" + target), ("control_path", "front" + front)):
            expected = (data / "images" / pid / name).read_bytes()
            assert (edit / pairs[index][key]).read_bytes() == expected
            assert (t2i / (pid + "_" + name)).read_bytes() == expected
            assert (t2i / (pid + "_" + name)).with_suffix(".txt").is_file()
    square = tmp_path / "square"
    assert gb.main([*args, "export", "edit", str(square), "--square-png"]) == 0
    with Image.open(square / "control" / "p0001_back.png") as im:
        assert im.size == (1024, 1024)
    assert (data / "images" / "p0001" / "front.png").read_bytes() == fixture_png()


def test_oversized_json_number_has_context(data: Path, capsys: pytest.CaptureFixture) -> None:
    (data / "products.jsonl").write_text('{"n":' + "1" * 5000 + "}\n", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    assert "products.jsonl line 1" in capsys.readouterr().err
    assert gb.check_privacy(data, None) == ([], [])


@pytest.mark.parametrize("palette", [False, True])
def test_square_png_flattens_transparency_on_white(tmp_path: Path, palette: bool) -> None:
    src, dst = tmp_path / "input.png", tmp_path / "output.png"
    im = Image.new("RGBA", (2, 2), (0, 0, 0, 0))
    im.putpixel((0, 0), (255, 0, 0, 128))
    if palette:
        im = im.convert("P")
    im.save(src)
    gb.square_png(src, dst, size=2)
    with Image.open(dst) as result:
        assert result.getpixel((1, 1)) == (255, 255, 255)
        assert result.getpixel((0, 0)) == (255, 127, 127)


def replace_front_png_with_matching_digest(data: Path, damaged: bytes) -> None:
    (data / "images" / "p0001" / "front.png").write_bytes(damaged)
    metadata = data / "images" / "metadata.jsonl"
    rows = gb.read_jsonl(metadata)
    rows[0]["sha256"] = hashlib.sha256(damaged).hexdigest()
    metadata.write_text(gb.dump_jsonl(rows), encoding="utf-8")


def test_bad_png_chunks_report_failures(
    data: Path, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    from PIL import PngImagePlugin

    args = ["--data", str(data)]
    raw = fixture_png()
    install_front_png(data, raw)
    png = data / "images" / "p0001" / "front.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("Description", "x" * (PngImagePlugin.MAX_TEXT_CHUNK + 1), zip=True)
    Image.new("RGB", (2, 2)).save(png, pnginfo=info)
    assert gb.main([*args, "build"]) == 1
    capsys.readouterr()
    damaged = raw[:-12] + chunk(b"key\0\x01", b"zTXt") + raw[-12:]
    replace_front_png_with_matching_digest(data, damaged)
    assert gb.main([*args, "validate"]) == 0
    for command in (["validate", "--images"], ["export", "edit", str(tmp_path / "out")]):
        assert gb.main([*args, *command]) == 1
        assert "front.png: cannot decode" in capsys.readouterr().err


@pytest.mark.parametrize("link", ["hardlink_to", "symlink_to"])
def test_build_replaces_link_without_overwriting_source(data: Path, link: str) -> None:
    path = data / "images" / "metadata.jsonl"
    source = data / "products.jsonl"
    original, expected = source.read_bytes(), path.read_bytes()
    path.unlink()
    getattr(path, link)(source)
    assert gb.main(["--data", str(data), "build"]) == 0
    assert source.read_bytes() == original
    assert not path.samefile(source)
    assert path.read_bytes() == expected


def test_build_preserves_metadata_on_write_failure(
    data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = data / "images"
    path = folder / "metadata.jsonl"
    original, entries = path.read_bytes(), set(folder.iterdir())

    def fail(target: Path, *args, **kwargs) -> None:
        target.write_bytes(b"partial")
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", fail)
    assert gb.main(["--data", str(data), "build"]) == 1
    assert path.read_bytes() == original
    assert set(folder.iterdir()) == entries


@pytest.mark.parametrize("contents", ["", " \n  # comment only\n"])
def test_reject_inactive_denylist(
    data: Path, tmp_path: Path, contents: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    denylist = tmp_path / "denylist"
    denylist.write_text(contents, encoding="utf-8")
    monkeypatch.setenv("GARMENTBIND_DENYLIST", str(denylist))
    args = ["--data", str(data), "validate"]
    assert gb.main(args) == 1
    assert gb.main([*args, "--denylist", str(denylist)]) == 1


@pytest.mark.parametrize(
    ("name", "key", "duplicate"),
    [
        ("products.jsonl", "product_id", "product_id"),
        ("products.jsonl", "front", r"fr\u006fnt"),
        ("images/metadata.jsonl", "width", "width"),
    ],
)
def test_reject_duplicate_keys(
    data: Path, tmp_path: Path, name: str, key: str, duplicate: str
) -> None:
    path = data / name
    text = path.read_text(encoding="utf-8")
    marker = f'"{key}":'
    shadow = rf'"{duplicate}":"\u0045xampleShop",'
    path.write_text(text.replace(marker, shadow + marker, 1), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    denylist = tmp_path / "denylist"
    denylist.write_text("ExampleShop", encoding="utf-8")
    errors, _ = gb.check_privacy(data, str(denylist))
    assert len(errors) == 1 and f"{name}:1" in errors[0]


@pytest.mark.parametrize("name", ["images", "images/p0001"])
def test_reject_directory_links(data: Path, tmp_path: Path, name: str) -> None:
    folder = data / name
    target = folder.rename(tmp_path / "external")
    folder.symlink_to(target, target_is_directory=True)
    args = ["--data", str(data)]
    assert gb.main([*args, "build"]) == 1
    assert gb.main([*args, "validate", "--images"]) == 1
    assert gb.main([*args, "export", "edit", str(tmp_path / "out")]) == 1


def test_export_rejects_dataset_alias(data: Path, tmp_path: Path) -> None:
    alias = tmp_path / "DATA"
    if not alias.exists():  # Case-sensitive file system
        alias.symlink_to(data, target_is_directory=True)
    assert alias.samefile(data)
    out = alias / "missing" / "edit"
    assert gb.main(["--data", str(data), "export", "edit", str(out)]) == 1
    assert not out.parent.exists()


def test_export_uses_validated_rows(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = gb.read_jsonl
    reads = 0

    def read_once(path: Path) -> list[dict]:
        nonlocal reads
        if path.name == "metadata.jsonl":
            reads += 1
            if reads > 1:
                return []
        return read(path)

    monkeypatch.setattr(gb, "read_jsonl", read_once)
    out = tmp_path / "edit"
    assert gb.main(["--data", str(data), "export", "edit", str(out)]) == 0
    assert reads == 1
    assert len(read(out / "pairs.jsonl")) == 8


@pytest.mark.parametrize("suffix", [".jpg", ".png"])
def test_square_export_applies_orientation(data: Path, tmp_path: Path, suffix: str) -> None:
    front = data / "images" / "p0001" / "front.jpg"
    front.unlink()
    src = front.with_suffix(suffix)
    image = Image.new("RGB", (32, 16), "red")
    image.paste("blue", (16, 0, 32, 16))
    exif = Image.Exif()
    exif[274] = 6  # Rotate 90 degrees clockwise.
    image.save(src, exif=exif)
    original = src.read_bytes()
    args = ["--data", str(data)]
    assert gb.main([*args, "build"]) == 0
    out = tmp_path / "square"
    assert gb.main([*args, "export", "t2i", str(out), "--square-png"]) == 0
    assert src.read_bytes() == original
    with Image.open(out / "p0001_front.png") as result:
        assert result.getpixel((512, 128)) == pytest.approx((255, 0, 0), abs=5)
        assert result.getpixel((512, 896)) == pytest.approx((0, 0, 255), abs=5)


def test_validate_requires_data_directory(tmp_path: Path) -> None:
    root = tmp_path / "data"
    args = ["--data", str(root), "validate", "--images"]
    assert gb.main(args) == 1
    assert gb.main([*args, "--load"]) == 1
    root.touch()
    assert gb.main(args) == 1
    assert gb.main([*args, "--load"]) == 1
    root.unlink()
    root.mkdir()
    (root / "README.md").touch()
    assert gb.main(args) == 0  # Clean checkout with only the dataset card
    assert gb.main([*args, "--load"]) == 1


@pytest.mark.parametrize("name", ["docs/ExampleShop.md", "ExampleShop/guide.md"])
def test_denylist_checks_relative_names_without_disclosure(
    data: Path,
    tmp_path: Path,
    name: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    root = tmp_path / "ExampleShop-local"
    file = root / name
    file.parent.mkdir(parents=True)
    file.touch()
    denylist = tmp_path / "denylist"
    denylist.write_text("exampleshop\n", encoding="utf-8")
    monkeypatch.setattr(gb, "ROOT", root)
    monkeypatch.setattr(gb, "tracked_files", lambda: [file])
    args = ["--data", str(data), "validate", "--denylist", str(denylist)]
    assert gb.main(args) == 1
    result = capsys.readouterr()
    assert "exampleshop" not in (result.out + result.err).lower()
    file = file.rename(root / "guide.md")
    assert gb.main(args) == 0


def install_front_png(data: Path, blob: bytes) -> None:
    front = data / "images" / "p0001" / "front.jpg"
    front.unlink()
    front.with_suffix(".png").write_bytes(blob)
    assert gb.main(["--data", str(data), "build"]) == 0


@pytest.mark.parametrize("damage", ["idat_crc", "missing_iend", "missing_idat"])
def test_png_integrity(data: Path, tmp_path: Path, damage: str) -> None:
    raw = fixture_png()
    install_front_png(data, raw)
    # The IDAT checksum ends immediately before the 12-byte IEND chunk.
    bad_crc = raw[:-13] + bytes([raw[-13] ^ 1]) + raw[-12:]
    damaged = {
        "idat_crc": bad_crc,
        "missing_iend": raw[:-12],
        "missing_idat": raw[:33] + gb.PNG_END,
    }[damage]
    # A matching digest cannot prove that the PNG structure is intact.
    replace_front_png_with_matching_digest(data, damaged)
    args = ["--data", str(data)]
    assert gb.main([*args, "validate", "--images"]) == 1
    assert gb.main([*args, "export", "t2i", str(tmp_path / "out")]) == 1
    assert not (tmp_path / "out").exists()
    assert gb.main([*args, "build"]) == 1


@pytest.mark.parametrize("options", [[], ["--square-png"]])
def test_export_rejects_image_swap(
    data: Path, tmp_path: Path, options: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    check = gb.check_metadata

    def swap(*args, **kwargs):
        errors, warnings = check(*args, **kwargs)
        assert not errors
        Image.new("RGB", (64, 64), "blue").save(data / "images" / "p0001" / "front.jpg")
        return errors, warnings

    monkeypatch.setattr(gb, "check_metadata", swap)
    out = tmp_path / "edit"
    assert gb.main(["--data", str(data), "export", "edit", str(out), *options]) == 1
    assert not out.exists() and not list(tmp_path.glob(".edit-*"))


def test_square_canvas_is_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src, dst = tmp_path / "input.png", tmp_path / "output.png"
    Image.new("RGB", (4096, 1), "black").save(src)
    new = Image.new

    def bounded(mode, size, *args, **kwargs):
        assert max(size) <= 32
        return new(mode, size, *args, **kwargs)

    monkeypatch.setattr(Image, "new", bounded)
    gb.square_png(src, dst, size=32)
    with Image.open(dst) as im:
        assert im.size == (32, 32)
        assert im.getextrema() == ((0, 255),) * 3


@pytest.mark.parametrize("header", [b"broken TIFF header", b"II\x2a\x00"])
def test_square_export_reports_bad_exif(
    data: Path, tmp_path: Path, capsys: pytest.CaptureFixture, header: bytes
) -> None:
    raw = fixture_png()
    install_front_png(data, raw[:33] + chunk(header, b"eXIf") + raw[33:])
    out = tmp_path / "square"
    assert gb.main(["--data", str(data), "export", "t2i", str(out), "--square-png"]) == 1
    assert "front.png" in capsys.readouterr().err
    assert not out.exists()
