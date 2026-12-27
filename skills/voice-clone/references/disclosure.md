# Disclosure by platform

Disclosure is text and a place, set per platform in the voice's config entry. `default` covers every platform without its
own rule, and the place defaults to the description.

```json
"disclosure": {
  "default": {"text": "Narrated with a voice model trained on the creator's own voice.", "placement": "description"},
  "youtube": {"placement": "none"},
  "conference-screen": {"placement": "screen"}
}
```

| Placement | What delivery does |
| --- | --- |
| `description` | adds the text to the video's description or caption |
| `screen` | puts the text on screen, and the disclosure gate of `verify_report.py` looks for it in the composition |
| `none` | the video and its description carry only their own words |

Set each platform from its current policy page: platforms differ on whether a creator's own cloned voice needs a label, and
some have a switch in the upload form for it.

`voice_profile.py disclosure NAME --platform youtube` prints the rule that applies. narration.json carries all of them,
and `deliver.py` reads them there.
