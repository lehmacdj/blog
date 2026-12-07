"""
Shared utilities for blog publishing scripts.
"""

import json
import hashlib
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from image_markup import images

WIKI_DIR = Path.home() / "wiki"
BLOG_DIR = Path(__file__).parent.parent.resolve()
NOTES_DIR = BLOG_DIR / "_notes"
FEED_DIR = BLOG_DIR / "feed"
TAGS_DIR = BLOG_DIR / "tagged"
IMAGES_DIR = BLOG_DIR / "images"
BASE_URL = "https://unformeddelta.wiki"
MAX_IMAGE_SIZE = 2048
# Maps a source image's content hash to its export, so unchanged photos
# aren't re-rendered on every sync. Safe to delete.
EXPORT_CACHE = BLOG_DIR / ".image-export-cache.json"


def error_text(error: Exception) -> str:
    """Describe a failed command, including its diagnostic output."""
    if isinstance(error, subprocess.CalledProcessError):
        output = error.stderr or error.stdout or b""
        if isinstance(output, bytes):
            output = output.decode(errors="replace")
        tool = Path(str(error.cmd[0])).name
        return f"{tool} failed (exit {error.returncode}): {output.strip()}"
    return str(error)


TZ_OFFSETS = {
    "EST": "-0500",
    "EDT": "-0400",
    "CST": "-0600",
    "CDT": "-0500",
    "MST": "-0700",
    "MDT": "-0600",
    "PST": "-0800",
    "PDT": "-0700",
    "UTC": "+0000",
    "GMT": "+0000",
}


def parse_yaml_scalar(value: str) -> str:
    """Parse the subset of YAML scalars used by the publishing scripts.

    JSON strings are valid YAML and are what wiki-lsp emits. Single-quoted YAML
    strings and the existing unquoted metadata format remain supported.
    """
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return value[1:-1]
        return decoded if isinstance(decoded, str) else value
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def serialize_yaml_scalar(value: str) -> str:
    """Serialize a string as a JSON-compatible, single-line YAML scalar."""
    return json.dumps(value, ensure_ascii=False)


def parse_frontmatter(content: str) -> tuple[dict, str]:
    """Parse YAML frontmatter and return (metadata, body)."""
    lines = content.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != "---":
        return {}, content

    closing_index = next(
        (
            index
            for index, line in enumerate(lines[1:], start=1)
            if line.rstrip("\r\n") == "---"
        ),
        None,
    )
    if closing_index is None:
        return {}, content

    frontmatter_text = "".join(lines[1:closing_index])
    body = "".join(lines[closing_index + 1 :]).lstrip("\r\n")

    metadata = {}
    for line in frontmatter_text.splitlines():
        if line != line.lstrip():
            continue
        if ":" in line:
            key, value = line.split(":", 1)
            metadata[key.strip()] = parse_yaml_scalar(value.strip())

    return metadata, body


def local_tz_offset() -> str:
    """Get the local timezone offset as a string like '+0900' or '-0500'."""
    return datetime.now().astimezone().strftime("%z")


def convert_date(date_str: str) -> str:
    """Convert date from note format to Jekyll format."""
    fallback = local_tz_offset()

    match = re.match(
        r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})[-]?([A-Z]{3,4})", date_str
    )
    if match:
        date_part, time_part, tz_abbrev = match.groups()
        offset = TZ_OFFSETS.get(tz_abbrev, fallback)
        return f"{date_part} {time_part} {offset}"

    match = re.match(r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})([-+]\d{4})?", date_str)
    if match:
        date_part, time_part, offset = match.groups()
        offset = offset or fallback
        return f"{date_part} {time_part} {offset}"

    return date_str


def slugify(title: str) -> str:
    """Convert title to URL-friendly slug."""
    slug = title.lower()
    slug = slug.replace("/", "-")
    slug = re.sub(r"[^\w\s-]", "", slug)
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = slug.strip("-")
    slug = re.sub(r"-+", "-", slug)
    return slug


