import { request } from "./client";

export interface Task {
  id: number;
  title: string;
  done: boolean;
}

// Decoy: commented-out fetch call must never be detected
// fetch("/api/ghost-commented");

export async function fetchTasks(): Promise<Task[]> {
  return request<Task[]>("/api/tasks");
}

export async function createTask(title: string): Promise<Task> {
  return request<Task>("/api/tasks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
}

export async function toggleTask(id: number): Promise<Task> {
  return request<Task>(`/api/tasks/${id}/toggle`, {
    method: "PATCH",
  });
}

export async function deleteTask(id: number): Promise<void> {
  await fetch(`/api/tasks/${id}`, {
    method: "DELETE",
  });
}
