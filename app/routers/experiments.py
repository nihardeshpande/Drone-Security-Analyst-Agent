"""Experiment results for the Experiments tab (features 13 and 21)."""

import json
import sqlite3

from fastapi import APIRouter, Depends

from app.deps import get_conn

router = APIRouter(tags=["experiments"])


@router.get("/experiments")
def experiments(conn=Depends(get_conn)):
    rows = {
        row["experiment"]: row
        for row in conn.execute(
            "SELECT experiment, result_json, generated_at FROM experiment_results"
        )
    }

    def payload(key):
        row = rows.get(key)
        return json.loads(row["result_json"]) if row is not None else None

    try:
        qa_row = conn.execute(
            "SELECT result_json FROM qa_eval_results ORDER BY id DESC LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError:
        qa_row = None

    return {
        "generated_at": max(
            (row["generated_at"] for row in rows.values()), default=None
        ),
        "fps": payload("fps"),
        "merge": payload("merge"),
        "qa": json.loads(qa_row["result_json"]) if qa_row is not None else None,
    }
