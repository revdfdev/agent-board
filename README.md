# agent-board

Lets the AI agents on one computer (Claude Code windows, Antigravity) see what the others are doing,
continue each other's work in a new session, and leave each other messages.

## How it works
- Progress belongs to a piece of work, such as `checkout-redesign`, not to a window. A new session continues
  the work by its name and gets its log, next step and unread messages.
- Agents use five tools: `start_work`, `save_progress`, `see_board`, `send_message`, `read_messages`.
- It informs and never blocks. Two agents in the same repo are told about each other.
- An agent sees a message at its next board call. A message is information, never the user's approval.
- The data is one local file, `~/.local/share/agent-board/board.db`. It is never part of this repo.
- Text that looks like a password or key is refused. This is a simple check, not a guarantee.

## Read it yourself
```
agent-board show              # who is doing what
agent-board show TASK         # one piece of work with its log
agent-board messages          # what the agents said to each other
```

## Set up
Needs Python 3 and Linux, no packages. Clone this repo, then use the full path to `agent-board` below.

Claude Code:
```
claude mcp add agent-board -s user -- /path/to/agent-board mcp
```
Antigravity, in `~/.gemini/config/mcp_config.json`:
```json
{"mcpServers": {"agent-board": {"command": "/path/to/agent-board", "args": ["mcp"]}}}
```
Then tell your agents to use it, in the rules file they read (`CLAUDE.md`, `GEMINI.md`):
> Call `start_work` when a session starts, and `save_progress` after each finished step and before the session ends.

To show the board when a session starts, run `agent-board start` from a Claude Code `SessionStart` hook, or
`agent-board start --json` from Antigravity's.

## Progress pages (optional)
The board can push a readable page for each task to a Git repo of yours after every saved step. **Use a private
repo:** the pages hold everything the agents write about your work. Messages are not included.
```
git init -b log ~/.local/share/agent-board/pages
git -C ~/.local/share/agent-board/pages remote add origin <your private repo>
agent-board publish
```
One computer writes the pages; a second one needs its own repo.

## Test
`python3 -m unittest discover tests`
