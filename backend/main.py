import os
from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
load_dotenv()
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from database import init_db
from routes import tickets, flats, vendors, simulator

UPLOADS = os.path.join(os.path.dirname(__file__), "uploads")
os.makedirs(UPLOADS, exist_ok=True)


@asynccontextmanager
async def lifespan(app):
    init_db()
    yield


app = FastAPI(title="Estate Manager", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/uploads", StaticFiles(directory=UPLOADS), name="uploads")
for r in (tickets, flats, vendors, simulator):
    app.include_router(r.router)


@app.get("/api/health")
def health():
    from services.sie_pipeline import SIE_API_KEY
    return {"ok": True, "sie_mode": "live" if SIE_API_KEY else "mock"}