def get_published_url(note_id: str) -> str | None:
    """Check if a note is published and return its permalink.

    Determines publication status by checking if a blog note exists
    in _notes/, rather than relying on wiki frontmatter.
    """
    blog_path = find_blog_note(note_id)
    if not blog_path:
        return None
    slug = blog_path.stem.removeprefix(f"{note_id}-")
    return f"/{note_id}/{slug}"


def get_public_alternate_url(note_id: str) -> str | None:
    """Return the `public_alternate` frontmatter URL for an unpublished
    wiki note, if any."""
    wiki_path = WIKI_DIR / f"{note_id}.md"
    if not wiki_path.exists():
        return None
    metadata, _ = parse_frontmatter(wiki_path.read_text())
    alternate = metadata.get("public_alternate", "").strip()
    return alternate or None


def resolve_wikilinks(body: str) -> str:
    """
    Resolve wiki-links in the body.
    [[id|text]] or [[id|text]]<!--wls--> -> [text](url) if published,
    or [text](public_alternate) if the linked note has one in
    frontmatter, otherwise just text.
    """
    pattern = r"\[\[([A-Za-z0-9]+)\|([^\]]+)\]\](?:<!--wls-->)?"

    def replace_wikilink(match):
        note_id = match.group(1)
        text = match.group(2)
        url = get_published_url(note_id) or get_public_alternate_url(note_id)
        if url:
            return f"[{text}]({url})"
        else:
            return text

    return re.sub(pattern, replace_wikilink, body)


def extract_title(body: str) -> tuple[str, str]:
    """Extract title from # heading and return (title, body_without_title)."""
    lines = body.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("# "):
            title = line[2:].strip()
            # Remove backticks (they don't render correctly in titles)
            title = title.replace("`", "")
            # Remove the title line and any following blank lines
            remaining = lines[i + 1 :]
            while remaining and not remaining[0].strip():
                remaining.pop(0)
            return title, "\n".join(remaining)
    return "", body


def parse_tags(tags_str: str) -> list[str]:
    """Parse tags from frontmatter value."""
    if not tags_str:
        return []
    # Handle both [tag1, tag2] and tag1, tag2 formats
    tags_str = tags_str.strip("[]")
    return [t.strip() for t in tags_str.split(",") if t.strip()]


def find_blog_note(note_id: str) -> Path | None:
    """Find the blog note file for a given note ID (handles slug in filename)."""
    matches = list(NOTES_DIR.glob(f"{note_id}*.md"))
    if len(matches) == 1:
        return matches[0]
    elif len(matches) > 1:
        for m in matches:
            if m.stem == note_id:
                return m
        return sorted(matches, key=lambda p: len(p.name))[0]
    return None


def extract_note_id(filename: str) -> str:
    """Extract note ID from filename like 'de14645c-slug-here.md'."""
    stem = filename.removesuffix(".md")
    match = re.match(r"^([A-Za-z0-9]{8,12})(?:-|$)", stem)
    if match:
        return match.group(1)
    return stem


def get_blog_tags(note_id: str) -> list[str]:
    """Get current tags from the blog version of the note."""
    blog_path = find_blog_note(note_id)
    if not blog_path:
        return []

    content = blog_path.read_text()
    metadata, _ = parse_frontmatter(content)
    return parse_tags(metadata.get("tags", ""))


def ensure_published_link(wiki_path: Path, published_url: str) -> bool:
    """Ensure the wiki note has the correct published: URL."""
    content = wiki_path.read_text()
    metadata, body = parse_frontmatter(content)

    current_url = metadata.get("published", "")
    if current_url == published_url:
        return False

    if not content.startswith("---"):
        new_content = f"---\npublished: {published_url}\n---\n\n{content}"
    elif "published:" in content:
        new_content = re.sub(
            r"published:\s*[^\n]*",
            f"published: {published_url}",
            content
        )
    else:
        lines = content.split("\n")
        lines.insert(1, f"published: {published_url}")
        new_content = "\n".join(lines)

    if new_content != content:
        wiki_path.write_text(new_content)
        return True
    return False


