import React, { useEffect, useState } from "react";
import { createTask, fetchTasks, Task, toggleTask } from "./api/tasks";

export default function App() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [title, setTitle] = useState("");

  useEffect(() => {
    fetchTasks().then(setTasks).catch(console.error);
  }, []);

  async function handleCreateTask(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = title.trim();
    if (!trimmed) return;
    const created = await createTask(trimmed);
    setTasks((prev) => [...prev, created]);
    setTitle("");
  }

  async function handleToggleTask(id: number) {
    const updated = await toggleTask(id);
    setTasks((prev) => prev.map((t) => (t.id === id ? updated : t)));
  }

  return (
    <main>
      <h1>TaskPulse</h1>
      <form onSubmit={handleCreateTask}>
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="New task..."
        />
        <button type="submit">Add</button>
      </form>
      <ul>
        {tasks.map((task) => (
          <li key={task.id}>
            <button type="button" onClick={() => handleToggleTask(task.id)}>
              {task.done ? "[x]" : "[ ]"} {task.title}
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}
