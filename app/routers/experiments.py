"""Experiment results for the Experiments tab (feature 13)."""

import json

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

    return {
        "generated_at": max(
            (row["generated_at"] for row in rows.values()), default=None
        ),
        "fps": payload("fps"),
        "merge": payload("merge"),
    }
