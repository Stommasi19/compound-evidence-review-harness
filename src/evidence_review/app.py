"""Single-page demo and locally configured live review endpoint."""

from contextlib import asynccontextmanager
import os
from pathlib import Path
import sqlite3

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from .audit import AuditStore
from .config import PACKAGE, configured_drafter, configured_repository, configured_verifier
from .contracts import ReviewInput
from .demo import demo_report
from .review import DraftError, review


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


@app.get("/api/status")
def status(request: Request):
    state = request.app.state
    return {"live": state.drafter is not None, "dataset": state.repository.name}


@app.post("/api/reviews")
def live_review(body: ReviewInput, request: Request):
    state = request.app.state
    if not state.drafter:
        raise HTTPException(status_code=503, detail="Configure a local or approved drafting endpoint first.")
    try:
        report = review(body, state.repository, state.drafter, state.verifier, mode="live")
        return state.audit.save(report)
    except DraftError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(status_code=500, detail="The review could not be saved to the local ledger.") from exc


app.mount("/", StaticFiles(directory=PACKAGE / "web", html=True), name="web")
