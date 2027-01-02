from fastapi import FastAPI

from api.routes_orders import router as orders_router
from api.routes_session import router as session_router

app = FastAPI(title="Spot Guard Bot API", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(session_router)
app.include_router(orders_router)
