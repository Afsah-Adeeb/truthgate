"""HTTP API. Run: python -m truthgate serve   (docs at http://127.0.0.1:8000/docs)"""
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from . import engine, feedback

app = FastAPI(title="TruthGate", description="Text-to-SQL that holds back answers it cannot verify.")


class AskIn(BaseModel):
    question: str
    k: int = 5


class FeedbackIn(BaseModel):
    question: str
    sql: str
    rating: Literal["up", "down"]
    comment: str = ""


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/ask")
def ask(body: AskIn):
    return engine.ask(body.question, k=body.k)


@app.post("/feedback")
def give_feedback(body: FeedbackIn):
    return feedback.record(body.question, body.sql, body.rating, body.comment)
