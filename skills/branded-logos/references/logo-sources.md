# Logo sources

editbay ships the registry (`../assets/brands.json`) and the tool, not the logos. Trademarks and their artwork stay
with their owners. Point the tool at folders of official marks:

- `--library DIR` on the command line (repeatable, searched first), or
- `EDITBAY_LOGO_DIRS` (folders separated by the platform's path separator), or
- `"logo_dirs": ["...", "..."]` in `~/.config/editbay/config.json` (see `config/config.example.json`).

A registry file name that none of these folders holds stops the run and names the folders searched. A `logo` may
include a subfolder (`mono/descript-black.svg`, `wordmarks/start-gg-wordmark-white.png`); the tool copies it to the
same relative path in the project.

## The library

Keep your logos in one folder with a `catalog.json` and a `CREDITS.md` (file-by-file source, version and date).
Its layout:

| Path | What it holds |
|---|---|
| `<id>.svg` (or `.png` when the owner only publishes raster) | The color mark the registry points at |
| `mono/<id>-black.svg`, `mono/<id>-white.svg` | Single-color versions for light and dark backgrounds |
| `wordmarks/<id>-wordmark*.svg` or `.png` | The name, or mark plus name (`-lockup`), where available |
| `png/<file>.png` | A 2048 px, transparent render of every SVG (resvg; librsvg 2.40 draws some arcs wrong) |
| `catalog.json` | One entry per brand: name, category, brand color `hex`, aliases, `common_aliases`, `plate`, files, source, license, guideline link, notes |

Thumbnail tools read `catalog.json`: pick `files.png` renders for raster work, the mono versions for one-color
treatments, and `hex` for accents. Raster-only marks keep their native size (the catalog notes say so); don't
upscale them past it.

## Where the marks come from

| Source | Used for | Terms |
|---|---|---|
| LobeHub Icons, `@lobehub/icons-static-svg` 1.95.1 | AI labs, models and coding tools (Claude, ChatGPT, Gemini, Codex, Cursor and more) and their `-text`/`-brand` wordmarks | MIT for the set; each mark is its owner's trademark |
| Simple Icons, `simple-icons` 16.35.0 | Most other brands: the package's icon with only its official hex as fill; black and white by the same fill change | CC0 for the set; each owner's trademark guidelines apply |
| Owners' press and brand kits, and official site assets | Wordmarks, game titles, brands neither set carries (Antigravity, Wispr Flow, 2XKO, Tekken 8, Twitch, YouTube and others) | Owner's terms |

No third-party logo sites, nothing drawn or traced. Notes on specific choices: Twitter shows the current X mark
(neither set carries the bird); Cloudflare R2 and D1 show the Cloudflare mark and the Claude model tiers the Claude
mark, since the owners publish no separate marks; marks that are white only get a dark `plate`. Each owner's brand
guidelines still govern use: unaltered marks, clear space, no implied endorsement.

## Adding a brand

Add an entry to `brands.json`: `id`, `name` (shown under the logo), `aliases` (spoken forms as the transcript
writes them, lower case, including common mis-hearings), `logo` (file name, relative to a logo folder),
`common_aliases` for aliases that are ordinary words (or `common_word: true` when every alias is), and `plate` when
the only mark is light. Put the official file, its black and white versions and a 2048 px PNG in the library, add a
`catalog.json` entry and a `CREDITS.md` line. Run `brand_logos.py --check` on a real transcript that says the name,
and read every hit in context.
