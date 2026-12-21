# Recorded failure demos

Terminal recordings ([asciinema](https://asciinema.org/) v2 `.cast` files) of the seven
`make demo-*` scenarios described in the README's
[Failure scenarios](../README.md#failure-scenarios) section. Each one ran against the compose
stack through nginx, with the real worker, and ended in `PASS`. Timings are real: most demos
finish in under a second, so pause the player or slow it down to read the steps.

| Recording | Scenario | PRD |
|---|---|---|
| [lost-response.cast](lost-response.cast) | A dropped answer becomes `unknown`, then is reconciled to one confirmed booking | US-08 |
| [no-duplicates.cast](no-duplicates.cast) | Simultaneous clicks and provider retries make one booking | US-08 |
| [price-change.cast](price-change.cast) | New terms need confirmation; the booked price is kept | US-07, US-05 |
| [edit-conflict.cast](edit-conflict.cast) | A stale save is refused with the current state; nothing is lost | US-06 |
| [permissions.cast](permissions.cast) | Viewers read only; outsiders cannot tell the trip exists | US-02, US-12 |
| [supplier-down.cast](supplier-down.cast) | Partial results name the failing supplier; a down provider says so | US-03 |
| [document-recovery.cast](document-recovery.cast) | Ready only when the file is; a damaged file is never served | US-09, US-10 |

## Play

```bash
uv tool install asciinema
asciinema play -s 0.3 docs/demo/lost-response.cast   # -s: speed factor (0.3 = slower)
```

Space pauses, `.` steps one frame while paused. A `.cast` file is plain JSON lines, so the
output can also be read directly. To convert a recording to a GIF, use
[agg](https://github.com/asciinema/agg): `agg docs/demo/lost-response.cast lost-response.gif`.

## Re-record

With the compose stack running (`make stack-up`):

```bash
asciinema rec --overwrite -q --cols 150 --rows 48 \
  -c "echo '\$ make demo-lost-response'; uv run python -m scripts.demo.lost_response" \
  docs/demo/lost-response.cast
```

Recorded on 2026-12-21 at 150×48, running each scenario script directly so the recording
starts with the scenario rather than the compose start-up output.
