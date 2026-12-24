# Field measurements

1. Get `calibration-v1.zip` from the receiver setup page, or build it locally with `python3 tools/build_receiver.py _site`. Keep the PC copy as the reference. Use the bundled Decimen v0.5.3 sender and the pinned Android receiver.
2. On the PC, select the calibration ZIP and record codes, bytes per frame, fps and display model, resolution and refresh rate. On the phone, open the receiver offline. Record the phone model and Chrome version.
3. Time from **Start camera** aimed at the QR to the verified **Save** prompt. Save the ZIP. Repeat three times with the same setup and record any runs that stalled or failed.
4. Bring the received calibration file to a machine that has the reference ZIP and the repo. For each successful run, verify the received bytes and write a report. Example command with sample inputs:

   ```sh
   python3 tools/transfer_report.py calibration-v1.zip received/calibration-v1.zip \
     --seconds 30 --phone "phone model" --chrome "Chrome version" \
     --screen "display model and mode" --bytes-per-frame 1465 --fps 24 \
     > transfer-report.json
   ```

5. Use the median successful `bytes_per_second` with the sender's `--bytes-per-second` option. To contribute without a PR, open a [measurement report](../../../issues/new?template=measurement.yml) with the JSON. Or submit a PR adding a row below and include the three results, the calibration hash, and any failures in the PR description.

| Phone | Chrome | Display | Codes | Bytes/frame | FPS | Median bytes/sec | Successful runs |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |

Awaiting physical-device measurements. The report measures verified payload throughput. Frame loss requires separate camera instrumentation.
