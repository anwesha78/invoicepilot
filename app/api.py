"""FastAPI: upload / demo runs with live stage events (SSE), dashboard, review queue, tasks + outbox, human actions, exports, metrics.
Uses the DEMO database (separate from evaluation)."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import queue
import threading
from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sse_starlette.sse import EventSourceResponse

from . import config, limits, mailer, pipeline, resolve, sandbox
from .explain import explain
from .db import DB

app = FastAPI(title="InvoicePilot", version="1.0")
DEMO_TODAY = date(2026, 12, 21)        # the synthetic world's "today" (POs, GRNs, payment history are dated around it)
_started: set = set()
_live: dict[str, list[queue.Queue]] = {}
_lock = threading.Lock()
# cloud mode (512 MB host): at most CLOUD_CONCURRENT_RUNS pipelines at once, so two visitors cannot double the peak RAM
_slots = threading.BoundedSemaphore(config.CLOUD_CONCURRENT_RUNS) if config.READER_MODE == "cloud" and config.CLOUD_CONCURRENT_RUNS > 0 else None


class _Slot:
    """Cloud mode: one pipeline at a time; afterwards hand the freed memory back to the OS (glibc keeps it otherwise)."""
    def __enter__(self):
        _slots.acquire()

    def __exit__(self, *a):
        try:
            import ctypes
            import gc
            gc.collect()
            ctypes.CDLL("libc.so.6").malloc_trim(0)
        except Exception:  # noqa: BLE001 - not Linux/glibc: nothing to trim
            pass
        finally:
            _slots.release()


def _run_slot():
    import contextlib
    return _Slot() if _slots is not None else contextlib.nullcontext()


@app.on_event("startup")
def _warm():
    """Warm the LLM clients in the background so the first live run does not pay ~0.9 s of imports and TLS setup."""
    from . import llm
    threading.Thread(target=llm.warm_clients, daemon=True, name="llm-warm").start()


def db() -> DB:
    if not config.DEMO_DB.exists():
        resolve.reset_demo()
    return DB(config.DEMO_DB)


def _opts():
    return pipeline.Options(today=DEMO_TODAY, send_email=mailer.transport() != "log")


def _publish(run_id: str, ev: dict):
    """Deliver to subscribers of the run and, for split children (R-yymmdd-nnnn-k), of the parent run."""
    parts = run_id.split("-")
    keys = {run_id} | ({"-".join(parts[:3])} if len(parts) > 3 else set())
    with _lock:
        subs = [q for k in keys for q in _live.get(k, [])]
    for q in subs:
        q.put(ev)


def _start(data: bytes, filename: str, sender: str | None, demo_case: str | None = None) -> str:
    d = db()
    run_id = pipeline.new_run_id(d)
    with _lock:
        _live.setdefault(run_id, [])
        _started.add(run_id)

    def cb(ev):
        _publish(ev.get("run_id", run_id), ev)

    def work():
        try:
            with _run_slot():
                pipeline.process(d, data, filename, sender, demo_case=demo_case, cb=cb, opts=_opts(), run_id=run_id)
        except Exception as e:  # noqa: BLE001  - the error is stored on the run and streamed
            _publish(run_id, dict(run_id=run_id, stage="error", status="error", data=dict(error=str(e))))
        finally:
            _publish(run_id, dict(run_id=run_id, stage="__end__", status="done"))

    threading.Thread(target=work, daemon=True).start()
    return run_id


# ------------------------------------------------------------------------------------------ processing
@app.post("/api/process")
async def process(request: Request, file: UploadFile = File(...), sender_email: str | None = Form(None)):
    data = await file.read(limits.max_bytes() + 1)        # never buffer more than the cap
    try:
        limits.check_size(len(data))
        if config.PUBLIC_MODE:                            # size first, so an oversized file does not use up an upload
            limits.limiter.take(limits.client_ip(request.headers, request.client.host if request.client else None))
    except limits.LimitError as e:
        raise HTTPException(e.status, e.message)
    return dict(run_id=_start(data, file.filename or "upload.pdf", sender_email))


# friendly names for the demo buttons (scenario -> title) and the file formats
DEMO_TITLES = {
    "happy-plain": "Clean invoice", "happy-multipage50": "50 lines, multi-page", "d1-rescan": "Re-scan of a paid invoice",
    "d1-renumber-new": "Same bill, new number", "d1-near-date-shift": "Near-duplicate, date shifted", "d1neg-recurring": "Monthly bill, not a duplicate",
    "d2-lookalike-domain": "Look-alike sender domain", "d2-pressure-plus-change": "Urgent new bank account", "d2-account-reused": "Account belongs to another vendor",
    "d3-qty-over-received": "Billed more than received", "d3-unit-price-raised": "Unit price raised", "d3-unagreed-fee": "Fee not on the PO",
    "d4-rotated": "Rotated scan", "d4-no-po-unique": "No PO, unique match", "d4-no-po-two-candidates": "No PO, two candidate POs",
    "d4-unreadable-total-rebuilt": "Total unreadable, rebuilt",
}
FORMAT_LABEL = {
    "born_digital": "Text PDF", "landscape": "Text PDF, landscape", "scan300": "Scan 300 dpi", "scan150": "Scan 150 dpi", "photo": "Phone photo",
    "rot90": "Rotated 90°", "rot180": "Rotated 180°", "jpg": "JPG", "png": "PNG", "blur_mild": "Blurred scan", "blur_heavy": "Heavily blurred scan",
    "blankpage": "Scan with blank page", "two_in_one": "Two invoices, one PDF", "password": "Password-protected PDF", "corrupt": "Damaged file",
}


def _demo_gt(case_id: str | None) -> dict:
    p = config.DEMO_DIR / "ground_truth" / f"{case_id}.json"
    return json.loads(p.read_text()) if case_id and p.exists() else {}


@app.get("/api/demo/cases")
def demo_cases():
    out = []
    for p in sorted((config.DEMO_DIR / "ground_truth").glob("*.json")):
        g = json.loads(p.read_text())
        out.append(dict(case_id=g["case_id"], file=g["file"], format=g["format"], template=g["template"], currency=g["currency"],
                        expected=g["expected"]["decision"], rules=g["expected"]["rule_ids"], defences=g["defences"], scenario=g["scenario"],
                        title=DEMO_TITLES.get(g["scenario"], g["scenario"].split("-", 1)[-1].replace("-", " ").capitalize()),
                        format_label=FORMAT_LABEL.get(g["format"], g["format"].replace("_", " "))))
    return out


_lat_cache: dict = {}
FINAL_SPLIT = "test_v3"        # the final, pre-registered test set; its numbers are the reported result
PUBLIC_SPLITS = ("test_v3", "test_v2", "test")   # dev was used for tuning, so its numbers are never shown as a result


def _live_latency() -> dict:
    """Measured live latency (no cache) from the frozen-test results: p50 per format, plus text/scan p50."""
    p = config.RESULTS / "metrics.json"
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    if _lat_cache.get("mt") != mt:
        try:
            _lat_cache.update(mt=mt, v=json.loads(p.read_text()).get(FINAL_SPLIT, {}).get("table1", {}).get("latency_s", {}) or {})
        except (ValueError, OSError):
            _lat_cache.update(mt=mt, v={})
    return _lat_cache["v"]


def _replay(r: dict) -> dict | None:
    """A run whose readers all answered from the recorded cache is a replay: its stage times are not real latency."""
    if not r.get("llm_cached"):
        return None
    lat = _live_latency()
    fmt = _demo_gt(r.get("demo_case")).get("format")
    by = lat.get("by_format") or {}
    if fmt in by and by[fmt].get("p50") is not None:
        return dict(live_p50_s=by[fmt]["p50"], n=by[fmt]["n"], basis=FORMAT_LABEL.get(fmt, fmt))
    scan = r.get("input_type") == "scan"
    v = lat.get("scan_p50" if scan else "text_p50")
    return dict(live_p50_s=v, n=lat.get("n_scan_live" if scan else "n_text_live"), basis="scans" if scan else "text PDFs")


def _explain_rows(d, rows: list[dict]) -> None:
    ids = [r["run_id"] for r in rows if r.get("decision")]
    rules: dict[str, list] = {}
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        for x in d.q(f"SELECT run_id, rule_id, passed, severity, message, evidence FROM rule_results WHERE run_id IN ({','.join('?' * len(chunk))})",
                     tuple(chunk)):
            x["evidence"] = _j(x["evidence"]) or {}
            rules.setdefault(x["run_id"], []).append(x)
    for r in rows:
        res = _j(r.pop("result", None)) or {}
        r["explain"] = explain(r, rules.get(r["run_id"], []), dict(d1=res.get("d1"), d3=res.get("d3"), ext=dict(document_type=(res.get("ext") or {}).get("document_type"), total=(res.get("ext") or {}).get("total"))))


@app.post("/api/demo/run/{case_id}")
def demo_run(case_id: str):
    p = config.DEMO_DIR / "ground_truth" / f"{case_id}.json"
    if not p.exists():
        raise HTTPException(404, "unknown demo case")
    g = json.loads(p.read_text())
    d = db()
    # pressing a demo button again replaces the earlier demo run of the same file (never a self-duplicate); manual re-uploads still are.
    old = [r["run_id"] for r in d.q("SELECT run_id FROM runs WHERE demo_case=? AND superseded=0", (case_id,))]
    for rid in old:
        d.x("UPDATE runs SET superseded=1 WHERE run_id=? OR run_id LIKE ?", (rid, rid + "-%"))
        d.x("UPDATE payments SET status='void' WHERE run_id=? OR run_id LIKE ?", (rid, rid + "-%"))
        d.x("DELETE FROM po_billing WHERE run_id=? OR run_id LIKE ?", (rid, rid + "-%"))
        d.x("UPDATE watches SET status='void' WHERE run_id=? OR run_id LIKE ?", (rid, rid + "-%"))
        d.x("DELETE FROM digest WHERE run_id=?", (rid,))
    data = (config.DEMO_DIR / "files" / g["file"]).read_bytes()
    return dict(run_id=_start(data, g["file"], g.get("sender_email"), demo_case=case_id), expected=g["expected"]["decision"])


@app.post("/api/demo/reset")
def demo_reset():
    return resolve.reset_demo()


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str):
    q: queue.Queue = queue.Queue()
    with _lock:
        _live.setdefault(run_id, []).append(q)
    past = db().q("SELECT run_id, stage, status, ms, data FROM run_events WHERE run_id=? OR run_id LIKE ? ORDER BY id", (run_id, run_id + "-%"))
    run = db().q1("SELECT status FROM runs WHERE run_id=?", (run_id,))

    async def gen():
        try:
            for e in past:
                e["data"] = json.loads(e["data"] or "{}")
                yield dict(data=json.dumps(e, default=str))
            if run and run["status"] in ("done", "error"):
                yield dict(data=json.dumps(dict(run_id=run_id, stage="__end__", status="done")))
                return
            while True:
                try:
                    ev = q.get_nowait()
                except queue.Empty:
                    await asyncio.sleep(0.15)
                    continue
                yield dict(data=json.dumps(ev, default=str))
                if ev.get("stage") == "__end__" and ev.get("run_id") == run_id:
                    return
        finally:
            with _lock:
                if q in _live.get(run_id, []):
                    _live[run_id].remove(q)

    return EventSourceResponse(gen())


# ------------------------------------------------------------------------------------------ reads
def _j(v):
    try:
        return json.loads(v) if isinstance(v, str) else v
    except (TypeError, ValueError):
        return v


@app.get("/api/runs")
def runs(decision: str | None = None, vendor: str | None = None, q: str | None = None, include_superseded: bool = False, limit: int = 200):
    sql = ("SELECT run_id, created_at, filename, decision, freeze, reason, vendor_id, vendor_name, invoice_no, internal_ref, po_id, po_inferred, currency, "
           "total, payable, held, input_type, status, human_decision, demo_case, superseded, timings, llm_cached, result FROM runs WHERE run_id NOT LIKE 'PRE-%'")
    args: list = []
    if not include_superseded:
        sql += " AND superseded=0"
    if decision:
        sql += " AND decision=?"
        args.append(decision)
    if vendor:
        sql += " AND (vendor_id=? OR vendor_name LIKE ?)"
        args += [vendor, f"%{vendor}%"]
    if q:
        sql += " AND (invoice_no LIKE ? OR filename LIKE ? OR reason LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY created_at DESC LIMIT ?"
    args.append(limit)
    d = db()
    rows = d.q(sql, tuple(args))
    _explain_rows(d, rows)
    for r in rows:
        r["timings"] = _j(r["timings"])
        r["replay"] = _replay(r)
    return rows


@app.get("/api/runs/{run_id}")
def run_detail(run_id: str):
    d = db()
    r = d.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
    if not r:
        if run_id in _started:          # started a moment ago; the worker has not written its row yet
            return dict(run_id=run_id, status="queued")
        raise HTTPException(404)
    r["result"] = _j(r["result"])
    r["timings"] = _j(r["timings"])
    r["rules"] = d.q("SELECT rule_id, defence, name, passed, severity, message, evidence FROM rule_results WHERE run_id=? ORDER BY rule_id", (run_id,))
    for x in r["rules"]:
        x["evidence"] = _j(x["evidence"])
    for k, t in (("payments", "payments"), ("watches", "watches"), ("notifications", "notifications"), ("tasks", "tasks"), ("gl", "gl_entries"),
                 ("reviews", "reviews")):
        r[k] = d.q(f"SELECT * FROM {t} WHERE run_id=?", (run_id,))
    r["audit"] = d.q("SELECT ts, actor, event, data FROM audit_log WHERE run_id=? ORDER BY id", (run_id,))
    for a in r["audit"]:
        a["data"] = _j(a["data"])
    r["children"] = d.q("SELECT run_id, decision, invoice_no, total, reason FROM runs WHERE run_id LIKE ? ORDER BY run_id", (run_id + "-%",))
    for n in r["notifications"]:
        n.pop("ack_token", None)
    r["explain"] = explain(r, r["rules"], r["result"] or {})
    r["replay"] = _replay(r)
    r["sandbox"] = sandbox.eligibility(d, run_id)
    gt = _demo_gt(r.get("demo_case"))
    if gt:
        r["demo"] = dict(title=DEMO_TITLES.get(gt["scenario"]), format_label=FORMAT_LABEL.get(gt["format"], gt["format"]), expected=gt["expected"]["decision"])
    return r


@app.get("/api/runs/{run_id}/pdf")
def run_pdf(run_id: str):
    r = db().q1("SELECT view_pdf, stored_path FROM runs WHERE run_id=?", (run_id,))
    if not r:
        raise HTTPException(404)
    p = Path(r["view_pdf"] or r["stored_path"] or "")
    if not p.exists() or p.suffix.lower() != ".pdf":
        raise HTTPException(404, "no viewable PDF")
    return FileResponse(p, media_type="application/pdf")


@app.get("/api/review")
def review_queue():
    return [r for r in runs(decision="HOLD") if not r["human_decision"]]


@app.get("/api/outbox")
def outbox():
    rows = db().q("SELECT * FROM notifications ORDER BY created_at DESC, notif_id DESC")
    for n in rows:
        n.pop("ack_token", None)
    return rows


@app.get("/api/tasks")
def tasks():
    rows = db().q("SELECT * FROM tasks ORDER BY created_at DESC, task_id DESC")
    for t in rows:
        t["data"] = _j(t["data"])
    return dict(tasks=rows, watches=db().q("SELECT * FROM watches ORDER BY created_at DESC"), clock=resolve.now(db()).isoformat(timespec="minutes"))


@app.get("/api/payments")
def payments():
    return db().q("SELECT * FROM payments ORDER BY created_at DESC")


@app.get("/api/export/payments.{fmt}")
def export(fmt: str):
    rows = db().q("SELECT payment_id, run_id, vendor_id, vendor_name, invoice_no, account, ifsc, swift, amount, currency, discount, scheduled_date, "
                  "status, kind, note FROM payments WHERE status='ready' ORDER BY scheduled_date")
    if fmt == "json":
        return JSONResponse(rows, headers={"Content-Disposition": "attachment; filename=payments.json"})
    if fmt != "csv":
        raise HTTPException(404)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()) if rows else ["payment_id"])
    w.writeheader()
    w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=payments.csv"})


@app.get("/api/impact")
def impact():
    d = db()
    live = "superseded=0 AND run_id NOT LIKE 'PRE-%'"
    s = lambda sql: (d.q1(sql) or {}).get("v") or 0  # noqa: E731
    # money is summed per currency: an INR total and a USD total are never added together
    per = lambda col, where: {r["c"] or "INR": round(r["v"] or 0, 2) for r in d.q(f"SELECT currency c, SUM({col}) v FROM runs WHERE {live} AND {where} GROUP BY currency") if r["v"]}  # noqa: E731
    dup = per("total", "decision='REJECTED' AND reason LIKE 'Duplicate%'")
    frz = per("total", "freeze=1")
    held = per("held", "decision='PARTIAL'")
    n = s(f"SELECT COUNT(*) v FROM runs WHERE {live} AND decision IS NOT NULL AND decision!='SPLIT'")
    stp = s(f"SELECT COUNT(*) v FROM runs WHERE {live} AND decision='APPROVED'")
    fills = sum(len((_j(r["result"]) or {}).get("fills") or []) for r in d.q(f"SELECT result FROM runs WHERE {live}"))
    corr = sum(len((_j(r["result"]) or {}).get("corrections") or []) for r in d.q(f"SELECT result FROM runs WHERE {live}"))
    rv = d.q1("SELECT COUNT(*) n, AVG(seconds) s FROM reviews") or {}
    # latency only from live runs: cached replays are not real latency
    rows = d.q(f"SELECT timings, llm_cached FROM runs WHERE {live} AND decision IS NOT NULL")
    lat = sorted(x / 1000 for x in ((_j(r["timings"]) or {}).get("total") for r in rows if not r["llm_cached"]) if x)
    replayed = sum(1 for r in rows if r["llm_cached"])
    return dict(processed=n, straight_through=stp, duplicates_blocked=dup, frozen=frz, overbilling_held=held, values_filled=fills,
                corrections=corr, reviews=rv.get("n") or 0, avg_review_s=round(rv.get("s") or 0, 1),
                median_latency_s=round(lat[len(lat) // 2], 1) if lat else None, live_runs=len(lat), replayed_runs=replayed,
                emails=s("SELECT COUNT(*) v FROM notifications"), emails_sent=s("SELECT COUNT(*) v FROM notifications WHERE status='sent'"),
                open_tasks=s("SELECT COUNT(*) v FROM tasks WHERE status='open'"), open_watches=s("SELECT COUNT(*) v FROM watches WHERE status='open'"))


@app.get("/api/metrics")
def metrics():
    p = config.RESULTS / "metrics.json"
    allm = json.loads(p.read_text()) if p.exists() else {}
    out = dict(splits={k: allm[k] for k in PUBLIC_SPLITS if k in allm}, final=FINAL_SPLIT)
    for k in ("readers", "fatura"):        # Table 6 (reader benchmark) and Table 5c (FATURA), once they have run
        q = config.RESULTS / f"{k}.json"
        out[k] = json.loads(q.read_text()) if q.exists() else None
    return out


@app.get("/api/metrics/report", response_class=HTMLResponse)
def metrics_report():
    p = config.RESULTS / "report.md"
    return p.read_text() if p.exists() else "No report yet: run `make eval`."


@app.get("/api/config")
def cfg():
    return dict(text_llm=config.TEXT_LLM, vision_llm=config.VISION_LLM, ocr=config.OCR_ENGINE, email_mode=mailer.transport(),
                reader_mode=config.READER_MODE, second_reader=config.CLOUD_SECOND_READER if config.READER_MODE == "cloud" else None,
                inbox_configured=bool(config.GMAIL_ADDRESS), tolerance=config.TOLERANCE, today=str(DEMO_TODAY),
                public_mode=config.PUBLIC_MODE, upload_limits=limits.limiter.status())


# ------------------------------------------------------------------------------------------ human actions
@app.post("/api/runs/{run_id}/confirm-bank")
def confirm_bank(run_id: str, by: str = Form("Vikram Rao (controller)")):
    try:
        return resolve.confirm_bank_change(db(), run_id, by, _opts())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/runs/{run_id}/reject-fraud")
def reject_fraud(run_id: str, by: str = Form("Vikram Rao (controller)")):
    return resolve.reject_fraud(db(), run_id, by)


@app.post("/api/runs/{run_id}/review")
def review(run_id: str, action: str = Form(...), seconds: float = Form(0), reviewer: str = Form("Riya Menon (AP)"), edits: str = Form("{}")):
    try:
        ed = json.loads(edits or "{}")
    except ValueError:
        raise HTTPException(400, "edits must be JSON")
    d = db()
    if action == "edit":
        # human-corrected values -> re-run all checks on the edited extraction (never trust edits blindly)
        r = d.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
        resolve.review_action(d, run_id, "edit", reviewer, seconds, ed, _opts())
        data = Path(r["stored_path"]).read_bytes()
        new_id = _start_with_overrides(data, r["filename"], r["sender_email"], ed, run_id)
        return dict(ok=True, action="edit", rerun=new_id)
    try:
        return resolve.review_action(d, run_id, action, reviewer, seconds, ed, _opts())
    except (ValueError, AssertionError) as e:
        raise HTTPException(400, str(e))


def _start_with_overrides(data, filename, sender, overrides: dict, parent: str, mark: str = "edited_from") -> str:
    d = db()
    d.x("UPDATE runs SET superseded=1 WHERE run_id=?", (parent,))
    d.x("UPDATE payments SET status='void' WHERE run_id=?", (parent,))
    run_id = pipeline.new_run_id(d)
    _live.setdefault(run_id, [])
    _started.add(run_id)

    def work():
        try:
            o = _opts()
            o.overrides = overrides
            with _run_slot():
                pipeline.process(d, data, filename, sender, cb=lambda ev: _publish(run_id, ev), opts=o, run_id=run_id)
            d.x("UPDATE runs SET human_decision=? || ':' || ? WHERE run_id=?", (mark, parent, run_id))
        finally:
            _publish(run_id, dict(run_id=run_id, stage="__end__", status="done"))

    threading.Thread(target=work, daemon=True).start()
    return run_id


@app.post("/api/runs/{run_id}/sandbox-onboard")
def sandbox_onboard(run_id: str, reviewer: str = Form("Demo visitor (sandbox)")):
    """Demo convenience: add the unknown vendor and/or PO + GRN of a run HELD only on D4.6/D4.7 to the DEMO database, then re-run the full
    pipeline on the same file (all defences run). Audited; never used in evaluation; removed by Reset demo."""
    d = db()
    try:
        out = sandbox.onboard(d, run_id, reviewer, DEMO_TODAY)
    except ValueError as e:
        raise HTTPException(400, str(e))
    r = d.q1("SELECT * FROM runs WHERE run_id=?", (run_id,))
    new_id = _start_with_overrides(Path(r["stored_path"]).read_bytes(), r["filename"], r["sender_email"], {}, run_id, mark="sandbox_from")
    pipeline.audit(d, new_id, reviewer, "sandbox_recheck", dict(parent=run_id, **out))
    return dict(ok=True, rerun=new_id, **out)


@app.post("/api/grn")
def post_grn(po_id: str = Form(...), line_no: int = Form(...), qty: float = Form(...)):
    return dict(released=resolve.record_grn(db(), po_id, line_no, qty, _opts()))


@app.post("/api/clock/advance")
def advance(hours: float = Form(24)):
    d = db()
    t = resolve.advance_clock(d, hours)
    return dict(clock=t.isoformat(timespec="minutes"), followups=resolve.run_followups(d, _opts()))


@app.post("/api/digest")
def digest():
    return dict(sent=resolve.send_digest(db(), _opts()))


@app.get("/api/ack/{notif_id}/{token}", response_class=HTMLResponse)
def ack(notif_id: str, token: str):
    ok = resolve.ack(db(), notif_id, token)
    return f"<html><body style='font-family:sans-serif;padding:40px'><h2>{'Acknowledged' if ok else 'Invalid or expired link'}</h2>" \
           f"<p>InvoicePilot alert {notif_id}.</p></body></html>"


@app.get("/api/health")
def health():
    return dict(ok=True)


def model_status() -> dict:
    """Which readers can run right now. No call is made: keys present + the quota marks the client recorded on its last refusals."""
    import time as _t
    from datetime import datetime as _dt, timezone as _tz
    from . import llm
    now = _t.time()

    def one(spec):
        prov = spec.split(":", 1)[0]
        key = bool(config.GROQ_API_KEY if prov == "groq" else config.GEMINI_API_KEY)
        until = llm.exhausted_until(spec)
        out = dict(model=spec, configured=key, available=key and until <= now)
        if until > now:
            out.update(out_of_quota_until=_dt.fromtimestamp(until, _tz.utc).isoformat(timespec="minutes"), daily=llm.exhausted_daily(spec))
        return out

    seen, models = set(), []
    text = [m for m in pipeline.TEXT_FALLBACKS if m]
    cloud = config.READER_MODE == "cloud"
    vis = [m for m in pipeline.VISION_FALLBACKS if m and (not cloud or m.startswith("gemini:"))]
    groups = dict(text=text, vision=vis) | (dict(second_reader=[config.CLOUD_SECOND_READER], transcribe=config.CLOUD_TRANSCRIBE_CHAIN) if cloud else {})
    st = {}
    for g, chain in groups.items():
        rows = [one(m) for m in chain]
        st[g] = any(r["available"] for r in rows)
        for r in rows:
            if r["model"] not in seen:
                seen.add(r["model"])
                models.append(r)
    scans = st["vision"] and (st.get("second_reader", True) and st.get("transcribe", True) if cloud else True)
    msgs = []
    if not st["text"]:
        msgs.append("Text PDFs: every text model is out of free-tier quota right now, so a PDF uploaded now will be HELD for a person, never decided by guesswork.")
    if not scans:
        missing = [n for n, k in (("second vision reader", "second_reader"), ("vision reader", "vision"), ("transcription model", "transcribe"))
                   if not st.get(k, True)]
        msgs.append(f"Scans and photos: the {', '.join(missing)} {'is' if len(missing) == 1 else 'are'} out of free-tier quota right now, so a scan "
                    "uploaded now will be HELD for a person (two independent readers are required to decide a scan).")
    return dict(reader_mode=config.READER_MODE, text_pdfs=st["text"], scans=scans, readers=st, models=models,
                message=" ".join(msgs) or "All readers available.", demo_replays=True)


@app.get("/api/status")
def status():
    """Model availability for the live demo (the upload page shows the message when something is out of quota)."""
    return model_status()


# ------------------------------------------------------------------------------------------ frontend
DIST = config.ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
