# Goal conditions for long runs

Claude Code's `/goal` keeps a session working until a condition holds. A small model checks the condition after each
turn by reading the transcript only, so the condition names lines the run prints.

```
/goal The edit in <folder> is done when all of these lines have been printed in this session, in this order:
(1) "PASS" from edit_brief.py check EDIT.md; (2) the path or link of the first draft, sent before <first-draft time>;
(3) "PASS" from verify_report.py on the file being delivered; (4) deliver.py output
"delivered N files to <folder>/deliver", with the folder's full path; (5) "PASS" from edit_brief.py check EDIT.md
--finished. When a gate fails, fix the cause and run it again. After the same gate fails three times, change the
method and say which one is next.
```

- Every line comes from a tool. "Looks great" becomes the measurement or the side-by-side sheet that shows it.
- Line 5 is the finish line: each sentence of the request points at a file on disk.
- Put the delivery time in the condition. At that time the best complete version goes to the creator.
- Prepare paid generation and publishing up to the last step and list them in `HUMAN_QUEUE.md`; each runs on the creator's
  yes while the rest of the goal continues.
- Set the permission mode the run needs before starting it.
