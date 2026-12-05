import axios from "axios";

export const api = axios.create({ baseURL: "/api" });

export const request = async (path, init) => {
  const res = await fetch(path, init);
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
};
