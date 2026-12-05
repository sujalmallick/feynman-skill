from fastapi import FastAPI

from app.routers import items as item_routes

PREFIX = "/api"

app = FastAPI(title="HeldOut App")

app.include_router(item_routes.router, prefix=PREFIX)
# app.include_router(item_routes.router, prefix="/commented")


@app.get("/status")
async def get_status():
    return {"ok": True}


@app.post("/echo")
async def post_echo():
    return {"echo": True}
