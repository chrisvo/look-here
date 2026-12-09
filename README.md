# Look here

A small self-hosted web app for making eyes in a photo look toward the camera.

Upload a photo, click the center of each eye, and choose **Look at camera**.
Compare with the original and download a full-resolution PNG. Drag either eye
marker to adjust it, or choose **Reselect eyes** to start again. You can also use
the arrow keys and Enter on the photo to place the markers.

Corrections enter a shared queue and run one at a time. See what is running,
your waiting position, and generation progress. **Clear waiting** cancels all
waiting corrections on the server while the running correction finishes.
You can also cancel just your own waiting photo.

## Example photos

Choose one of the three **Or try an example** thumbnails to load a public-domain
portrait with adjustable eye markers already placed. No upload or external photo
service is needed. The bundled examples are CC0 photographs sourced from
Wikimedia Commons, with authors and source links listed under **Photo credits**
in the app and in [the example credits](src/look_here/static/examples/CREDITS.md).

The examples are resized public-source photos. They do not include personal
uploads, and their CC0 status is recorded separately from the application's MIT
license. Regenerate them with `uv run python scripts/fetch_examples.py`.

Use **+** and **−** above the photo to zoom in up to 800%, and **Fit** to show
the whole photo again. Toggle **Move photo** to pan by dragging, then toggle it
off to place or adjust eye markers. Zoom also works on the corrected photo
and when comparing with the original. With the photo focused, use `+`, `-`,
and `0` for zoom and fit. Ctrl+scroll or a trackpad pinch zooms at the pointer.
Zoom changes only the view; selections and downloads retain their original
image coordinates and resolution.

If the result is close but does not make direct eye contact, open **Fine-tune
eye contact** under the result. Nudge the gaze left/right or up/down, then select
**Update gaze**. Adjustments start from the original photo and retain the same
random seed so you can compare the direction change. **Try again** generates a
different variation at the current gaze target. The default target is centered;
the model does not guarantee exact eye contact for every face or head pose.

For a faster manual adjustment, hold the mouse button over an eye in the
corrected photo and drag it a little. The eye moves while you drag, without
calling the AI model. Release to keep the change, or press Escape to cancel.
Dragging either eye moves both eyes together by default, with small bounded
nudges to reduce accidental mismatched gaze. If one eye needs a separate fix,
open **Fine-tune eye contact** and uncheck **Move both eyes together when
dragging**. Use **Undo drag** to undo the most recent drag.
This also works while zoomed in. Turn off **Move photo** to adjust eyes.

Manual dragging uses a small local pixel warp. It is best for subtle changes;
large moves can stretch the eye. Downloads keep the full image dimensions.
Running another AI correction replaces the manual edits with a new result.
Linked dragging preserves the relationship between the eyes; it does not
automatically detect or correct an existing mismatch in the AI-generated gaze.

## Run

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run:

```sh
git clone https://github.com/chrisvo/look-here.git
cd look-here
uv run --extra model look-here
```

Open **http://127.0.0.1:7860**. The app needs Python 3.12 or 3.13 and an NVIDIA
GPU. The base model's published requirement is approximately 13 GB of VRAM;
this app enables CPU offloading to reduce GPU memory use. Allow about 20 GB
of disk space for model weights and additional space for Python dependencies.
The first correction downloads the weights from Hugging Face and loads them.
Later corrections reuse the loaded model. Photos are uploaded to the machine
running the app for processing and are never sent to Hugging Face or another
image service. Only the server needs a GPU; other devices use a web browser.

To run the editor without installing the AI dependencies:

```sh
uv run look-here
```

Upload and selection work in this mode; correction explains that the model
dependencies need to be installed. There is no simulated correction mode.

To use a different port:

```sh
uv run --extra model look-here --port 7861
```

## Network access

Choose the interface to listen on with `--host`. The default, `127.0.0.1`,
accepts connections from this machine only. To listen on all IPv4 interfaces:

```sh
uv run --extra model look-here --host 0.0.0.0 --port 7860
```

On another device, open `http://SERVER_IP:7860`, replacing `SERVER_IP` with the
server's reachable IP address. `0.0.0.0` is a bind address, not the address to
enter in the browser. You can also bind to a specific LAN or VPN interface
by passing its IP address as `--host`.

For service or container configuration, the same settings are available as
environment variables. Command-line flags take precedence:

