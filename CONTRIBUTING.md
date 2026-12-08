# Contributing

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and clone
the repository. Most development does not require a GPU:

```sh
uv sync
uv run pytest
node scripts/test_eye_warp.mjs
uv run --with playwright playwright install chromium
uv run --with playwright python scripts/verify_ui.py
```

The UI checks use a deterministic test model. Use `uv run --extra model look-here`
for real corrections, and `scripts/verify_model.py` to check real output and
pixel preservation. See the README for hardware requirements.

Keep changes focused. For queue changes, check ordering, failure recovery,
cancellation, and clear-waiting behavior. For image changes, verify the actual
export, original resolution, and unchanged pixels outside the selected eyes.
For UI changes, exercise zoomed selection, manual dragging, undo, and download.

Do not commit personal photos, model weights, credentials, local GPU libraries,
or generated artifacts. Synthetic fixtures and clearly licensed examples are
welcome. Include the checks you ran when opening a pull request.
