# LinenLoop

LinenLoop moves clean and used linen between a laundry hub and short-term-rental units on Serve sidewalk robots, so a turnover no longer depends on a van and a driver.
A planner picks the hub and the robot runs for each cleaning, and every leg is booked through the Serve Delivery API.

## See it

- Live demo: https://linenloop.vercel.app
- Deep link to one replayed run: https://linenloop.vercel.app/?run=B-07
- Planner: https://linenloop.vercel.app/planner.html

Replay data is a simulation of one real day; unit locations are shifted 60-120 m and anonymized.

![Map](images/image1-map.png)
![Flow](images/image2-flow.png)
![Screens](images/image3-screens.png)

## How the Serve Delivery API is used

| Step | Endpoint | Why |
| --- | --- | --- |
| Power up fleet (sandbox) | `POST /simulated_fleet/power_up` | Gives the sandbox robots to dispatch |
| Check coverage | `GET /robots/nearby_count` | See robots on duty near a hub before promising a time |
| Quote | `POST /quotes` | Fee and ETA for hub to unit, with a ready time and a deadline |
| Book | `POST /jobs` | Turn the quote into a job: items, unlock code, notes, return-if-undeliverable |
| Track | `GET /jobs/{id}` | Poll status; `POST /simulated_fleet/jobs/{id}/advance` drives stages in sandbox |
| Hand over | `POST /jobs/{id}/unlock` | Open the bin when the cleaner is at the door |
| Return trip | `POST /jobs/instant` | Quote and book unit to hub in one call; `Idempotency-Key` makes retries safe |
| Fallback | `simulate_rejection: couriers_busy` | Prove the plan B path (backup car) works |

All paths are under `https://api.sandbox.serverobotics.com/v2/partners/{partner_id}`, with the key in the `X-API-Key` header.

## Run the sandbox script

Python 3 and `curl` only.

```sh
python3 sandbox/linenloop_run.py --dry-run     # canned responses, no key needed
export SERVE_API_KEY=...                       # or put it in a *.key file outside the repo
export SERVE_PARTNER_ID=ptnr_...
python3 sandbox/linenloop_run.py               # live run against the sandbox
```

It runs one full cycle near USC, Los Angeles, using the sandbox-zone addresses from Serve's docs, and prints a step log.
A redacted transcript (no key, no auth headers) is written to `sandbox/runs/`. Dry-run files are named `run-DRYRUN-*.json`.

## Latest run

LIVE in Serve's sandbox (Dec 9, 2026, using the public demo partner Serve publishes on its sandbox page): 13 of 13 steps passed. It covers fleet power-up, the quote (with retries through the warm-up couriers_busy), the job, a staged advance to dropoff, the bin unlock, the return run as an instant job sent twice with the same idempotency key (one job), and the couriers_busy fallback. Transcript: `sandbox/runs/run-20261209T203530Z.json`. An earlier offline dry run is kept as `sandbox/runs/run-DRYRUN-20261209T202752Z.json`.

## Repo layout

- `site/` the demo site (static HTML)
- `images/` map, flow and screens
- `sandbox/` the script and run transcripts
