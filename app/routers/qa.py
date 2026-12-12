"""Q&A endpoint backed by the deterministic local agent (feature 10)."""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from app import qa as agent
from app.deps import get_conn

router = APIRouter(tags=["qa"])


class QARequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        return value


@router.post("/qa")
def qa(request: QARequest, conn=Depends(get_conn)):
    return agent.answer(conn, request.question)
