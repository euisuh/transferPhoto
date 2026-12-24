# QR Photo Transfer

[![ci](https://github.com/euisuh/transferPhoto/actions/workflows/ci.yml/badge.svg)](https://github.com/euisuh/transferPhoto/actions/workflows/ci.yml)

Move photos from an offline Windows PC to Android using animated QR codes.

## Quick start

1. Download and verify a release that lists Decimen v0.5.3 in its notes. For the current development build, run `python3 tools/build_portable.py` from this checkout and copy the generated `transfer_photos.py`. [Releases](https://github.com/euisuh/transferPhoto/releases)
2. On Android Chrome, follow the [receiver setup](https://euisuh.github.io/transferPhoto/decimen/setup-v0.5.3.html) and confirm it reopens offline.
3. On Windows, run `py -3 -I -S transfer_photos.py "C:\Photos"`. Send the setup page's self-test ZIP first and open `expected.txt` on the phone. Then scan and save the generated photo ZIPs.

![QR code for the Android receiver setup](docs/receiver-qr.png)

## How it works

`Photo folder → FFmpeg JPEGs → ZIP batches → Decimen v0.5.3 QR stream → Android Chrome`

## Windows sender

Download `transfer_photos.py` and `SHA256SUMS.txt` from [GitHub Releases](https://github.com/euisuh/transferPhoto/releases). In PowerShell, run `Get-FileHash .\transfer_photos.py -Algorithm SHA256` and compare the hash with the corresponding line in `SHA256SUMS.txt`. To confirm GitHub Actions built the file from this repo (not only that the hash matches), run on a connected machine before copying across: `gh attestation verify transfer_photos.py --repo euisuh/transferPhoto`. If a file filter blocks `.py`, verify the identical `transfer_photos.txt` asset, then rename it to `transfer_photos.py`.

Copy only the verified script to the internal PC. It includes the unmodified Decimen sender and its license notices. Requirements are Python 3.8+, FFmpeg in an absolute PATH directory, and modern Chrome or Edge. HEIF and AVIF require FFmpeg 8.1 or newer with the accompanying `ffprobe` beside it. The sender identifies these formats by their container brands and checks the assembled canvas before decoding. [Bundle builder](tools/build_portable.py) · [FFmpeg 8.1 changelog](https://github.com/FFmpeg/FFmpeg/blob/n8.1/Changelog).

Run from Command Prompt or PowerShell:

```powershell
py -3 -I -S transfer_photos.py "C:\Photos"
```

If the `py` launcher is unavailable, use `python -I -S transfer_photos.py "C:\Photos"`. If FFmpeg is not on PATH:

```powershell
py -3 -I -S transfer_photos.py "C:\Photos" --ffmpeg "C:\ffmpeg\bin\ffmpeg.exe"
```

1. Script reads only that folder's images, compresses them to JPEG, then packs ZIP batches of at most 32 MiB. Every JPEG is strictly below 10,000,000 bytes; default long edge is 2,048 pixels, FFmpeg quality 3. Originals are untouched. A new `qr-photos-…` folder is created beside the source; output and failures are printed. Source: [`portable_sender.py.in`](portable_sender.py.in), [`compress.py`](compress.py).
2. Sender opens in the default browser. Use Chrome/Edge; manually open the generated `sender.html` there if your default is another browser. Click **Select file**, choose the first generated `photos-001.zip`. Its QR stream starts. Click the QR for fullscreen. Source: [Decimen sending instructions](https://github.com/bashalarmistalt/decimen-optical-transfer/blob/v0.5.3/docs/user/sending.md).
3. Before entering the offline environment, on Android Chrome open the [pinned v0.5.3 receiver](https://euisuh.github.io/transferPhoto/decimen/v0.5.3/receive/), let it finish loading, and install/cache it. Test reopening it with airplane mode enabled and Wi-Fi off. The phone needs the web app's HTTPS origin; opening a downloaded receiver HTML directly on Android does not grant camera access. Source: [Decimen offline instructions](https://github.com/bashalarmistalt/decimen-optical-transfer/blob/v0.5.3/docs/user/install-and-offline.md).
4. On the phone, **Start camera** → point at the computer QR → wait for verification → **Save**. Select the next ZIP on the PC, then tap **Receive another file** → **Start camera** on the phone. Extract the saved ZIPs on Android to get the JPEGs. No network connection between devices is used. Source: [Decimen quick start](https://github.com/bashalarmistalt/decimen-optical-transfer/blob/v0.5.3/docs/user/quick-start.md), archive contents verified in [`tests/test_portable.py`](tests/test_portable.py).

Keep both screens awake. If decoding stalls, start with **Transfer settings → 1 code, 1,465 bytes/frame, 24 fps**. Source: [Decimen sending instructions](https://github.com/bashalarmistalt/decimen-optical-transfer/blob/v0.5.3/docs/user/sending.md).

For smaller files, use `--edge 1280 --quality 5` and visually check a sample before processing the folder. Use `--output "C:\QRTransfer"` when the source drive is read-only or the default output location is unwritable. The output folder must be new. Pass `--no-open` to prepare files without opening the browser. Subfolders are never skipped silently: if any hold photos the run fails, so pass `--recursive` to include them (names flatten to `2019__IMG_1.jpg`) or `--top-level-only` to send only loose photos (the skip is listed in `TRANSFER-STEPS.txt`). A drive root such as `E:\` needs `--output`, and the output folder cannot sit inside the source. `--ffmpeg` accepts a relative path such as `.\ffmpeg\bin\ffmpeg.exe`. `--recursive` and `--top-level-only` cannot be combined. Unreadable subfolders are reported as failures (nonzero exit), never dropped silently. Symlinked photos and folders (and Windows junctions, detected on every supported Python version) are not followed; they are reported as failures. Output folders from earlier runs (marked by `.qr-photo-transfer`, or holding `manifest.json` and `sender.html`) are skipped and listed in `TRANSFER-STEPS.txt`. `--since manifest.json` (repeatable) sends only photos new or changed since an earlier run's manifest. `manifest.json` records each original's size, modification time and SHA-256 plus the settings (`--edge`, `--quality`, sender version), so unchanged photos are skipped before any FFmpeg work; a copied folder or a different `--batch-mib` does not resend them. Unchanged ones are counted in `TRANSFER-STEPS.txt`. When nothing is new the run prints `Nothing new: N unchanged, M failed`, creates no output folder and exits 0 (exit 1 if any photo failed). Manifests from older versions lack these fields and fall back to comparing the re-encoded output. `--verify` fails with an error, instead of listing every photo as missing, when the folder does not exist. `--verify` on a run's own output folder ignores its `jpeg/` subfolder, so extract the phone ZIPs elsewhere. Individual photo failures produce `errors.txt` and a nonzero exit status. [Portable sender source](portable_sender.py.in).

Use `--batch-mib 4` to limit each ZIP to 4 MiB (allowed range 1–32). To target a transfer time, send a sample ZIP, then divide its size in bytes by the measured transfer seconds and round down. For example, `--batch-seconds 120 --bytes-per-second 30000` caps each ZIP at 3,600,000 bytes, subject to the MiB limit. The sender may downscale a JPEG further to fit a batch. `TRANSFER-STEPS.txt` estimates each ZIP's transfer time from your measured rate, or from the ideal 1,465 bytes/frame × 24 fps fallback when no rate is supplied.

If double-clicking the script, paste the image folder when prompted. Double-click uses the Python launcher associated with `.py` files and skips `-I -S`; use the terminal command above to enable isolated mode.

CI runs the portable script on Windows with Python 3.8 and 3.12. The isolated-script test checks original bytes, ZIP membership and CRCs, and bundled sender provenance. Chromium also scans QR pixels from the bundled sender through a fake camera and saves the byte-identical ZIP with the receiver offline. Physical Android camera transfer remains unverified. [CI](.github/workflows/ci.yml) · [Portable tests](tests/test_portable.py).

Use the calibration ZIP to measure your phone's verified transfer rate and contribute reproducible results. [Field measurements](docs/measurements.md)

Run `python3 tools/build_portable.py` to regenerate both portable assets with version `dev`. Releases embed their tag. Run the script with `--version` to identify the build. CI checks that both match the committed artifacts. Version tags trigger the release workflow, which repeats those checks and publishes the assets with SHA-256 checksums. [Release workflow](.github/workflows/release.yml) · [Vendor provenance](vendor/decimen/README.md).

### Receiver provenance

The Pages workflow checks the upstream v0.5.3 site ZIP against the vendored SHA-256 before unpacking it under a versioned path. That check covers the upstream bytes at build time. During initial provisioning, the phone trusts HTTPS and this repository's GitHub Pages deployment. Use the versioned receiver URL above when provisioning from the portable sender. The sender's built-in share dialog is part of the unmodified upstream bundle and links to upstream's live site. [Corresponding source](https://github.com/bashalarmistalt/decimen-optical-transfer/tree/v0.5.3) · [Pages workflow](.github/workflows/pages.yml).

Repository administrators must enable **Settings → Pages → Source → GitHub Actions** once. Run **Deploy pinned receiver** on `portfolio` and wait for its published URL checks to pass before tagging a portable release. The site can be built locally with `python3 tools/build_receiver.py _site`.

<details>
<summary>Developer prototype and verification commands</summary>

## Related optical transports

The Windows package above uses **[Decimen Optical Transfer](https://github.com/bashalarmistalt/decimen-optical-transfer)**. Its documented browser app supports Android, offline use after initial loading, files up to 64 MB, fountain coding for dropped frames, and SHA-256 verification. These are upstream documentation claims, not a physical-phone test performed here.

Older related work includes [divan/txqr](https://github.com/divan/txqr) and [qr-transfer/qrf](https://github.com/qr-transfer/qrf). The original transport stays in this repo as a reproducible comparison for researchers studying fixed chunks and browser camera decoding. Its QR format is specific to the prototype. [Local protocol](web/protocol.js)

![Original prototype looping QR frames while its browser receiver assembles a JPEG](docs/demo.gif)

The original prototype transferring a JPEG in a browser test.

## Compress a folder

The sections below describe the original developer prototype, a fallback/demo that needs npm. It is much slower than Decimen: its frames carry 700 bytes at 1–10 fps (default 3), so a 10 MB photo takes about 79 minutes per loop, and progress is lost if the tab closes. Use the single-file Windows sender above for real transfers; its QR format comes from Decimen.

Requires Python 3, FFmpeg, Node.js and npm. Keep input and output folders separate.

```sh
python3 compress.py /path/to/photos /path/to/compressed
```

Default: at most 2,048 pixels on the long edge, no upscaling, FFmpeg JPEG quality 3, output strictly smaller than 10,000,000 bytes. Oversized output is retried at smaller dimensions. Originals remain unchanged; existing output is never overwritten. Nested paths are preserved, with `.jpg` appended to each original filename to avoid collisions. Metadata is discarded except a minimal EXIF block (DateTimeOriginal and Orientation=1, no GPS or camera data): the capture date, or the file's modification time when absent, also sets the output file and ZIP entry times so phone galleries sort photos by when they were taken. The date is read in Python from the JPEG EXIF segment, or from a TIFF header with or without the `Exif` prefix (HEIF, PNG `eXIf`, WebP `EXIF`, TIFF; no extra FFmpeg decode), and written to the JPEG as the original string, so pre-1970 dates survive on Windows too (only file/ZIP times fall back to the modification time there); dates before 1980 are clamped to 1980 in the ZIP entry only, and the JPEG keeps the real date. Oversized output is resized in one step from the measured size instead of repeated 20% reductions. `prepare` also writes `manifest.json` (batch number, ZIP name, SHA-256 per photo) beside the ZIPs for checking extracted files: run `py -3 transfer_photos.py --verify <extracted folder> --manifest manifest.json` on any PC with Python to report missing or mismatched photos and a `RESEND photos-007.zip, photos-009.zip` line naming the batches to send again. These settings and safeguards are defined in [`compress.py`](compress.py); FFmpeg's [scale filter](https://ffmpeg.org/ffmpeg-filters.html#scale) and [JPEG encoding options](https://ffmpeg.org/ffmpeg.html) implement conversion.

For a faster QR experiment:

```sh
python3 compress.py /path/to/photos /path/to/qr-small --edge 1280 --quality 5 --max-bytes 500000
```

Compare a representative compressed photo with its original on your phone before processing the collection. HEIF and AVIF require FFmpeg 8.1 or newer with an adjacent `ffprobe`. FFmpeg uses an image and still-image-container demuxer allowlist, the local file protocol, a 100-megapixel input limit, and a 60-second timeout per encoding attempt. Animated inputs yield the first frame. [Compressor](compress.py) · [FFmpeg format options](https://ffmpeg.org/ffmpeg-formats.html#Format-Options).

## Open computer sender

```sh
npm install
npm start
```

Open **http://127.0.0.1:8080**. Choose compressed JPEGs, or their parent folder. Select one photo and play its QR loop. Switch to the next photo only after the phone has saved the current one. Sender controls: [`public/index.html`](public/index.html), [`web/app.js`](web/app.js).

If your global npm cache is broken, use `npm install --cache /tmp/qr-photo-npm-cache`.

## Android Chrome setup, then camera-only test

Chrome camera access and offline caching require a secure context: trusted HTTPS or loopback localhost. A plain HTTP computer LAN IP does not qualify. Source: [MDN secure contexts](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts), [getUserMedia](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia).

The simplest development setup avoids certificate installation:

1. Install official [Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools), enable USB debugging on your Android phone, connect USB, and approve your computer. Setup reference: [Android adb documentation](https://developer.android.com/tools/adb).
2. With `npm start` running, execute:

   ```sh
   adb devices
   adb reverse tcp:8080 tcp:8080
   ```

3. On the **phone**, open **http://localhost:8080/#receive** in Chrome. Wait for **Offline ready**. This installs/caches the scanner assets, not your photos. Cache implementation: [`public/sw.js`](public/sw.js).
4. Unplug USB. Enable airplane mode; explicitly turn Wi-Fi off. Keep the scanner page open. Disable USB debugging when no longer needed.
5. Tap **Start camera**, allow camera access. Point at the computer's QR square, then play the sender loop. Keep both screens awake.
6. Wait for **Verified SHA-256**, tap **Save JPEG**. Confirm the download on your phone. Tap **Reset / next photo** before sending another.

USB is only for initial app provisioning. Steps 4–6 are the QR-only test. This setup has **not been exercised on a physical Android phone** in this workspace; browser UI and synthetic QR reconstruction are tested separately. A saved file is the success criterion, not just a camera preview. Current evidence: [`tests/protocol.test.js`](tests/protocol.test.js), [`tests/test_compress.py`](tests/test_compress.py).

Alternatively, supply a certificate your phone already trusts and serve the app over LAN HTTPS:

```sh
npm run build
python3 serve.py --cert /path/to/cert.pem --key /path/to/key.pem --port 8443
```

Open `https://COMPUTER-LAN-IP:8443/#receive` on the phone; the certificate must cover that IP. Wait for Offline ready, then disconnect networking. The HTTPS server exposes only `public/`, not the photo tree. Source: [`serve.py`](serve.py).

## Transfer limits

- Default 700 image bytes per QR frame, 3 frames/sec, medium QR error correction. Theoretical payload rate: 2,100 bytes/sec. At perfect capture, a 100 KB JPEG takes about 48 seconds; 500 KB about 4 minutes; 10 MB about 80 minutes. Actual camera throughput must be measured and can be slower. Parameters: [`web/protocol.js`](web/protocol.js), [`web/app.js`](web/app.js). Standard QR maximum binary capacity is only 2,953 bytes: [DENSO WAVE](https://www.denso-wave.com/en/adcd/info/detail__220525.html).
- Frames repeat; duplicates and arbitrary order are accepted. Missing frames arrive in later loops. The receiver verifies the SHA-256, decodes the JPEG, and checks dimensions before enabling a `.jpg` download. Reloading or closing the page loses partial progress. [Protocol](web/protocol.js) · [Browser receiver](web/app.js).
- Nested paths survive compression and appear on the sender/receiver. Android downloads save one JPEG basename at a time; browser downloads do not recreate folder trees. Source: [`web/app.js`](web/app.js).
- Only JPEG transfers, files strictly below 10 MB, relative paths at most 256 UTF-8 bytes. QR frames are unencrypted; anyone recording them can reconstruct the image. SHA-256 detects corruption, not sender identity. Source: [`web/protocol.js`](web/protocol.js).
- `shortcut: repeated chunks instead of fountain codes, upgrade if measured camera throughput makes transfers impractical`.

## Verify

```sh
npm test
npm run build
npx playwright-core install chromium
npm run test:browser
```

Tests exercise an actual FFmpeg JPEG encoded into rendered QR pixels, decoded by jsQR, then reconstructed byte for byte. They also cover missing frames, duplicate frames, ordering, checksum failure, unsafe metadata, compression size/dimension bounds, preservation of originals, existing-output refusal, and corrupt inputs. Sources: [`tests/protocol.test.js`](tests/protocol.test.js), [`tests/test_compress.py`](tests/test_compress.py).

The browser test plays a generated QR video into Chromium's fake camera and compares the downloaded JPEG byte for byte. It also verifies that malformed JPEG data never enables Save. Use `CHROME_CHANNEL=chrome npm run test:browser` to use installed Google Chrome. [Browser test](tests/browser.e2e.js).

## Optical-transfer benchmark

After building and installing Chromium as above, run `npm run benchmark`. It reports successful byte-identical downloads out of three trials per profile and aggregate JPEG bytes per second across successful runs. The timer includes camera startup and ends when Save appears. Profiles vary sender and camera frame rates, QR error correction, horizontal blur and simulated interference bands. The degraded profiles drop every third sender slot during the first loop to measure recovery. The fixture uses 700-byte chunks and a synthetic JPEG. Results characterize the local browser pipeline with generated camera input. [Benchmark](tools/bench.js).

QR libraries: [node-qrcode](https://github.com/soldair/node-qrcode), [jsQR](https://github.com/cozmo/jsQR). Bundled locally; no CDN needed during transfer.

</details>

## License

Original code in this repository is MIT licensed ([LICENSE](LICENSE)). The bundled Decimen sender and receiver site under `vendor/decimen/` (and the copy embedded in the generated `transfer_photos.py`) is a separate project under AGPL-3.0; see `vendor/decimen/LICENSE` and `vendor/decimen/NOTICE`.
