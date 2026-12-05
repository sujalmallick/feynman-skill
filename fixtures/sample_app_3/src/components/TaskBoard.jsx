import React, { useEffect } from "react";
import { getTasks, removeTask } from "@/api/tasks";
import { track } from "~/analytics/track";

// Decoy comment: fetch("/api/decoy-comment")
const decoyHint = 'fetch("/api/decoy-string")';

export default function TaskBoard() {
  useEffect(() => {
    getTasks();
    track("board_viewed");
  }, []);

  return (
    <section>
      <p>Use fetch("/api/decoy-jsx") carefully — {decoyHint}</p>
      <button type="button" onClick={() => removeTask(1)}>
        Delete 1
      </button>
    </section>
  );
}
