from functools import wraps
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Item

router = APIRouter(prefix="/v2/items")


def log_call(fn):
    @wraps(fn)
    async def wrapper(*args, **kwargs):
        return await fn(*args, **kwargs)
    return wrapper


@router.get("/")
@log_call
async def list_items(session: Session = Depends(get_db)):
    return session.scalars(select(Item)).all()


@router.api_route("/batch", methods=["GET", "POST"])
async def batch_items(session: Session = Depends(get_db)):
    result = session.execute(select(Item))
    return result.scalars().all()
