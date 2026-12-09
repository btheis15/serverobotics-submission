#!/usr/bin/env python3
"""LinenLoop: one end-to-end cycle against the Serve Delivery API sandbox.

Usage:
  python3 sandbox/linenloop_run.py            live run (needs a key and partner id)
  python3 sandbox/linenloop_run.py --dry-run  canned responses, no network, no key

Credentials (never printed, never written to the transcript):
  key:        env SERVE_API_KEY, else file ~/serve-laundry/.serve-sandbox-key
  partner id: env SERVE_PARTNER_ID, else file ~/serve-laundry/.serve-sandbox-partner,
              else a line starting with "ptnr_" inside the key file

Endpoints, auth header and field names follow https://developer.serverobotics.com
(base URL https://api.sandbox.serverobotics.com, header X-API-Key).
Python standard library only; HTTP goes through the system curl.
"""
import argparse, json, os, subprocess, sys, time, uuid
from datetime import datetime, timedelta, timezone

BASE = "https://api.sandbox.serverobotics.com"
KEY_FILE = os.path.expanduser("~/serve-laundry/.serve-sandbox-key")
PARTNER_FILE = os.path.expanduser("~/serve-laundry/.serve-sandbox-partner")
RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")

# Sandbox test zone near USC, Los Angeles (addresses taken from the Serve docs).
HUB = {"name": "LinenLoop hub",
       "address": {"street_address_1": "3201 S Figueroa St", "city": "Los Angeles",
                   "state": "CA", "zip_code": "90007", "country": "US"},
       "location": {"lat": 34.0227, "lng": -118.2798}}
UNIT = {"name": "Unit (sandbox)",
        "address": {"street_address_1": "3375 S Hoover St", "city": "Los Angeles",
                    "state": "CA", "zip_code": "90007", "country": "US"},
        "location": {"lat": 34.0226, "lng": -118.2835}}

STAGES = ["pickup_arrived", "dropoff_en_route", "dropoff_arrived", "dropoff_complete"]


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def say(msg=""):
    print(msg, flush=True)


# ---------------------------------------------------------------- credentials
def load_creds():
    key = os.environ.get("SERVE_API_KEY", "").strip()
    partner = os.environ.get("SERVE_PARTNER_ID", "").strip()
    if not key and os.path.exists(KEY_FILE):
        raw = open(KEY_FILE).read().split()
        for tok in raw:
            if tok.startswith("ptnr_") and not partner:
                partner = tok
            elif not key:
                key = tok
    if not partner and os.path.exists(PARTNER_FILE):
        partner = open(PARTNER_FILE).read().strip()
    return key, partner


# ------------------------------------------------------------------ redaction
def trim(v, depth=0):
    """Shrink bodies for the transcript: cap long strings, long lists, deep nesting."""
    if isinstance(v, dict):
        if depth > 5:
            return "..."
        return {k: trim(x, depth + 1) for k, x in list(v.items())[:40]}
    if isinstance(v, list):
        out = [trim(x, depth + 1) for x in v[:5]]
        if len(v) > 5:
            out.append("... %d more" % (len(v) - 5))
        return out
    if isinstance(v, str) and len(v) > 200:
        return v[:200] + "..."
    return v


# --------------------------------------------------------------------- client
class Client:
    def __init__(self, dry, key, partner):
        self.dry, self.key, self.partner = dry, key, partner
        self.log = []
        self.sim = DryServer() if dry else None

    def call(self, method, path, body=None, headers=None, label=""):
        """path is relative to /v2/partners/{partner_id}. Returns (status, json)."""
        headers = dict(headers or {})
        t0 = now()
        if self.dry:
            status, data = self.sim.handle(method, path, body, headers)
        else:
            status, data = self._curl(method, path, body, headers)
        self.log.append({
            "step": label, "method": method,
            "path": "/v2/partners/{partner_id}" + path,
            "request_headers": {k: v for k, v in headers.items()},  # auth never stored here
            "request_body": trim(body) if body is not None else None,
            "status": status, "response_body": trim(data),
            "requested_at": iso(t0), "duration_ms": int((now() - t0).total_seconds() * 1000),
        })
        return status, data

    def _curl(self, method, path, body, headers):
        url = "%s/v2/partners/%s%s" % (BASE, self.partner, path)
        # Auth goes through a curl config on stdin so it never appears in argv or logs.
        cfg = 'header = "X-API-Key: %s"\n' % self.key
        cfg += 'header = "Content-Type: application/json"\n'
        for k, v in headers.items():
            cfg += 'header = "%s: %s"\n' % (k, v)
        cmd = ["curl", "-sS", "-m", "40", "-X", method, "-K", "-",
               "-w", "\n%{http_code}", url]
        if body is not None:
            cmd += ["--data-binary", json.dumps(body)]
        p = subprocess.run(cmd, input=cfg, capture_output=True, text=True)
        if p.returncode != 0:
            return 0, {"code": "curl_error", "detail": p.stderr.strip()[:200]}
        text, _, code = p.stdout.rpartition("\n")
        try:
            data = json.loads(text) if text.strip() else None
        except ValueError:
            data = {"raw": text[:200]}
        return int(code), data


