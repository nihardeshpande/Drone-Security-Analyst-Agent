"""Printable reports: JSON, Markdown and a standalone print view (feature 20)."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from app import reports
from app.deps import get_conn

router = APIRouter(tags=["reports"])
view_router = APIRouter(tags=["reports"])


def _params(type, leg, zone, ts_from, ts_to, severity, alert_ids):
    try:
        return reports.normalize_report_params(
            type=type,
            leg=leg,
            zone=zone,
            ts_from=ts_from,
            ts_to=ts_to,
            severity=severity,
            alert_ids=alert_ids or (),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


def _report(conn, type, leg, zone, ts_from, ts_to, severity, alert_ids):
    params = _params(type, leg, zone, ts_from, ts_to, severity, alert_ids)
    return params, reports.build_report(conn, params)


@router.get("/reports")
def report_json(
    type: str = "site",
    leg: str | None = None,
    zone: str | None = None,
    ts_from: str | None = Query(None, alias="from"),
    ts_to: str | None = Query(None, alias="to"),
    severity: str | None = None,
    alert_ids: list[int] | None = Query(None),
    conn=Depends(get_conn),
):
    _, doc = _report(
        conn, type, leg, zone, ts_from, ts_to, severity, alert_ids
    )
    return doc


@router.get("/reports/markdown")
def report_markdown(
    type: str = "site",
    leg: str | None = None,
    zone: str | None = None,
    ts_from: str | None = Query(None, alias="from"),
    ts_to: str | None = Query(None, alias="to"),
    severity: str | None = None,
    alert_ids: list[int] | None = Query(None),
    conn=Depends(get_conn),
):
    params, doc = _report(
        conn, type, leg, zone, ts_from, ts_to, severity, alert_ids
    )
    return Response(
        content=reports.render_markdown(doc),
        media_type="text/markdown",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{reports.markdown_filename(params)}"'
            )
        },
    )


@view_router.get("/reports/view")
def report_view(
    type: str = "site",
    leg: str | None = None,
    zone: str | None = None,
    ts_from: str | None = Query(None, alias="from"),
    ts_to: str | None = Query(None, alias="to"),
    severity: str | None = None,
    alert_ids: list[int] | None = Query(None),
    conn=Depends(get_conn),
):
    _, doc = _report(
        conn, type, leg, zone, ts_from, ts_to, severity, alert_ids
    )
    return HTMLResponse(content=reports.render_html(doc))
