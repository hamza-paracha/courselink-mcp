# CourseLink MCP

<p align="center"><img src="assets/alfred-courselink.png" alt="Alfred smashes the CourseLink logo with a mallet and says “downloaded.”" width="560"></p>

**Find out what’s due, what changed, and where the instructions are.** CourseLink MCP connects your school's D2L Brightspace account to an MCP-compatible assistant. It monitors the courses you choose, downloads files in the background, and keeps older versions when files change.

[Quick start](#quick-start) · [Setup and tool reference](docs/setup.md) · [Remote hosting and Mac sync](#run-it-on-a-server)

## What you can ask

| Ask your assistant | What you get |
| --- | --- |
| “What’s due this week?” | Upcoming assignments, quizzes, and other deadlines across your monitored courses |
| “Anything new since my last check?” | New announcements, updated materials, and file changes, with the last check time |
| “Find the Lab 4 instructions and starter ZIP.” | Links, searchable document text, and original files |
| “Did I submit homework.zip? Was it late?” | Matching attempts, filenames, timestamps, and lateness |
| “Is Quiz 6 still open? What did I score?” | Quiz availability, completed attempts, and released grades |

Brightspace access is read-only. Routine updates come from a local cache, so the assistant can tell you when it last checked and flag incomplete results. Cached materials remain available if your login expires.

## Quick start

On macOS or Linux, run this in a terminal:

```sh
curl -LsSf https://raw.githubusercontent.com/hamza-paracha/courselink-mcp/main/install.sh | sh
```

Choose your school, sign in and complete MFA in Chromium, then select the courses and clients you want to use. Downloads default to the private state directory. The monitor and client connection stay on your computer.

Already have [uv](https://docs.astral.sh/uv/)? You can also try the setup without cloning:

```sh
uvx --from git+https://github.com/hamza-paracha/courselink-mcp courselink setup
```

Use the installer for a durable MCP connection: entries made by `uvx` reference its cache, which can be cleared. For agent-assisted setup, see [AGENTS.md](AGENTS.md).

## Schools

Use any school that runs D2L Brightspace and allows access to its Brightspace APIs. Enter your school's Brightspace URL directly, or search by institution name. Presets include Guelph, McMaster, Queen's, Carleton, and Waterloo. Non-preset name searches send the name to D2L's public directory; direct URLs do not. If the directory does not list your school, use its Brightspace URL.

`courselink school` shows the current school. Existing Guelph setups keep working. For another school, use a separate private state directory if you already have a course catalog or selections.

## Supported clients

Setup can register the local MCP server with Claude Desktop, Claude Code, Codex, the Codex-based ChatGPT desktop app, Gemini CLI, and Cursor. For example, run `courselink connect --client claude-desktop --client cursor` and reload the clients. The ChatGPT web app is not a local stdio client. Other local MCP clients can use `courselink mcp-config`.

## Develop from a clone

```sh
uv sync --locked
uv run courselink setup
uv run pytest -q
```

## Run it on a server

Host the monitor on Linux to keep it running while your laptop is off. Use an authenticated connection for remote MCP access. The Mac bridge can bring files and course catalogs into your local course folders. It verifies downloads and preserves local edits. [Server and Mac setup](docs/setup.md#optional-linux-service)

The private mailbox can hold requested ZIP deliverables from a connected coding assistant. Run `courselink sync-results` from a configured Mac bridge to retrieve them. [Mailbox setup](docs/setup.md#completed-work-mailbox)

## Reference

[Quiz tracking](docs/quizzes.md) · [Submission history](docs/submissions.md) · [Watchdog and backups](docs/reliability.md) · [MIT license](LICENSE)
