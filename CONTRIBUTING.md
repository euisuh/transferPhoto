# Contributing

- Checks that CI runs: `python3 -m unittest discover -s tests -p 'test_*.py'`, `npm ci && npm test && npm run build`.
- `transfer_photos.py` and `transfer_photos.txt` are generated: edit `portable_sender.py.in` or `compress.py`, then run `python3 tools/build_portable.py` and commit the output.
- Physical-device results are the most useful contribution: see `docs/measurements.md` and the measurement issue form.
- Do not weaken or delete tests to make a change pass.
