# Start with EditBay

In Claude Code, install the plugin. It adds the skills and the local Python tools:

```
claude plugin marketplace add devin-thomas/editbay
claude plugin install editbay@editbay
```

Start a new session and ask for the `video-director` skill.

In Codex, Grok Build or another agent, connect `https://editbay.uppercut-labs.com/mcp` using Streamable HTTP. Call `get_skill` with `video-director`, or search for the step you need. Every skill is also an MCP prompt of the same name.

The hosted service returns text only: instructions, source documents and the Python scripts. It runs nothing. The skills name scripts as `$EB/tools/<name>.py`. Without the plugin, pick a folder for `$EB` (for example `~/editbay`), call `list_tools`, and save every script it lists in `$EB/tools`, because some call their siblings. Check each SHA-256, read what you are about to run, and run it locally with `uv run`. Keep your footage, credentials, brand profiles, voice references and generated runs in a separate local project.

Ask for the video in your own words: what it is for, who watches it and on what, and where your footage is. `video-director` turns each sentence into a file to deliver and starts with the first one you named. To narrate in your own voice, ask for `voice-clone` first.

The six tools are `list_skills`, `search_editbay`, `get_skill`, `read_document`, `list_tools`, and `get_tool`. Read all pages when `nextOffset` is present. The MCP cannot upload, render, record or publish for you.
