Transfer photos from an offline Windows PC to Android over animated QR codes.
Download one portable sender. It compresses a folder into JPEG ZIP batches and
opens the bundled Decimen sender in the browser.

- Windows requirements are Python 3.8+, FFmpeg, and Chrome or Edge.
- HEIC/HEIF inputs require FFmpeg 8.1 or newer to assemble tiled photos.
- Use `--batch-mib` to cap ZIP size or `--batch-seconds` with a measured `--bytes-per-second` to target a transfer duration.
- Android Chrome needs to cache the [pinned receiver](https://euisuh.github.io/transferPhoto/decimen/setup-v0.5.3.html) before going offline.
- Decimen v0.5.3 is distributed under AGPL-3.0-or-later.
  [Corresponding source](https://github.com/bashalarmistalt/decimen-optical-transfer/tree/v0.5.3).

Compare the PowerShell output to the checksum below before copying the script
to the offline PC. If using the identical .txt asset, verify it before renaming it.

```powershell
Get-FileHash .\transfer_photos.py -Algorithm SHA256
py -3 -I -S transfer_photos.py "C:\Photos"
```

### SHA-256 checksums