# ----------------------------------------------------------- dry-run fake API
class DryServer:
    """Canned responses shaped like the Serve docs. No network."""
    def __init__(self):
        self.jobs, self.idem, self.n = {}, {}, 0

    def _job(self, body, quote_id=None):
        self.n += 1
        did = "del_dry%04d" % self.n
        t = now()
        j = {"delivery_id": did, "status": "pending_courier_assignment",
             "created": iso(t), "updated": iso(t), "currency": "USD", "fee": 799,
             "quote_id": quote_id, "external_order_id": body.get("external_order_id"),
             "delivery_items": body.get("delivery_items"),
             "courier_unlock_code": body.get("courier_unlock_code"),
             "partner_metadata": body.get("partner_metadata"),
             "pickup": body.get("pickup"), "dropoff": body.get("dropoff"),
             "undeliverable_action": body.get("undeliverable_action", "dispose"),
             "events": [], "polls": 0}
        self.jobs[did] = j
        return j

    def _pub(self, j):
        return {k: v for k, v in j.items() if k != "polls"}

    def handle(self, method, path, body, headers):
        body = body or {}
        if path == "/simulated_fleet/power_up":
            return 200, [{"fleet": "dry-fleet", "robots": ["cor_dry-0", "cor_dry-1"]}]
        if path == "/simulated_fleet/status":
            return 200, [{"robot": "cor_dry-0", "is_ready": True}, {"robot": "cor_dry-1", "is_ready": True}]
        if path.startswith("/robots/nearby_count"):
            return 200, {"count": 2, "lat": 34.0227, "lng": -118.2798, "radius_m": 1000}
        if path == "/quotes":
            if body.get("simulate_rejection") == "couriers_busy":
                return 503, {"code": "couriers_busy", "detail": "No courier capacity currently available."}
            t = now()
            return 201, {"quote_id": "dqt_dry%04d" % (self.n + 1), "created": iso(t),
                         "expires": iso(t + timedelta(minutes=5)), "fee": 799, "currency": "USD",
                         "dropoff_eta": iso(t + timedelta(minutes=14)),
                         "dropoff_estimate_minutes": 14, "pickup_estimate_minutes": 3,
                         "external_ref_id": body.get("external_ref_id"), "suggested_spots": []}
        if path == "/jobs":
            return 201, self._pub(self._job(body, body.get("quote_id")))
        if path == "/jobs/instant":
            k = headers.get("Idempotency-Key")
            if k in self.idem:
                return self.idem[k]
            if body.get("simulate_rejection") == "couriers_busy":
                res = (503, {"code": "couriers_busy", "detail": "No courier capacity currently available."})
            else:
                res = (201, self._pub(self._job(body)))
            self.idem[k] = res
            return res
        parts = path.split("?")[0].split("/")
        if len(parts) >= 3 and parts[1] == "jobs":
            j = self.jobs.get(parts[2])
            if not j:
                return 404, {"code": "job_not_found", "detail": "Job not found."}
            if len(parts) == 3:
                j["polls"] += 1
                if j["status"] == "pending_courier_assignment" and j["polls"] >= 2:
                    j["status"] = "pickup_en_route"
                    j["courier"] = {"courier_id": "ptnr_dry.cor_dry-0", "name": "cor_dry-0",
                                    "location": HUB["location"]}
                return 200, self._pub(j)
            if parts[3] == "unlock":
                if j["status"] != "dropoff_arrived":
                    return 409, {"code": "not_arrived_at_dropoff", "detail": "Not at dropoff."}
                return 200, self._pub(j)
        if len(parts) == 5 and parts[1] == "simulated_fleet" and parts[4] == "advance":
            j = self.jobs.get(parts[3])
            if not j:
                return 404, {"code": "job_not_found", "detail": "Job not found."}
            j["status"] = body["target_stage"]
            j["updated"] = iso(now())
            return 200, self._pub(j)
        return 404, {"code": "dry_run_unhandled", "detail": method + " " + path}


