import { useMutation, useQuery } from "@tanstack/react-query";
import { addTask, getTasks, removeTask } from "../api/tasks";

export function useTasks() {
  const tasksQuery = useQuery({
    queryKey: ["tasks"],
    queryFn: () => getTasks(),
  });

  const createMutation = useMutation({
    mutationFn: addTask,
  });

  return { tasksQuery, createMutation, removeTask };
}
