"""Assistant API and knowledge-base pages (feature 21)."""

import html
import math
import re

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

from app import assistant
from app.config import DATA_DIR
from app.deps import get_conn

router = APIRouter(tags=["assistant"])
page_router = APIRouter(tags=["assistant"])

SLUG_RE = re.compile(r"^[a-z0-9-]+$")


class AssistantRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    history: list | None = None

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        return value


@router.post("/assistant")
def ask(request: AssistantRequest, http_request: Request, conn=Depends(get_conn)):
    client = http_request.client
    client_ip = client.host if client else "unknown"
    retry = assistant.check_rate(client_ip)
    if retry > 0:
        raise HTTPException(
            status_code=429,
            detail=(
                "Too many assistant requests from this address. "
                f"Try again in {math.ceil(retry)} seconds."
            ),
            headers={"Retry-After": str(max(1, math.ceil(retry)))},
        )
    return assistant.answer(
        conn,
        request.question,
        history=request.history,
        client_ip=client_ip,
    )


def _paragraphs(markdown):
    """Small escaped Markdown renderer for the KB pages (headings, lists, prose)."""
    blocks = []
    paragraph = []
    bullets = []

    def flush_paragraph():
        if paragraph:
            blocks.append(f"<p>{' '.join(paragraph)}</p>")
            paragraph.clear()

    def flush_bullets():
        if bullets:
            blocks.append(
                "<ul>" + "".join(f"<li>{item}</li>" for item in bullets) + "</ul>"
            )
            bullets.clear()

    for raw in markdown.splitlines():
        line = raw.strip()
        if not line:
            flush_paragraph()
            flush_bullets()
            continue
        if line.startswith("# "):
            flush_paragraph()
            flush_bullets()
            blocks.append(f"<h1>{html.escape(line[2:].strip())}</h1>")
        elif line.startswith("## "):
            flush_paragraph()
            flush_bullets()
            blocks.append(f"<h2>{html.escape(line[3:].strip())}</h2>")
        elif line.startswith(("- ", "* ")):
            flush_paragraph()
            bullets.append(html.escape(line[2:].strip()))
        else:
            flush_bullets()
            paragraph.append(html.escape(line))
    flush_paragraph()
    flush_bullets()
    return "\n".join(blocks)


def render_kb_page(markdown):
    title = "Knowledge base"
    for line in markdown.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    body = _paragraphs(markdown)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · Drone Security Analyst</title>
<style>
:root{{color-scheme:dark;--bg:#0B1220;--panel:#121A2B;--border:#24304A;
--text:#E6EDF7;--muted:#8CA0BF;--accent:#38BDF8}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);
font:16px/1.65 Inter,system-ui,sans-serif}}
main{{max-width:760px;margin:0 auto;padding:32px 16px 64px}}
a{{color:var(--accent)}}
.kb-back{{font-size:.85rem;letter-spacing:.04em;text-transform:uppercase}}
article{{margin-top:24px;background:var(--panel);border:1px solid var(--border);
border-radius:10px;padding:24px}}
h1{{font-size:1.6rem;line-height:1.25;margin:0 0 16px}}
h2{{font-size:1.1rem;margin:28px 0 8px}}
p,li{{color:#D2DEED}}
ul{{padding-left:20px}}
li{{margin:6px 0}}
</style></head><body><main>
<p class="kb-back"><a href="/assistant">Back to assistant</a></p>
<article>{body}</article>
</main></body></html>"""


@page_router.get("/kb/{slug}")
def kb_document(slug: str):
    if SLUG_RE.fullmatch(slug) is None:
        raise HTTPException(status_code=404, detail="document not found")
    path = DATA_DIR / "kb" / f"{slug}.md"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="document not found")
    return HTMLResponse(content=render_kb_page(path.read_text(encoding="utf-8")))
