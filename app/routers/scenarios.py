"""Scripted simulated alerts for the dashboard's scenario switch."""

from fastapi import APIRouter

from app.scenarios import scenario_alerts

router = APIRouter(tags=["scenarios"])


@router.get("/scenarios")
def scenarios():
    return scenario_alerts()
