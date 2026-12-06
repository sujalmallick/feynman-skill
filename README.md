<div align="center">

<pre align="center">
 ███████╗███████╗██╗   ██╗███╗   ██╗███╗   ███╗ █████╗ ███╗   ██╗
 ██╔════╝██╔════╝╚██╗ ██╔╝████╗  ██║████╗ ████║██╔══██╗████╗  ██║
 █████╗  █████╗   ╚████╔╝ ██╔██╗ ██║██╔████╔██║███████║██╔██╗ ██║
 ██╔══╝  ██╔══╝    ╚██╔╝  ██║╚██╗██║██║╚██╔╝██║██╔══██║██║╚██╗██║
 ██║     ███████╗   ██║   ██║ ╚████║██║ ╚═╝ ██║██║  ██║██║ ╚████║
 ╚═╝     ╚══════╝   ╚═╝   ╚═╝  ╚═══╝╚═╝     ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝
           ███████╗██╗  ██╗██╗██╗     ██╗
           ██╔════╝██║ ██╔╝██║██║     ██║
           ███████╗█████╔╝ ██║██║     ██║
           ╚════██║██╔═██╗ ██║██║     ██║
           ███████║██║  ██╗██║███████╗███████╗
           ╚══════╝╚═╝  ╚═╝╚═╝╚══════╝╚══════╝
</pre>

**Learn Any Codebase by Explaining It — With Zero Hallucinations.**

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)
![Stdlib Only](https://img.shields.io/badge/core-zero%20dependencies-brightgreen.svg)
![Agent Skills Standard](https://img.shields.io/badge/standard-agentskills.io-purple.svg)

</div>

---

## Why FEYNMAN?

Most AI coding tools dump a wall of code explanations you forget five minutes later—or worse, invent file paths and functions that do not exist.

**FEYNMAN** turns your coding agent into a **Feynman-method tutor** for your real repositories:

- **Asks Before Telling** — Probes what you already know first, spots misconceptions early, and teaches one concept at a time along real user flows.
- **Every Claim Verified** — Checks every `file:line` reference directly against your files before showing it to you, and tells you honestly when something cannot be traced statically.
- **Tracks Your Progress** — Remembers what you have mastered, what confused you, and what to review next in a local `.feynman/` folder.
- **Safe & Read-Only** — Never executes your project code, installs packages, or edits your source files.
- **Zero Dependencies** — Runs on Python 3.10+ standard library only. Works offline.

---

## Quick Start

### 1. Install for Your Agent

Clone this repository and run the installer once:

```bash
# Install for your preferred agent (antigravity | claude | cursor | codex | gemini | all)
python3 feynman/scripts/install.py --agent antigravity --scope user

# Or install into a single project
python3 feynman/scripts/install.py --agent all --scope project --project-root /path/to/your-repo
```

### 2. Start Learning in Chat

Open any codebase in your agent, start a new conversation, and type `/feynman` (or ask naturally):

- *"Help me understand this codebase using FEYNMAN."*
- *"Walk me through what happens when a user submits a form and how it saves to the database."*
- *"Quiz me on the backend API in this repo."*

FEYNMAN will give you a short, plain-language overview of your project, ask one question at a time to gauge your understanding, and guide you through the real code paths.

---

## Supported Agents

| Agent | Install Command | How to Trigger | Official Docs |
| :--- | :--- | :--- | :--- |
| **Antigravity** | `python3 feynman/scripts/install.py --agent antigravity --scope user` | `/feynman` or ask naturally | [Antigravity Skills](https://antigravity.google/docs) |
| **Claude Code** | `python3 feynman/scripts/install.py --agent claude --scope user` | `/feynman` or ask naturally | [Claude Code Skills](https://code.claude.com/docs/en/skills) |
| **Cursor** | `python3 feynman/scripts/install.py --agent cursor --scope user` | `/feynman` or ask naturally | [Cursor Skills](https://cursor.com/docs/context/skills) |
| **Codex CLI** | `python3 feynman/scripts/install.py --agent codex --scope user` | `$feynman` or ask naturally | [Codex Skills](https://developers.openai.com/codex/skills/) |
| **Gemini CLI** | `python3 feynman/scripts/install.py --agent gemini --scope user` | Ask naturally (auto-activates) | [Gemini CLI Skills](https://geminicli.com/docs/cli/skills/) |

---

## Supported Stacks

- **Deep Flow Tracing:** **React (Vite, TypeScript/JavaScript)** + **FastAPI + SQLAlchemy (Python)** — traces UI events, API calls, routes, handlers, and database operations end to end.
- **General Overview:** **Any other language or framework** (Go, Java, Rust, Ruby, etc.) — maps project structure, entrypoints, and dependencies cleanly without guessing.

---

## Good to Know

- **Requirements:** Python 3.10 or newer (no third-party packages required to run the skill).
- **Local State:** FEYNMAN stores its map and your learning progress inside `.feynman/` in the target repo. Add `.feynman/` to your `.gitignore` so personal progress stays out of Git.
- **Static Analysis Limits:** Highly dynamic patterns (like runtime `getattr` dispatch or dynamic URL variables) are flagged as unresolved rather than guessed.
