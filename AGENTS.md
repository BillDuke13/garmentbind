# AGENTS.md

garmentbind binds women's lingerie products to multi-view reference images and multilingual prompts. One script, `garmentbind.py`, builds the image metadata, validates the dataset, and exports trainer folders.

## Verify

```sh
./verify.sh
```

It runs the lockfile check, ruff format and lint, pytest, `garmentbind.py validate --images`, and gitleaks. Run it in a clean worktree at the head commit before a pull request. A clean worktree has no dataset files, so also run `uv run --group load garmentbind.py validate --images --load` with `GARMENTBIND_DENYLIST` set in the main checkout, where the data is.

## Layout

- `garmentbind.py`: `build`, `validate`, `export t2i`, `export edit`.
- `tests/`: pytest suite with generated fixture images.
- `data/`: the Hugging Face dataset repository root. Git tracks only `data/README.md` (the dataset card) and `data/LICENSE`. `products.jsonl`, `images/metadata.jsonl`, and the images live on the Hub.

## Rules

- `data/products.jsonl` is the only hand-edited data file. Run `uv run garmentbind.py build` after every edit; never edit `data/images/metadata.jsonl` by hand.
- Keep every image as the original generator output. Do not re-encode, resize, or strip metadata: the files carry C2PA provenance.
- Never commit images or dataset JSONL files to git.
- Public text (code, docs, commits, pull requests) uses American English. Describe the category as women's lingerie and the sources as product photos. Do not name where the products come from.
- Before every push and every Hub upload, run `uv run garmentbind.py validate --images` with `GARMENTBIND_DENYLIST` set to the maintainers' private denylist file. CI does not have that file, so CI is not the privacy gate.
- Uploading data to the Hub, changing the data license, and publishing a release need the owner's approval.
