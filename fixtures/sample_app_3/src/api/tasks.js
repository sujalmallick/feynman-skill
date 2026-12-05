import { api, request } from "./client";

export const getTasks = () => api.get("/tasks");

export const addTask = (title) =>
  request("/api/tasks", {
    method: "POST",
    body: JSON.stringify({ title }),
  });

export const removeTask = (id) => api.delete(`/tasks/${id}`);

export async function fetchDynamic(url) {
  return fetch(url);
}
