# Blog Codebase

Jekyll blog that syncs notes from `~/wiki/`.

## Key Files
- `bin/publish-note` / `bin/sync-notes` - Publishing scripts
- `bin/sync-photos` - Publishes captioned photos from the Photos library as `photo`-tagged notes (blog-only: no wiki note; dated when the photo was taken, and plain `sync-photos` re-syncs date and caption from Photos; source recorded as `photo: <uuid>` frontmatter, opted-out photos in the gitignored `_ignored-photos.txt` so they stay private; caption edits during triage are written back to Photos; tags are prefilled from Photos keywords (new ones flagged), and after publishing every run sets the photo's keywords to the post's tags minus `photo`; photo posts are untitled unless given a title: `untitled: true` with an auto caption-summary `title` used only for metadata, permalink `/<id>`, rendered as thumbnail + caption in `_includes/note-list.html`, no heading in `post.html`, no `<title>` in feeds; Live Photos can optionally be exposed as looping or single-playback H.264 MP4 movies via triage `m`, `publish --movie loop|once [--audio]`, or `movie: loop|once` + optional `movie_audio: true` frontmatter, with audio stripped by default and the still image kept as poster/thumbnail)
- `bin/blog_utils.py` - Shared utilities
- `bin/migrate-images` - Dry-run / `--apply` migration of existing exports. All raster exports are at most 2048px; Photos-linked assets use UUID plus an exported-content fingerprint so crops remain distinct and identical exports share storage. UUIDs live in image markers or `image_photo:` wiki cover metadata; exporting a known UUID requires no database lookup.
- `bin/photos.py`, `bin/image_captions.py`, `bin/image_markup.py` - Shared Photos lookup and image alt-text sync. A `<!-- photo-alt: UUID -->` comment beside an image makes Photos canonical for its alt text; add `manual` before `-->` to preserve independent alt text. Wiki notes own their markers. New images get caption defaults or a conflict prompt; `sync-notes --review-images <id>` revisits existing images. `sync-photos` also refreshes linked wiki/blog alt text without publishing unrelated wiki edits. See README.md.
- `_notes/` - Published posts (`{id}-{slug}.md`)
- `index.html` - Home page with tag filtering

## Testing
- use `jekyll serve` to spin up a development version of the site
- visit the site at http://localhost:4000 to see the rendered version of the site
- run unit tests from the repo root: `PYTHONPATH=bin python3 -m unittest discover -s bin`
- tag-filter-tests.html has tests that demonstrate behavior for the tag bar on the main page
