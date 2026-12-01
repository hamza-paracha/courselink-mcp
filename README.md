# Brightside MCP

Ask your AI assistant what's due, what changed, or where to find an assignment in D2L Brightspace. Brightside MCP monitors only the courses you choose, and it never submits work or changes anything in Brightspace.

## Let your AI set it up

Give your coding agent this prompt:

> Set up Brightside MCP for me from https://github.com/hamza-paracha/brightside-mcp. Follow its [AGENTS.md](AGENTS.md). My school is `<school name or Brightspace URL>`. Monitor all my current courses.

Replace the school placeholder and change the course scope if you want fewer courses. The agent must be able to run commands on your computer; a cloud-only chat bot can't open your sign-in browser. You'll sign in and complete MFA yourself.

## Quick start

On macOS or Linux, run:

```sh
curl -LsSf https://raw.githubusercontent.com/hamza-paracha/brightside-mcp/main/install.sh | sh
```

Already have [uv](https://docs.astral.sh/uv/)? Try it without cloning:

```sh
uvx --from git+https://github.com/hamza-paracha/brightside-mcp brightside setup
```

Use the installer for a lasting connection: clearing uv's cache can break client entries created by `uvx`.

## Pick your school and connect your assistant

1. Enter your school's name or its Brightspace URL. Any school that grants access to the Brightspace APIs can work. If a name search doesn't find your school, use the URL directly. Non-preset name searches go to D2L's public directory; direct URLs don't.
2. Sign in and complete MFA in the dedicated Chromium window, then select the courses to monitor.
3. Choose your MCP client in setup and reload it. You can also register clients later:

```sh
brightside connect --client claude-desktop --client cursor
```

Supported clients: Claude Desktop (`claude-desktop`), Claude Code (`claude-code`), Codex (`codex`), Codex-based ChatGPT desktop (`chatgpt`, not ChatGPT web), Gemini CLI (`gemini`), and Cursor (`cursor`). For other local MCP clients, use `brightside mcp-config`. See the [setup guide](docs/setup.md) for details.

## What you can ask

- “What's due this week, and which announcements are new?”
- “Find the Lab 4 instructions and starter ZIP. Did either change?”
- “Did I submit Homework 2 on time? Is there any feedback?”
- “Is Quiz 6 still open? What scores and course grades have been released?”

The monitor caches deadlines, announcements, and course materials, keeps earlier versions of downloaded files, and indexes text from supported documents. It also reads submission history and lateness, quiz attempts and availability, and released grades where Brightspace makes them available. Cached material stays readable after a session expires, but new updates require sign-in.

### MCP tools

| Use | Tools |
| --- | --- |
| Courses and updates | `list_courses`, `deadline_digest`, `list_changes` |
| Materials and file versions | `list_items`, `get_item`, `search_documents`, `read_document`, `list_file_versions`, `download_file`, `read_file` |
| Submissions, quizzes, and grades | `list_submissions`, `list_quizzes`, `get_grades` |
| Monitor and sign-in | `brightside_status`, `check_now`, `open_login` |
| Optional [completed-work mailbox](docs/setup.md#completed-work-mailbox) | `automation_context`, `save_completed_work`, `list_completed_work`, `read_completed_work` |

## Privacy and hosting

By default, the monitor listens only on localhost. Its browser profile, session files, catalog, and default downloads stay on your machine. Your connected assistant can receive course data through MCP, so only connect clients you trust. Never share the session files or server token.

- **macOS:** `~/Library/Application Support/Brightside`
- **Linux:** `$XDG_DATA_HOME/brightside` if set to an absolute path, otherwise `~/.local/share/brightside`.
- **Upgrades:** Brightside reuses existing CourseLink state and download folders without moving files. Run `brightside connect` with your client to replace the old MCP entry. The `courselink` command remains an alias.
- **Override:** Set `BRIGHTSIDE_STATE_DIR` consistently for the monitor, CLI, and client. `COURSELINK_STATE_DIR` remains a fallback.

To keep monitoring while your laptop is off, see [Linux server and remote access setup](docs/setup.md#optional-linux-service) and [watchdog and backups](docs/reliability.md).

## Development

From a clone, run:

```sh
uv sync --locked
uv run pytest -q
```

Tests use synthetic data; no school account is needed. [MIT License](LICENSE).