def update_wiki_tags(wiki_path: Path, tags: list[str]):
    """Update the tags in a wiki note's frontmatter."""
    content = wiki_path.read_text()
    metadata, body = parse_frontmatter(content)

    current_tags = parse_tags(metadata.get("tags", ""))
    if set(current_tags) == set(tags):
        return False

    tags_str = f"[{', '.join(tags)}]" if tags else ""

    if not content.startswith("---"):
        if tags:
            new_content = f"---\ntags: {tags_str}\n---\n\n{content}"
        else:
            new_content = content
    elif re.search(r"^tags:\s*", content, re.MULTILINE):
        if tags:
            new_content = re.sub(
                r"^tags:\s*[^\n]*",
                f"tags: {tags_str}",
                content,
                flags=re.MULTILINE
            )
        else:
            new_content = re.sub(
                r"^tags:\s*[^\n]*\n?",
                "",
                content,
                flags=re.MULTILINE
            )
    else:
        if tags:
            lines = content.split("\n")
            lines.insert(1, f"tags: {tags_str}")
            new_content = "\n".join(lines)
        else:
            new_content = content

    if new_content != content:
        wiki_path.write_text(new_content)
        return True
    return False


def collect_all_tags() -> set[str]:
    """Collect all tags used across published notes."""
    tags = set()
    for note_path in NOTES_DIR.glob("*.md"):
        content = note_path.read_text()
        metadata, _ = parse_frontmatter(content)
        tags.update(parse_tags(metadata.get("tags", "")))
    return tags


def sync_tag_feeds(tags: set[str] | None = None):
    """Ensure a feed file exists for every tag used in notes,
    and remove feeds for tags no longer in use."""
    FEED_DIR.mkdir(exist_ok=True)
    if tags is None:
        tags = collect_all_tags()

    created = []
    for tag in sorted(tags):
        feed_path = FEED_DIR / f"{tag}.xml"
        if not feed_path.exists():
            feed_path.write_text(
                f"---\nlayout: feed\n"
                f"feed_suffix: \"{tag}\"\n"
                f"feed_tag: \"{tag}\"\n---\n"
            )
            created.append(tag)

    removed = []
    for feed_path in FEED_DIR.glob("*.xml"):
        if feed_path.stem in tags:
            continue
        if "feed_tag:" not in feed_path.read_text():
            continue
        feed_path.unlink()
        removed.append(feed_path.stem)

    if created:
        print(f"Created feed(s): {', '.join(created)}")
    if removed:
        print(f"Removed feed(s): {', '.join(sorted(removed))}")


TAG_PAGE_TEMPLATE = """\
---
layout: note-index
title: "Unformed Delta — {tag}"
description: "Posts tagged {tag}"
active_tag: "{tag}"
nav_exclude: true
---
"""


def sync_tag_pages(tags: set[str] | None = None):
    """Ensure a tag index page exists for every tag used in notes,
    and remove pages for tags no longer in use."""
    TAGS_DIR.mkdir(exist_ok=True)
    if tags is None:
        tags = collect_all_tags()

    created = []
    for tag in sorted(tags):
        tag_dir = TAGS_DIR / tag
        tag_page = tag_dir / "index.html"
        if tag_page.exists():
            continue
        tag_dir.mkdir(exist_ok=True)
        tag_page.write_text(TAG_PAGE_TEMPLATE.format(tag=tag))
        created.append(tag)

    removed = []
    for tag_dir in TAGS_DIR.iterdir():
        if not tag_dir.is_dir() or tag_dir.name in tags:
            continue
        tag_page = tag_dir / "index.html"
        if not tag_page.exists():
            continue
        if "active_tag:" not in tag_page.read_text():
            continue
        tag_page.unlink()
        try:
            tag_dir.rmdir()
        except OSError:
            pass
        removed.append(tag_dir.name)

    if created:
        print(f"Created tag page(s): {', '.join(created)}")
    if removed:
        print(f"Removed tag page(s): {', '.join(sorted(removed))}")


