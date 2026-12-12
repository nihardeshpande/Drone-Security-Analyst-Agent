"""Q&A route contract; the agent itself is feature 10."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(tags=["qa"])


class QARequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@router.post("/qa")
def qa(_: QARequest):
    raise HTTPException(
        status_code=501, detail="QA agent is not implemented (feature 10)"
    )
