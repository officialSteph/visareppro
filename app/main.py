import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.database import init_db
from app.scraper import flag_emoji, load_initial_data
from app.routers import pages, api

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    await load_initial_data()
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

app.mount("/static", StaticFiles(directory="static"), name="static")

_templates = Jinja2Templates(directory="templates")
_templates.env.filters["flag"] = flag_emoji  # {{ code | flag }} → 🇺🇸

app.include_router(pages.router)
app.include_router(api.router, prefix="/api")


@app.exception_handler(404)
async def not_found(request: Request, exc):
    from datetime import datetime
    return _templates.TemplateResponse(
        "404.html",
        {
            "request": request,
            "title": "Page Not Found",
            "base_url": os.getenv("BASE_URL", "http://localhost:8000"),
            "adsense_id": os.getenv("ADSENSE_ID", ""),
            "year": datetime.now().year,
        },
        status_code=404,
    )