```sh
LOOK_HERE_HOST=0.0.0.0 LOOK_HERE_PORT=7860 uv run --extra model look-here
```

The server runs one correction at a time and accepts up to eight waiting photos.
The queue is shared across connected devices; **Clear waiting** affects all
waiting photos. Run one server process so it owns one GPU queue.
Network access depends on the server's routing and
firewall. The app serves HTTP without built-in authentication. For a public
deployment, put it behind an HTTPS reverse proxy with access control.

## How it works

- The two clicks select the eyes of one person, including in a group photo.
- The app crops a face region around those eyes for context and runs
  [FLUX.2 Klein 4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B)
  with Eric Venti's
  [Eyes Direction LoRA](https://huggingface.co/eric-venti-seeds/Eyes_Direction_Lora_Flux2Klein4B).
- A separate reference image with a centered red dot requests camera-directed
  gaze. The reference follows the author's documented geometry. It is not
  drawn on your photo.
- Only the two feathered eye selections are blended back into the original.
  Pixels outside the selections are copied exactly, and the PNG keeps the
  original dimensions and alpha channel, after applying EXIF orientation.

The model can change eye shape, color, or texture. Small eyes, strong head turns,
glasses, and occlusion need visual inspection. This is a first version with
elliptical selections, not automatic eyelid segmentation. It does not open
closed eyes or rotate heads as a separate feature. Input is limited to still
JPG, PNG, and WebP photos, up to 20 MB and 25 megapixels. Exports omit source
metadata and color profiles; use sRGB photos for predictable color.

The app keeps no permanent photo library. Queued uploads stay in memory until
they finish or are cancelled. Results are available for up to ten minutes,
with a limit of 12 completed jobs and 128 MB of result data. Older results may
expire sooner to stay within those limits. The queue and results are lost on
server restart. Uploads may use temporary storage while the request is read;
those temporary files are closed before the photo enters the queue.
Your browser holds the current photo and result until you
replace them or close the tab. The server's bind address and port are configurable;
it listens on localhost by default.

The public queue lists anonymous correction numbers, status, and progress.
Result URLs contain random tokens that are only returned to the submitting
client. Filenames and photos are not exposed in the shared queue.

## API

`POST /api/jobs` accepts multipart fields `photo` and `selection`, where selection
is JSON containing two normalized `eyes` coordinates, an optional normalized
`target`, and an optional integer `seed`. It returns HTTP 202 with a job `id`.
Poll `GET /api/jobs/{id}` until `status` is `done`, then retrieve the full-resolution
PNG at `GET /api/jobs/{id}/result`. Failed jobs include an error message.

`GET /api/queue` shows shared activity. `DELETE /api/queue` clears waiting jobs,
and `DELETE /api/jobs/{id}` cancels one waiting job. Running jobs finish normally.

## Development and checks

```sh
uv run pytest
node scripts/test_eye_warp.mjs
uv run --with playwright python scripts/verify_ui.py
```

The browser check uses a local Chrome/Chromium installation or a Playwright
browser installed with `uv run --with playwright playwright install chromium`.
It saves screenshots and a downloaded PNG to the ignored `artifacts/ui/`
directory. It uses a deterministic test model to check the full application
flow and unchanged pixels outside the eye selections. It does not measure AI
gaze quality. The unit/API checks also run without a GPU or AI dependencies.

To test the actual model with a photo and two eye centers, normalized to the
displayed image width and height:

```sh
uv run --extra model python scripts/verify_model.py photo.jpg --eyes 0.35,0.4 0.65,0.4
```

This saves the original, corrected photo, face crops, and a pixel-preservation
report to `artifacts/model/`. Inspect the output to judge gaze quality.
Use `--target 0.5,0.47 --seed 23` to compare a slightly higher gaze target with
the centered default while keeping the random seed fixed.

If correction says the GPU is unavailable, check `nvidia-smi`. A driver/library
version mismatch is a machine setup issue. The app does not install GPU drivers.
Model download and inference errors appear in the terminal; the original photo
remains available for retry.

## License and models

Application code: [MIT](LICENSE).

The FLUX.2 Klein **4B** base weights are Apache 2.0, and the Eyes Direction LoRA
**4B** model card lists MIT. Those weights retain their own terms and are
downloaded separately. This app does not use the 9B model, which has different
base-model licensing. Credit to Black Forest Labs and Eric Venti.
