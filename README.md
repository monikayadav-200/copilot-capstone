# PageTurn

PageTurn is a small, local reading log. Keep a shelf of books, record the
pages you read each day, pause or finish a book, and see daily and weekly
page totals. Your reading history is stored in a local SQLite database.

## Run locally

Use Python 3.11 or newer:

```bash
python -m pip install -r requirements.txt
python -m readinglog
```

Then open <http://127.0.0.1:5000>. The app listens only on your computer and
stores its database at `instance/reading.sqlite3`.

## Run tests

```bash
python -m unittest discover -s tests -v
```

## Jira-driven agentic SDLC

The **SDLC Orchestrator** coordinates eight specialists for the capstone
workflow, one stage at a time. It reads a real Jira story via the official
Atlassian Cloud MCP server and presents each proposed document section for
your approval before saving it.

### Connect Jira

1. Open this folder in VS Code and select the **Copilot** session target.
   The workspace [MCP configuration](.mcp.json) points to Atlassian's
   `https://mcp.atlassian.com/v2/mcp` endpoint.
2. Open **Chat: Open Customizations** > **MCP Servers**, start **atlassian**,
   review its trust and permission prompts, and authenticate with Atlassian
   in the browser. Choose the Jira site you want to use. Organization policy
   and your Jira permissions may affect access. The server exposes write tools
   as well as read tools; review any tool approval and do not authorize writes
   unless you intend to change Jira. Never put tokens in the repository or chat.
3. Start a new Copilot chat. Verify the connection with a read-only request
   for an issue you can access, and check that an Atlassian MCP tool actually
   ran. If the server isn't listed, see the [VS Code MCP setup
   guide](https://code.visualstudio.com/docs/agent-customization/mcp-servers)
   and [Atlassian setup
   guide](https://support.atlassian.com/atlassian-ai-gateway/docs/get-started-with-the-atlassian-remote-mcp-server/).
   Connecting and authenticating must be completed by you.
4. In **Chat: Open Customizations** > **Agents**, confirm that **SDLC
   Orchestrator** and its specialists are discovered. Enable the available
   agent/subagent tools for the session, and review tool-approval prompts.

### Run a story

Select **SDLC Orchestrator** in Copilot chat and send a real Jira issue key
or URL, for example:

```text
Run the next SDLC stage for Jira issue YOUR-PROJECT-123.
```

Replace the example with your issue. The orchestrator reads it through Jira
MCP, asks clarifying questions, and delegates to the appropriate specialist.
Review the complete proposed section in chat. Ask for revisions if needed;
then explicitly approve the exact draft. Only then should the orchestrator
save it and stop. If the conversation is lost before approval, provide the
draft again for review and approval.

For the next stage, manually invoke the orchestrator again for the same issue
and attach or name the previously approved file, for example:

```text
Run the next stage for YOUR-PROJECT-123 using requirements.md.
```

The stages and shared output files are:

| Stage | Output |
| --- | --- |
| Requirements | `requirements.md` |
| Architecture | `architecture.md` |
| Design review | `design-review.md` |
| Planning | `impl-plan.md` |
| Implementation | approved code and tests, then `implementation.md` |
| Review | `code-review.md` |
| Verify | `verification.md` |
| PR preparation | `pr-draft.md` and `CHANGELOG.md` |

Each approved document contains a separate section per Jira key, so subsequent
stories update the same files without replacing other stories. The
orchestrator creates `sdlc-state.md` after the first approval to track
approvals, evidence, and blockers across sessions. A changed Jira story or
upstream decision may require reapproval.

Implementation requires your explicit authorization after plan approval.
committing requirements, pushing, creating a PR, or changing Jira needs
separate permission. Before PR publication, confirm the intended repository,
source branch, base branch, and diff. An approved PR draft is not permission
to publish it.

The customizations are instructions to Copilot, not a hard security or
workflow enforcement mechanism. Check the actual specialist/tool calls,
proposed changes, and test evidence. Jira authentication, MCP access, and
end-to-end agent behavior require a live session and are not established
merely by adding the configuration.
