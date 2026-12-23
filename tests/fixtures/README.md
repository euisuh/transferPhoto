`tiled.heic` is a synthetic 1024×512 HEIC grid. Two 512×512 tiles reference
the same solid-blue HEVC frame generated with FFmpeg's `color=blue:s=512x512`
source and libx265. The fixture contains no camera data.

`tiled-exif.heic` is `tiled.heic` plus `DateTimeOriginal=2019:01:02 03:04:05`,
added with `exiftool`. FFmpeg does not expose that tag for HEIF.
