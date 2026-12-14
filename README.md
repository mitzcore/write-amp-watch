# write-amp-watch

Tiny zero-dependency macOS & Linux CLI to catch silent **log write amplification** (SSD thrash) in real time.

Built after seeing a background CLI progress redraw (`\r`) truncate and rewrite a 25 MB log file every second — burning **287 GB of disk writes in 3.5 hours** (`11,480x` write amplification).

## Quick demo (reproduces a truncate-rewrite loop and catches it in 2.5s)

```bash
python3 write_amp_watch.py --demo
```

## Watch any live log file

```bash
python3 write_amp_watch.py /path/to/task.log --seconds 10 --threshold 5
```

Exits `0` if healthy, `2` if write amplification crosses `--threshold` with repeated full rewrites/truncations. Zero external dependencies (Python 3.9+ stdlib only). MIT License.
