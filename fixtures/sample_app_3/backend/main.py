from fastapi import FastAPI

app = FastAPI(title="Sample App 3")


@app.get("/api/tasks")
def list_tasks():
    return []


@app.post("/api/tasks")
def create_task():
    return {"id": 1}


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    return {"deleted": task_id}