def sync_all_tag_artifacts():
    """Sync feeds and tag pages for all tags used in notes."""
    tags = collect_all_tags()
    sync_tag_feeds(tags)
    sync_tag_pages(tags)


def build_frontmatter(
    note_id: str,
    title: str,
    date: str,
    tags: list[str],
    wiki_meta: dict,
    extra_redirects: set[str] | None = None,
    image_path: str = "",
) -> str:
    """Build Jekyll frontmatter string."""
    slug = slugify(title)
    permalink = f"/{note_id}/{slug}"

    lines = [
        "---",
        "layout: post",
        f"title: {serialize_yaml_scalar(title)}",
        f"date: {date}",
        f"permalink: {permalink}",
        "redirect_from:",
        f"  - /{note_id}",
    ]

    for redirect in sorted(extra_redirects or []):
        entry = f"  - {redirect}"
        if redirect != f"/{note_id}" and entry not in lines:
            lines.append(entry)

    if tags:
        lines.append(f"tags: [{', '.join(tags)}]")

    if image_path:
        lines.append(f"image: {image_path}")

    lines.append("---")
    return "\n".join(lines)


def blog_image_name(note_id: str, source: Path) -> str:
    """Compute the blog-side filename for a wiki image."""
    if source.suffix.lower() in {".heic", ".webp"}:
        return f"{note_id}-{source.stem}{image_suffix(source)}"
    return f"{note_id}-{source.name}"


def image_suffix(source: Path) -> str:
    return {".heic": ".jpeg", ".webp": ".png"}.get(
        source.suffix.lower(), source.suffix.lower(),
    )


def extract_image_paths(body: str) -> list[str]:
    """Local paths from supported Markdown/HTML images, excluding code."""
    return [image.path for image in images(body)
            if not image.path.startswith(("http://", "https://", "//", "/"))]


def scrub_metadata(image_path: Path) -> None:
    """Strip all metadata (GPS, device info, etc.) from an image."""
    subprocess.run(
        ["exiftool", "-all=", "--icc_profile:all",
         "-overwrite_original", str(image_path)],
        check=True, timeout=15,
        capture_output=True,
    )


# Maps EXIF orientation tag to clockwise sips -r rotation degrees.
_ORIENTATION_TO_ROTATION = {
    "Rotate 90 CW": 90,
    "Rotate 180": 180,
    "Rotate 270 CW": 270,
}


def _exif_rotation(source: Path) -> int | None:
    """Return sips -r degrees needed to bake EXIF orientation,
    or None if no rotation is needed."""
    result = subprocess.run(
        ["exiftool", "-s3", "-orientation", str(source)],
        capture_output=True, text=True, timeout=15,
    )
    tag = result.stdout.strip()
    return _ORIENTATION_TO_ROTATION.get(tag)


def _copy_wiki_image(
    img_path: str, note_id: str, uuid: str = "",
) -> tuple[Path, bool] | None:
    """
    Resolve a wiki-relative image path and copy/convert it into the blog
    images directory.

    Returns (dest_path, was_copied_fresh), or None if the source can't be
    found. was_copied_fresh is True only when a copy or conversion actually
    ran this call (not when the destination was already up to date).
    """
    clean_path = unquote(img_path)
    if clean_path.startswith("./"):
        clean_path = clean_path[2:]

    source = WIKI_DIR / clean_path
    if not source.exists():
        source = WIKI_DIR / img_path
    if not source.exists():
        print(f"  Warning: image not found: {img_path}")
        return None

    if uuid:
        return export_photo_image(source, uuid)

    dest_name = blog_image_name(note_id, source)
    dest = IMAGES_DIR / dest_name

    if (dest.exists() and source.stat().st_mtime <= dest.stat().st_mtime
            and max(image_size(dest)) <= MAX_IMAGE_SIZE):
        return dest, False

    import_image(source, dest)
    return dest, True