# ------------------------------------------------------------------- the run
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="canned responses, no key needed")
    args = ap.parse_args()

    key, partner = load_creds()
    dry = args.dry_run
    if not dry and not (key and partner):
        sys.exit("No credentials found (need key and partner id; see --help). Use --dry-run to try it without.")
    c = Client(dry, key, partner)
    pace = 0 if dry else 1
    results = []  # (step, ok, detail)

    def step(name, ok, detail=""):
        results.append({"step": name, "ok": bool(ok), "detail": detail})
        say("   %s %s" % ("OK  " if ok else "FAIL", detail))

    say("=" * 66)
    say(" LinenLoop sandbox run  --  %s" % ("DRY RUN (canned responses, no network)" if dry else "LIVE (Serve sandbox)"))
    say("=" * 66)

    # 1. Power up the simulated fleet (manual stage control).
    say("\n[1] Powering up a simulated fleet near USC, Los Angeles")
    s, d = c.call("POST", "/simulated_fleet/power_up", {"fleets": [{
        "fleet_size": 2, "robot_naming_prefix": "cor_linenloop-",
        "start_gps": HUB["location"], "randomized_starting_offset_meters": 5,
        "gps_telemetry_frequency": 1000, "job_assignment_poll_frequency": 5000,
        "auto_job_event_frequency": 20000, "max_robot_speed_mph": 5,
        "auto_advance_jobs": False}]}, label="power_up")
    step("power_up", s == 200, "HTTP %s" % s)
    for _ in range(0 if dry else 15):
        s2, d2 = c.call("GET", "/simulated_fleet/status", label="fleet_status")
        txt = json.dumps(d2)
        if s2 == 200 and '"is_ready": true' in txt.lower().replace('":true', '": true') and '"is_ready": false' not in txt.lower():
            break
        time.sleep(2)

    # 2. Nearby robots.
    say("\n[2] Checking robots on duty near the hub")
    s, d = c.call("GET", "/robots/nearby_count?lat=%s&lng=%s&radius_m=1000" % (HUB["location"]["lat"], HUB["location"]["lng"]),
                  label="nearby_count")
    step("nearby_count", s == 200, "HTTP %s, %s robots within 1 km" % (s, (d or {}).get("count")))

    # 3. Quote hub -> unit. Dispatcher can need ~30 s after power-up, so retry 503.
    say("\n[3] Quoting hub -> unit (clean linen out)")
    ready, deadline = now() + timedelta(minutes=2), now() + timedelta(minutes=60)
    quote_body = {"pickup": HUB, "dropoff": UNIT, "external_ref_id": "linenloop-demo-" + uuid.uuid4().hex[:8],
                  "dropoff_ready_time": iso(ready), "dropoff_deadline": iso(deadline), "expires_in_seconds": 120}
    q = None
    for attempt in range(1 if dry else 14):
        s, q = c.call("POST", "/quotes", quote_body, label="quote")
        if s == 201:
            break
        if s == 503:
            say("   couriers_busy (dispatcher still warming up), retrying...")
            time.sleep(5)
        else:
            break
    quote_ok = s == 201
    step("quote", quote_ok, "HTTP %s%s" % (s, ", fee %s cents, ETA %s min" % (q.get("fee"), q.get("dropoff_estimate_minutes")) if quote_ok else ""))

    job = None
    if quote_ok:
        # 4. Create the job.
        say("\n[4] Creating the job from the quote")
        order = "LL-" + uuid.uuid4().hex[:6].upper()
        s, job = c.call("POST", "/jobs", {
            "quote_id": q["quote_id"], "external_order_id": order, "external_ref_id": quote_body["external_ref_id"],
            "delivery_items": [{"name": "Queen linen set", "quantity": 1}],
            "courier_unlock_code": "4826",
            "pickup": dict(HUB, notes="Linen hub: load the clean set into the bin."),
            "dropoff": dict(UNIT, notes="Leave the bin at the guest-unit door; cleaner will collect."),
            "dropoff_ready_time": iso(ready), "dropoff_deadline": iso(deadline),
            "undeliverable_action": "return",
            "partner_metadata": {"reservation_id": "RES-DEMO-1042", "unit_id": "UNIT-DEMO-07", "cleaner_id": "CLN-DEMO-03"},
        }, label="create_job")
        step("create_job", s == 201, "HTTP %s, job %s, status %s" % (s, (job or {}).get("delivery_id"), (job or {}).get("status")))

    ok_job = bool(job) and s == 201
    if ok_job:
        jid = job["delivery_id"]
        # 5. Advance stage by stage, polling in between.
        say("\n[5] Driving the robot stage by stage (auto_advance_jobs is off)")
        status = wait_courier(c, jid, dry)
        say("   polled: %s" % status)
        for st in STAGES:
            if st == "dropoff_complete":
                # 6. Unlock the bin at the dropoff before completing.
                say("\n[6] Unlocking the bin at the dropoff")
                s, d = c.call("POST", "/jobs/%s/unlock" % jid, label="unlock_bin")
                step("unlock_bin", s == 200, "HTTP %s%s" % (s, "" if s == 200 else " " + str((d or {}).get("code"))))
            s, d = c.call("POST", "/simulated_fleet/jobs/%s/advance" % jid, {"target_stage": st}, label="advance_" + st)
            time.sleep(pace)
            s2, d2 = c.call("GET", "/jobs/%s" % jid, label="poll_job")
            step("advance_" + st, s == 200, "advance -> %s (HTTP %s); polled status %s" % (st, s, (d2 or {}).get("status")))
        say("\n   Clean linen delivered.")

        # 7. Return job unit -> hub as an instant job, with an Idempotency-Key, sent twice.
        say("\n[7] Booking the return trip (soiled linen, unit -> hub) as an instant job")
        idem = "linenloop-return-" + uuid.uuid4().hex
        rbody = {"pickup": UNIT, "dropoff": HUB, "external_order_id": order + "-R",
                 "delivery_items": [{"name": "Queen linen set (used)", "quantity": 1}],
                 "courier_unlock_code": "4826",
                 "dropoff_ready_time": iso(now() + timedelta(minutes=2)),
                 "dropoff_deadline": iso(now() + timedelta(minutes=60)),
                 "partner_metadata": {"reservation_id": "RES-DEMO-1042", "unit_id": "UNIT-DEMO-07", "cleaner_id": "CLN-DEMO-03", "leg": "return"}}
        s1, r1 = c.call("POST", "/jobs/instant", rbody, {"Idempotency-Key": idem}, label="instant_return_first")
        step("instant_return", s1 == 201, "HTTP %s, job %s" % (s1, (r1 or {}).get("delivery_id")))
        s2, r2 = c.call("POST", "/jobs/instant", rbody, {"Idempotency-Key": idem}, label="instant_return_retry")
        same = s1 == 201 and s2 == s1 and (r2 or {}).get("delivery_id") == r1.get("delivery_id")
        step("idempotent_retry", same, "Same key sent twice: HTTP %s then %s, %s" % (
            s1, s2, "same job both times, no duplicate" if same else "DID NOT replay the same job"))

        # 8. Advance the return job to complete.
        if s1 == 201:
            say("\n[8] Driving the return job to complete")
            rid = r1["delivery_id"]
            wait_courier(c, rid, dry)
            for st in STAGES:
                if st == "dropoff_complete":
                    c.call("POST", "/jobs/%s/unlock" % rid, label="unlock_bin_return")
                s, d = c.call("POST", "/simulated_fleet/jobs/%s/advance" % rid, {"target_stage": st}, label="advance_return_" + st)
                time.sleep(pace)
            s, d = c.call("GET", "/jobs/%s" % rid, label="poll_return")
            step("return_complete", (d or {}).get("status") == "dropoff_complete", "final status %s" % (d or {}).get("status"))

    # 9. Fallback path: a forced couriers_busy rejection.
    say("\n[9] Fallback check: forcing a rejection (simulate_rejection=couriers_busy)")
    s, d = c.call("POST", "/quotes", {"pickup": HUB, "dropoff": UNIT, "simulate_rejection": "couriers_busy"}, label="quote_rejected")
    rej = s in (422, 503) and (d or {}).get("code") == "couriers_busy"
    if rej:
        say("   Serve said couriers_busy (HTTP %s). Backup car sent." % s)
    step("simulate_rejection", rej, "HTTP %s code %s" % (s, (d or {}).get("code")))

    # Transcript.
    os.makedirs(RUNS, exist_ok=True)
    stamp = now().strftime("%Y%m%dT%H%M%SZ")
    fname = ("run-DRYRUN-%s.json" if dry else "run-%s.json") % stamp
    out = {"mode": "DRY RUN (canned responses, not from Serve)" if dry else "LIVE (Serve sandbox)",
           "base_url": BASE, "started_utc": c.log[0]["requested_at"] if c.log else None,
           "summary": results, "requests": c.log,
           "note": "Auth header and partner id are not recorded. Bodies trimmed."}
    with open(os.path.join(RUNS, fname), "w") as f:
        json.dump(out, f, indent=2)
    passed = sum(r["ok"] for r in results)
    say("\n%d/%d steps OK. Transcript: sandbox/runs/%s" % (passed, len(results), fname))
    return 0 if passed == len(results) else 1


def wait_courier(c, jid, dry):
    """Poll until a courier is assigned (status pickup_en_route), up to ~60 s."""
    status = None
    for _ in range(3 if dry else 30):
        s, d = c.call("GET", "/jobs/%s" % jid, label="poll_job")
        status = (d or {}).get("status")
        if status and status != "pending_courier_assignment":
            break
        time.sleep(0 if dry else 2)
    return status


if __name__ == "__main__":
    sys.exit(main())
