# Private things in screen footage

A screen recording shows whatever was on the screen. Remove private things at the source, cover what stays, and prove
the result by reading the output.

## Before recording

- A clean browser profile or a demo account: no bookmarks, history suggestions, other tabs or saved logins.
- A page that needs a sign-in uses the demo account the brief names.
- Notifications off; only the window being filmed open.

## The standing list

Crop or cover every one of these:

| On screen | Treatment |
|---|---|
| Browser tabs, address bar, bookmarks, new-tab page | crop the browser chrome; crop the taskbar, dock and file browser |
| Email addresses outside the project's own domain, account names, avatars | cover |
| IP addresses, loopback, tailnet and machine names, device names | cover, or record the public address |
| API keys, tokens, `.env` files, dashboards showing them | cover, and ask the creator to rotate any key that was on camera |
| Checkout, payment, phone and address fields | cover the whole screen, not only the field |
| Private pages (notes, run sheets, guides, chat) | cover the whole stretch |
| Code excerpts | read them for names, paths and keys before they go in |

## The patterns file

`privacy.txt` in the project, one regular expression per line. Loopback, private and tailnet addresses are built into
the check already. Add the project's own words:

```text
# any email outside the project's domain
[\w.+-]+@(?!example\.com\b)[\w-]+\.\w+
# headings of the private page
Run of show
# account and device names
Jamie's (iPhone|MacBook)
# a blind comparison: the names being judged stay off screen until the reveal
Model Alpha|Model Beta
```

For a blind comparison, neutralise labels, logos, file names and code excerpts too, and check the judging section by
itself (`ffmpeg -ss A -to B -i cut.mp4 -c copy judging.mp4`).

## Cover, then prove

```bash
uv run $EB/tools/leak_check.py cut.mp4 --patterns privacy.txt --windows 12.0:19.5,44.0:47.2
```

`--windows` lists the covered stretches; every frame around each end is read. A leak prints its frames, box, and the
cover window that hides it (0.5 s of pad each side: covers ending on the last detected frame have let 5 to 14 frames
through), plus a command that paints the covers. Run it on the whole output, not only the stretches you edited.
