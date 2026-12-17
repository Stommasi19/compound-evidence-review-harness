"""Single-page demo and locally configured live review endpoint."""

from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
from queue import Queue
import sqlite3
from threading import Thread
from urllib.request import parse_http_list

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from .audit import AuditStore
from .config import PACKAGE, configured_drafter, configured_repository, configured_verifier
from .contracts import ReviewInput
from .demo import demo_report, saved_examples
from .review import DraftError, ReviewStep, review


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.repository = configured_repository()
    app.state.drafter = configured_drafter()
    app.state.verifier = configured_verifier()
    app.state.audit = AuditStore(Path(os.getenv("REVIEW_LEDGER", ".review/ledger.sqlite3")))
    yield


app = FastAPI(title="Compound Evidence Review", lifespan=lifespan)


@app.get("/api/demo")
def saved_example():
    return demo_report()


@app.get("/examples.json", include_in_schema=False)
@app.get("/api/examples")
def examples():
    return saved_examples()


@app.get("/api/status")
def status(request: Request):
    state = request.app.state
    return {"live": state.drafter is not None, "dataset": state.repository.name}


def prefers_stream(accept: str) -> bool:
    """Require an explicit NDJSON opt-in with at least the quality of JSON."""
    qualities = {}
    for item in parse_http_list(accept.lower()):
        media_type, *params = item.split(";")
        quality = 1.0
        for param in params:
            name, _, value = param.partition("=")
            if name.strip() == "q":
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0.0
                break
        qualities[media_type.strip()] = quality if 0 <= quality <= 1 else 0.0

    stream = qualities.get("application/x-ndjson", 0)
    document = qualities.get("application/json", qualities.get("application/*", qualities.get("*/*", 0)))
    return stream > 0 and stream >= document


@app.post("/api/reviews")
def live_review(body: ReviewInput, request: Request):
    state = request.app.state
    if not state.drafter:
        raise HTTPException(status_code=503, detail="Configure a local or approved drafting endpoint first.")

    if prefers_stream(",".join(request.headers.getlist("accept"))):
        return StreamingResponse(review_events(body, state), media_type="application/x-ndjson")
    return save_review(body, state)


def save_review(body: ReviewInput, state, on_step=None):
    try:
        report = review(body, state.repository, state.drafter, state.verifier, mode="live", on_step=on_step)
        return state.audit.save(report)
    except DraftError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(status_code=500, detail="The review could not be saved to the local ledger.") from exc


def review_events(body: ReviewInput, state):
    """Stream observable events while the synchronous provider adapters are working."""
    events: Queue[dict | None] = Queue()

    def step_started(step: ReviewStep) -> None:
        events.put({"type": "step", "step": step.model_dump(mode="json")})

    def run() -> None:
        try:
            report = save_review(body, state, on_step=step_started)
            events.put({"type": "report", "report": report.model_dump(mode="json")})
        except HTTPException as exc:
            events.put({"type": "error", "message": exc.detail})
        except Exception:
            logging.getLogger(__name__).exception("Unexpected review failure")
            events.put({"type": "error", "message": "The review could not be completed."})
        finally:
            events.put(None)

    Thread(target=run, daemon=True).start()
    while (event := events.get()) is not None:
        yield json.dumps(event) + "\n"


app.mount("/", StaticFiles(directory=PACKAGE / "web", html=True), name="web")
