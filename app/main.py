from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(
    title="School Influencer Discovery",
    description="Find and rank LinkedIn post commenters for school-network outreach.",
    version="1.0.0",
)
app.include_router(router, prefix="/api")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html")
