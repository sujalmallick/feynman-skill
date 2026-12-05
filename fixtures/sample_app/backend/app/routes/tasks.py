from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..database import get_db
from ..services import task_service

router = APIRouter(prefix="/tasks", tags=["tasks"])


class TaskCreate(BaseModel):
    title: str


# Decoy: commented-out route must never be detected
# @router.get("/commented-out")
# def commented_out_route():
#     return {"ok": False}


@router.get("/")
def get_tasks(db: Session = Depends(get_db)):
    """Return all tasks.

    Decoy in docstring:
    @router.get('/ghost')
    """
    return task_service.list_user_tasks(db)


@router.post("/")
def create_task(payload: TaskCreate, db: Session = Depends(get_db)):
    return task_service.create_task_record(db, payload.title)


@router.patch("/{task_id}/toggle")
def toggle_task(task_id: int, db: Session = Depends(get_db)):
    task = task_service.toggle_task_done(db, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/stats")
def get_task_stats(db: Session = Depends(get_db)):
    return {"total": task_service.count_tasks_raw(db)}


@router.post("/dispatch/{action_name}")
def dispatch_action(action_name: str, db: Session = Depends(get_db)):
    handler = getattr(task_service, action_name, None)
    if handler is None:
        raise HTTPException(status_code=404, detail="Unknown action")
    return handler(db)
