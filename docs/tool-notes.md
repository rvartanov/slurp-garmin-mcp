# Tool notes

Background on a few tools whose behaviour needs more than one line. The full list is in [tools.md](tools.md).

## Gear Notes

Each item in the `gear` array returned by `get_gear` includes a `notes` field
containing the free-text Notes value shown in Garmin Connect. Gear without a
Notes value returns `null`; all existing gear fields remain unchanged.

## Activity File Downloads

Two tools let you download a raw activity file to disk:

- **`download_activity_file(activity_id, format="fit", output_dir=None)`** — downloads the activity and saves it to the configured directory. `format` accepts `fit` (default), `gpx`, `tcx`, or `csv`.
- **`set_fit_download_dir(path)`** — sets and persists the default download directory (written to the config file). Only available over stdio; an HTTP server does not offer it.

**Where files are saved (precedence):**

1. `output_dir` argument — one-off override, not persisted.
2. `GARMIN_FIT_DOWNLOAD_DIR` environment variable.
3. Persisted config set via `set_fit_download_dir`.
4. Over HTTP: the server's default directory, `downloads` under its state directory (`$STATE_DIRECTORY`, else `$XDG_STATE_HOME/slurp-garmin-mcp`, else `~/.local/state/slurp-garmin-mcp`).

**Limits:** when `GARMIN_FIT_DOWNLOAD_DIR` is set, every path a tool writes (`output_dir`, `download_course_gpx`'s `output_path`, `save=true` downloads) or reads (`upload_course`'s `gpx_path`) must resolve, symlinks included, to that directory or below it; relative paths start there. Over HTTP without `GARMIN_FIT_DOWNLOAD_DIR` the same applies to the default directory above, and a directory saved earlier with `set_fit_download_dir` is only used when it lies inside it. Over stdio without `GARMIN_FIT_DOWNLOAD_DIR` paths are not restricted.

**First-run behavior:** if no directory is configured, `download_activity_file` returns `status: "needs_setup"`. The assistant will ask where you want to save files (suggesting the current directory as default), call `set_fit_download_dir` to persist your choice, and then retry the download automatically.

## Strength Exercise Sets

`set_activity_exercise_sets(activity_id, sets)` writes structured sets onto a recorded
strength activity, the same per-set grid the Garmin Connect "Edit sets" screen saves, so
they appear in Garmin's exercise history and volume charts. It **replaces every existing
set**, including watch-detected ones; read them first with `get_activity_exercise_sets`
if you want to keep any.

Each set takes a `category` and optional `exercise_name` using Garmin's keys from
[`Exercises.json`](https://connect.garmin.com/web-data/exercises/Exercises.json), plus
optional `reps`, `weight_kg` or `weight_lb` (omit for bodyweight), `duration_seconds` and
`rest_seconds`. Garmin rejects unknown keys and leaves the activity unchanged.

If the watch recorded the right sets but misidentified the exercises, pass
`keep_timing: true`: the recorded start times, durations and rest periods are kept and only
the exercise, reps and weight are replaced, in order. The number of sets must match the
activity's recorded active sets.

```json
{
  "activity_id": 12345678901,
  "sets": [
    {"category": "DEADLIFT", "exercise_name": "BARBELL_DEADLIFT", "reps": 5, "weight_kg": 150, "rest_seconds": 180},
    {"category": "PULL_UP", "reps": 8}
  ]
}
```

## Resampled FIT streams

`get_activity_resampled_stream(activity_id, fields=["hr", "power", "speed"], resolution="30s")`
returns time-weighted **5s, 30s or 60s bins**, rather than raw FIT messages. It is
included in the `activities` tool profile. Available numeric fields are `hr`
(bpm), `power` (W), `speed` (m/s), `cadence` (FIT rpm), `temperature` (C), `grade`
(%), `altitude` and `distance` (m). Altitude/distance use the last observed value;
other fields use duration-weighted means. No power meter is needed for HR-only
streams.

- `time_basis="active"` removes explicit FIT timer pauses; `"elapsed"` preserves
  wall-clock bins. Neither infers moving time from speed.
- Values never carry across pauses. Across gaps over 5s, only one nominal sample
  period is credited; the remainder is missing. This is a conservative coverage
  heuristic, not evidence that a sensor failed. Missing values are absent, not
  zero. `field_coverage_s` reports each bin's observed seconds per field.
- `offset` and `page_size` paginate **bins**, not FIT messages (500 bins maximum).
  Keep the same fields/resolution/time basis and pass the returned `source_sha256`
  as `expected_source_sha256` on later pages to reject changed FIT data. Every
  page downloads and decodes again; there is no disk cache.
- Processing is bounded to 32 MiB compressed/decompressed payloads, 100,000
  records, 1,000 timer events and seven elapsed days. Multi-session/multisport FIT
  files are refused rather than silently merged. Original FIT does not reflect
  all later Garmin Connect edits.

Use `get_activity_fit_messages` for the raw messages; resampling does not replace it.

## Large answers

`get_activity` gives a summary. The full details with GPS track and chart data
(`get_activity_data` with `details`) can be hundreds of kilobytes; ask for them
only when needed.

## Deleting things

Tools that delete ask for confirmation first: the first call shows what would
go, a second call with `confirm=true` deletes it. There is no undo.
