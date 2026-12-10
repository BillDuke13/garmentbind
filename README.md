# garmentbind

garmentbind binds women's lingerie products to multi-view reference images and multilingual prompts. It is a dataset for text-to-image, image-edit, and text-to-video training, plus one small script that builds, validates, and exports it.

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

Place the dataset files in `data/` first (`products.jsonl`, `images/metadata.jsonl`, `images/<product_id>/<view>.jpg`). Without them, `validate` checks the repository files only and prints a warning. Set `GARMENTBIND_DENYLIST` to a file of private terms, one per line, to add them to the privacy scan.

## Data model

`data/products.jsonl` is the only hand-edited file. `build` turns it into `data/images/metadata.jsonl`, one row per image, in the Hugging Face ImageFolder layout. Each caption is the product description, a view phrase, and a display phrase. Example (synthetic):

```text
red satin slip dress, side view, ghost-mannequin product photo on a pure white background
```

Captions carry no trigger word. Add one at export time with `--trigger`.

## Exports

| Command | Output | Use with |
|---|---|---|
| `export t2i OUT` | `OUT/<product_id>_<view>.jpg` and a `.txt` caption with the same stem | kohya-ss sd-scripts, ostris ai-toolkit, diffusion-pipe, musubi-tuner, SimpleTuner (`caption_strategy: textfile`); video trainers that accept still images as one-frame samples |
| `export edit OUT` | `OUT/target/<product_id>_<view>.jpg` with the edit prompt as `.txt`, `OUT/control/<product_id>_<view>.jpg` (the front view under the same name), and `OUT/pairs.jsonl` (`image_path`, `control_path`, `caption`) | ai-toolkit (`folder_path` and `control_path`), musubi-tuner (`image_directory` and `control_directory`, or the JSONL file), SimpleTuner edit datasets, diffusion-pipe FLUX.1 Kontext and Qwen-Image-Edit |

Options:

- `--lang en|ja|zh` selects the caption language for `t2i`.
- `--trigger WORD` prepends a trigger word to every caption.
- For kohya-ss sd-scripts, set `caption_extension = ".txt"` in the dataset config.
- Paths in `pairs.jsonl` are relative to the export folder. Start the trainer from that folder, or prefix the paths.
- `--square-png` pads every image onto a white canvas and resizes it to a 1024×1024 PNG. Use it when a trainer needs square images or matching control and target sizes. The PNG copies drop the C2PA manifest, so keep them as local training copies.

Without `--square-png`, exports copy the original JPEG bytes, so the C2PA manifest stays intact. Export folders are local training copies: do not publish them. `export` refuses a folder inside `data/` and stops before writing when the dataset fails its checks.

## How the images were made

Every image was generated with Grok Imagine. In general, the front view is an image edit of a product photo that removes the person and the background, the other four views are edits of the generated front view, and the files are the unmodified generator outputs with their C2PA manifests. The dataset card documents the exceptions. The product photos are not part of the dataset. Created with Grok.

## Development

```sh
./verify.sh
```

`verify.sh` runs the lockfile check, ruff, pytest, `garmentbind.py validate --images`, and gitleaks. [`AGENTS.md`](AGENTS.md) lists the repository rules.

## License

The code and documentation in this repository are licensed under the [Apache License 2.0](LICENSE). The dataset files are not licensed for redistribution yet. See [`data/LICENSE`](data/LICENSE).
