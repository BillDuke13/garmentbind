# garmentbind

garmentbind binds women's lingerie products to multi-view reference images and multilingual prompts. It includes a dataset for text-to-image, image-edit, and text-to-video training and a command-line tool that builds, validates, and exports it.

> **Content notice:** the dataset covers women's lingerie. It shows garments only, on a ghost mannequin or invisible leg forms, with no person in any image. The Hub release will be gated to adults.
>
> **Status:** the tooling in this repository is public under Apache-2.0. The data (images and JSONL files) will be published on the Hugging Face Hub at `billduke13/garmentbind` after its license is settled. This repository does not contain images.

## The dataset

- 90 products: 84 garments and 6 legwear accessories.
- 5 views per product: `front`, `back`, `side`, `angle45`, `detail`. 450 images in total.
- Per image: captions in English, Japanese, and Chinese, and the exact image-edit prompt that produced the view.
- Per product: role, display style, garment type, description in three languages, and the five edit prompts.

The dataset card in [`data/README.md`](data/README.md) gives the schema, the creation process, the limitations, and the takedown policy.

## Quick start

Requirements: [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run garmentbind.py validate --images      # schema, metadata, hashes, C2PA, privacy
uv run --group load garmentbind.py validate --load   # also load the dataset with datasets
uv run garmentbind.py build                  # after you edit data/products.jsonl
uv run garmentbind.py export t2i exports/t2i --lang en --trigger gbnd
uv run garmentbind.py export edit exports/edit
```

Place `products.jsonl`, `images/metadata.jsonl`, and the product folders in `data/`. Each view needs exactly one original file at `images/<product_id>/<view>.jpg` or `images/<product_id>/<view>.png`. Use lowercase names and keep the image folders in the dataset. Directory symlinks can cause uploads to omit images, so the toolkit rejects them. The extension must match the encoding.

Without dataset files, `validate` checks the repository files only and prints a warning. Set `GARMENTBIND_DENYLIST` to a file of private terms, one per line. A configured file must contain at least one nonblank, noncomment line. The scan includes the dataset card, license, `.gitattributes`, and both JSONL files, including when you select an external folder with `--data`.

## Data model

`data/products.jsonl` is the only hand-edited file. `build` turns it into `data/images/metadata.jsonl`, one row per image, in the Hugging Face ImageFolder layout. Each caption is the product description, a view phrase, and a display phrase. Example (synthetic):

```text
red satin slip dress, side view, ghost-mannequin product photo on a pure white background
```

`build` records the actual path in the [ImageFolder](https://huggingface.co/docs/datasets/image_dataset) field `file_name`. It replaces the metadata file atomically. JSON objects must have unique keys. Use `build --check` to check for a missing or stale file without writing it. Use `validate --load` to verify that the loader retains the product records and binds each image to the correct view, captions, and edit prompt.

`validate` checks the paths, text, positive integer dimensions, and lowercase SHA-256 format. With `--images`, it also decodes each file, compares its encoding, dimensions, and digest, and flags unlisted files. It warns if it cannot identify a [C2PA manifest store](https://spec.c2pa.org/specifications/specifications/2.5/specs/C2PA_Specification.html) in JPEG APP11 segments or a PNG `caBX` chunk. This structural check does not authenticate the claims or verify signatures.

Captions carry no trigger word. Add one at export time with `--trigger`.

## Exports

| Command | Output | Use with |
|---|---|---|
| `export t2i OUT` | `OUT/<product_id>_<view>.<ext>` and a `.txt` caption with the same stem | kohya-ss sd-scripts, ostris ai-toolkit, diffusion-pipe, musubi-tuner, SimpleTuner (`caption_strategy: textfile`), and video trainers that accept still images as one-frame samples |
| `export edit OUT` | A target and its `.txt` prompt in `OUT/target/`, the front view with the same stem in `OUT/control/`, and `OUT/pairs.jsonl` (`image_path`, `control_path`, `caption`) | ai-toolkit (`folder_path` and `control_path`), musubi-tuner (`image_directory` and `control_directory`, or the JSONL file), SimpleTuner edit datasets, diffusion-pipe FLUX.1 Kontext and Qwen-Image-Edit |

Options:

- `--lang en|ja|zh` selects the caption language for `t2i`.
- `--trigger WORD` prepends a trigger word to every caption. Omit commas, caption separators, and line breaks.
- For kohya-ss sd-scripts, set `caption_extension = ".txt"` in the dataset config.
- Paths in `pairs.jsonl` are relative to the export folder. Extensions can differ within a pair, as in `target/p0001_back.png` and `control/p0001_back.jpg`. Start the trainer from the export folder or prefix the paths.
- `--square-png` pads every image onto a white canvas and resizes it to a 1024×1024 PNG. Use it when a trainer needs square images or matching control and target sizes. The PNG copies drop the C2PA manifest, so keep them as local training copies.

By default, exports copy the original JPEG or PNG bytes and retain the original extension and embedded manifest. Keep exports local. Do not publish them. `export` refuses a folder inside the dataset and stops before writing when the dataset fails its checks.

## How the images were made

The dataset contains 345 original JPEGs from Grok Imagine and 105 original PNGs from OpenAI image generation. All 450 images carry a recognizable C2PA manifest store. Image sizes vary from view to view. Read `width` and `height` in the metadata for the exact dimensions.

Most front views began as edits of product photos. The other four views use the corresponding front view as their reference. The [dataset card](data/README.md#dataset-creation) describes the references, replacement process, and remaining limitations. The dataset excludes the product photos.

## Development

```sh
./verify.sh
```

Install Git and Gitleaks for the integration tests. `verify.sh` checks the lockfile, runs Ruff, pytest, and `garmentbind.py validate --images`, then scans Git history with Gitleaks. It includes merge diffs against the first parent. Without `upstream/main`, it scans all refs. [`AGENTS.md`](AGENTS.md) lists the repository rules.

## License

The code and documentation in this repository are licensed under the [Apache License 2.0](LICENSE). The dataset files are not licensed for redistribution yet. See [`data/LICENSE`](data/LICENSE).
