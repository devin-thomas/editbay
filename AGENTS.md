# EditBay contributor contract

This is the public, portable editing toolkit. Skills describe workflows; Python tools perform local operations; the hosted MCP serves the committed skills, references, guides and script source as read-only text.

Keep personal profiles, credentials, voice assets, provider logs, recordings, generated productions, and workstation configuration outside this repository. Use local configuration and neutral placeholders. Never add a production artifact as a test fixture without a privacy and rights review.

Run `python3 scripts/check_public.py` and `python3 scripts/validate.py` after changes. Run the full MCP checks for service changes. Every gate has a test that fails on a planted fault. State what ran and what it measured.

The content build reads the committed bytes of a clean checkout and records the commit and each document's hash.

The hosted service reads its bundled text and nothing else. Paid services and persistent settings run once the user has said yes.