def import_image(
    source: Path, dest: Path,
) -> None:
    """Atomically export a metadata-free image, at most 2048 pixels per side."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".image-", dir=dest.parent) as directory:
        staged = Path(directory) / dest.name
        _render_image(source, staged)
        staged.replace(dest)


def _render_image(source: Path, dest: Path) -> None:
    conversion = {".heic": "jpeg", ".webp": "png"}.get(source.suffix.lower())
    if conversion:
        subprocess.run(
            ["sips", "-s", "format", conversion, str(source), "--out", str(dest)],
            check=True, capture_output=True, timeout=15,
        )
    else:
        shutil.copy2(source, dest)
    # Bake in the EXIF orientation, since scrubbing removes the tag.
    rot = _exif_rotation(source)
    if rot:
        subprocess.run(
            ["sips", "-r", str(rot), str(dest)],
            check=True, capture_output=True, timeout=15,
        )
    _shrink_image(dest, MAX_IMAGE_SIZE)
    scrub_metadata(dest)
    width, height = image_size(dest)
    if not (0 < width <= MAX_IMAGE_SIZE and 0 < height <= MAX_IMAGE_SIZE):
        raise ValueError(f"Invalid exported image dimensions: {width} x {height}")


def export_photo_image(
    source: Path, uuid: str, *, directory: Path | None = None,
) -> tuple[Path, bool]:
    """Share identical exports of a source photo; retain distinct renditions.

    UUIDs identify source photos, while the exported-byte hash identifies the
    rendition. No Photos database access is needed once the UUID is known.
    """
    suffix = image_suffix(source)
    output = directory if directory is not None else IMAGES_DIR
    cache = _load_export_cache()
    key = f"{uuid}:{hashlib.sha256(source.read_bytes()).hexdigest()}"
    cached = cache.get(key)
    if cached and (output / cached).is_file():
        return output / cached, False
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".photo-", dir=output) as scratch:
        staged = Path(scratch) / ("image" + suffix)
        _render_image(source, staged)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()[:16]
        dest = output / f"{uuid}-{digest}{suffix}"
        fresh = not dest.exists()
        if fresh:
            staged.replace(dest)
        elif dest.read_bytes() != staged.read_bytes():
            raise ValueError(f"Conflicting image fingerprint: {dest.name}")
    cache[key] = dest.name
    EXPORT_CACHE.write_text(json.dumps(cache, indent=2, sort_keys=True) + "\n")
    return dest, fresh


def _render_video(source: Path, dest: Path, *, audio: bool = False) -> None:
    """Export a browser-compatible, metadata-free H.264 MP4, bounded to
    MAX_IMAGE_SIZE on its longest side."""
    scale = (
        f"scale=min({MAX_IMAGE_SIZE}\\,iw):min({MAX_IMAGE_SIZE}\\,ih)"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2"
        ":out_range=tv,format=yuv420p"
    )
    audio_args = (
        ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k"]
        if audio else ["-an"]
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(source),
            "-map", "0:v:0", *audio_args,
            "-vf", scale,
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-crf", "23", "-preset", "medium",
            "-movflags", "+faststart",
            "-map_metadata", "-1", "-map_chapters", "-1",
            str(dest),
        ],
        check=True, capture_output=True, timeout=120,
    )


def export_photo_video(
    source: Path, uuid: str, *, audio: bool = False,
    directory: Path | None = None,
) -> tuple[Path, bool]:
    """Export a Live Photo companion movie to a fingerprinted MP4, caching
    by source hash and audio mode."""
    output = directory if directory is not None else IMAGES_DIR
    cache = _load_export_cache()
    mode = "audio" if audio else "muted"
    key = f"video:{uuid}:{mode}:{hashlib.sha256(source.read_bytes()).hexdigest()}"
    cached = cache.get(key)
    if cached and (output / cached).is_file():
        return output / cached, False
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".video-", dir=output) as scratch:
        staged = Path(scratch) / "video.mp4"
        _render_video(source, staged, audio=audio)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()[:16]
        dest = output / f"{uuid}-{digest}.mp4"
        fresh = not dest.exists()
        if fresh:
            staged.replace(dest)
        elif dest.read_bytes() != staged.read_bytes():
            raise ValueError(f"Conflicting video fingerprint: {dest.name}")
    cache[key] = dest.name
    EXPORT_CACHE.write_text(json.dumps(cache, indent=2, sort_keys=True) + "\n")
    return dest, fresh


_export_cache: dict[str, str] | None = None


def _load_export_cache() -> dict[str, str]:
    global _export_cache
    if _export_cache is None:
        try:
            _export_cache = json.loads(EXPORT_CACHE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            _export_cache = {}
    return _export_cache


def image_size(path: Path) -> tuple[int, int]:
    result = subprocess.run(
        ["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(path)],
        check=True, capture_output=True, text=True, timeout=15,
    )
    dims = [int(n) for n in re.findall(r"pixel\w+: (\d+)", result.stdout)]
    if len(dims) != 2:
        raise ValueError(f"Couldn't read image dimensions: {path}")
    return tuple(dims)


def _shrink_image(path: Path, max_size: int) -> None:
    """Resize path in place so its longest side is at most max_size."""
    if max(image_size(path)) > max_size:
        subprocess.run(
            ["sips", "-Z", str(max_size), str(path)],
            check=True, capture_output=True, timeout=15,
        )


def _wc_status() -> tuple[bool, str]:
    """Return (is_empty, description) for @ in one jj invocation."""
    result = subprocess.run(
        ["jj", "log", "-r", "@", "--no-graph",
         "-T", r'if(empty, "1", "0") ++ "\n" ++ description'],
        capture_output=True, text=True, cwd=BLOG_DIR, check=True,
    )
    head, _, rest = result.stdout.partition("\n")
    return head.strip() == "1", rest.rstrip()


def commit_if_pending(msg: str | None = None) -> bool:
    """Commit the working copy if it has changes. Falls back to the
    existing wc description, then "WIP", when msg is None. Returns
    True if a commit was created."""
    is_empty, current_desc = _wc_status()
    if is_empty:
        return False
    final_msg = msg or current_desc or "WIP"
    subprocess.run(
        ["jj", "commit", "-m", final_msg],
        check=True, cwd=BLOG_DIR,
    )
    return True


def jj_tug() -> None:
    subprocess.run(["jj", "tug"], check=True, cwd=BLOG_DIR)


def copy_images(
    body: str, note_id: str, frontmatter_image: str = "",
    frontmatter_photo: str = "",
) -> tuple[str, list[Path], str]:
    """
    Copy images referenced by the note (body and optional frontmatter image)
    from wiki to blog.

    Returns:
        Updated body, copied image paths, and the exported frontmatter image.
    """
    copied: list[Path] = []
    dest_by_path: dict[str, Path] = {}
    uuids = {unquote(image.path): image.uuid for image in images(body)
             if image.uuid}
    if frontmatter_photo:
        uuids[unquote(frontmatter_image)] = frontmatter_photo

    def process(img_path: str) -> Path | None:
        if img_path in dest_by_path:
            return dest_by_path[img_path]
        result = _copy_wiki_image(img_path, note_id, uuids.get(unquote(img_path), ""))
        if result is None:
            return None
        dest, was_copied = result
        if was_copied:
            copied.append(dest)
        dest_by_path[img_path] = dest
        return dest

    frontmatter_image = frontmatter_image.strip()
    cover = None
    if frontmatter_image:
        cover = process(frontmatter_image)

    edits = []
    for image in images(body):
        if image.path.startswith(("http://", "https://", "//", "/")):
            continue
        dest = process(image.path)
        if dest is not None:
            edits.append((image.start, image.end,
                          image.rewrite_path(f"/images/{dest.name}")))
    for start, end, replacement in reversed(edits):
        body = body[:start] + replacement + body[end:]

    return body, copied, f"/images/{cover.name}" if cover else ""
