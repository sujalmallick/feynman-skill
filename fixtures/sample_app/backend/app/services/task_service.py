from sqlalchemy import text
from sqlalchemy.orm import Session

from ..models import Task


def list_user_tasks(db: Session) -> list[Task]:
    return db.query(Task).order_by(Task.id.asc()).all()


def create_task_record(db: Session, title: str) -> Task:
    task = Task(title=title, done=False)
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


def toggle_task_done(db: Session, task_id: int) -> Task | None:
    task = db.query(Task).filter(Task.id == task_id).first()
    if task is None:
        return None
    task.done = not task.done
    db.commit()
    db.refresh(task)
    return task


def count_tasks_raw(db: Session) -> int:
    result = db.execute(text("SELECT COUNT(*) FROM tasks"))
    return int(result.scalar() or 0)
