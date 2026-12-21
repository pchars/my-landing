#!/usr/bin/env python3
"""Build the static site into dist/.

Standard library only. Usage:

    python build.py                       # site URL from content/profile.json
    python build.py --site-url https://example.com
    SITE_URL=https://example.com python build.py
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
CONTENT = ROOT / "content"

LANGS = ("en", "ru")
DEFAULT_LANG = "en"
LANG_PATHS = {"en": "/", "ru": "/ru/"}
OG_LOCALES = {"en": "en_US", "ru": "ru_RU"}

MONTHS = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "ru": ["янв.", "февр.", "март", "апр.", "май", "июнь", "июль", "авг.", "сент.", "окт.", "нояб.", "дек."],
}

# The analyzer in seo-analyzer accepts these ranges without a warning.
TITLE_RANGE = (30, 65)
DESCRIPTION_RANGE = (70, 160)


class BuildError(Exception):
    pass


# --- content -----------------------------------------------------------------

def load_json(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def localize(node, lang: str):
    """Collapse every {"en": ..., "ru": ...} object to the value for one language."""
    if isinstance(node, dict):
        if node and set(node) <= set(LANGS):
            return localize(node.get(lang, node.get(DEFAULT_LANG)), lang)
        return {key: localize(value, lang) for key, value in node.items()}
    if isinstance(node, list):
        return [localize(item, lang) for item in node]
    return node


def format_date(value: str, lang: str) -> str:
    """'2025-12' -> 'Dec 2025', '2017' -> '2017'."""
    if not value:
        return ""
    parts = value.split("-")
    if len(parts) == 1:
        return parts[0]
    return f"{MONTHS[lang][int(parts[1]) - 1]} {parts[0]}"


# --- templates: a small Mustache subset --------------------------------------

TOKEN = re.compile(r"\{\{\{\s*([\w.]+)\s*\}\}\}|\{\{\s*([#^/])?\s*([\w.]+)\s*\}\}")
MISSING = object()


def parse_template(source: str):
    root: list = []
    stack: list = [(None, root)]
    position = 0
    for match in TOKEN.finditer(source):
        if match.start() > position:
            stack[-1][1].append(("text", source[position:match.start()]))
        position = match.end()
        if match.group(1):
            stack[-1][1].append(("raw", match.group(1)))
            continue
        kind, name = match.group(2), match.group(3)
        if kind in ("#", "^"):
            children: list = []
            stack[-1][1].append(("section" if kind == "#" else "inverted", name, children))
            stack.append((name, children))
        elif kind == "/":
            opened, _ = stack.pop()
            if opened != name:
                raise BuildError(f"Template closes {{{{/{name}}}}} but {{{{#{opened}}}}} is open")
        else:
            stack[-1][1].append(("var", name))
    if len(stack) != 1:
        raise BuildError(f"Template section {{{{#{stack[-1][0]}}}}} is never closed")
    if position < len(source):
        root.append(("text", source[position:]))
    return root


def lookup(name: str, stack: list):
    if name == ".":
        return stack[-1]
    first, *rest = name.split(".")
    value = MISSING
    for frame in reversed(stack):
        if isinstance(frame, dict) and first in frame:
            value = frame[first]
            break
    for part in rest:
        if isinstance(value, dict) and part in value:
            value = value[part]
        else:
            return MISSING
    return value


def render_nodes(nodes: list, stack: list) -> str:
    out = []
    for node in nodes:
        kind = node[0]
        if kind == "text":
            out.append(node[1])
        elif kind in ("var", "raw"):
            value = lookup(node[1], stack)
            if value is MISSING:
                raise BuildError(f"Template variable {node[1]!r} is not defined")
            text = "" if value is None else str(value)
            out.append(text if kind == "raw" else html.escape(text, quote=True))
        else:
            value = lookup(node[1], stack)
            empty = value is MISSING or value in (None, False, "", [], {})
            if kind == "inverted":
                if empty:
                    out.append(render_nodes(node[2], stack))
            elif not empty:
                items = value if isinstance(value, list) else [value]
                for item in items:
                    out.append(render_nodes(node[2], stack + [item]))
    return "".join(out)


def render_template(name: str, context: dict) -> str:
    source = (SRC / "templates" / name).read_text(encoding="utf-8")
    return render_nodes(parse_template(source), [context])


# --- assets ------------------------------------------------------------------

def minify_css(source: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*([{};,])\s*", r"\1", text)
    text = re.sub(r":\s+", ":", text)
    return text.replace(";}", "}").strip()


def minify_js(source: str) -> str:
    """Drop comments and indentation. Keeps line breaks, so it never changes meaning."""
    text = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    lines = (line.strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line and not line.startswith("//"))


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:10]


def hashed_name(logical: str, data: bytes, minified: bool = False) -> str:
    stem, dot, extension = logical.rpartition(".")
    suffix = f".min.{extension}" if minified else f"{dot}{extension}"
    return f"{stem}.{content_hash(data)}{suffix}"


def rewrite_asset_urls(text: str, names: dict) -> str:
    if not names:
        return text
    pattern = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    return re.sub(rf"/assets/({pattern})(?![\w.-])", lambda m: f"/assets/{names[m.group(1)]}", text)


def build_assets(out_dir: Path) -> dict:
    """Copy fonts and images, minify CSS and JS. Every file gets a content hash
    in its name, so /assets/* can be cached forever."""
    assets_dir = out_dir / "assets"
    assets_dir.mkdir(parents=True)
    names: dict = {}

    for path in sorted((SRC / "assets").rglob("*")):
        if not path.is_file():
            continue
        if path.name in names:
            raise BuildError(f"Two assets share the file name {path.name}")
        data = path.read_bytes()
        names[path.name] = hashed_name(path.name, data)
        (assets_dir / names[path.name]).write_bytes(data)

    css = minify_css((SRC / "css" / "site.css").read_text(encoding="utf-8"))
    css_bytes = rewrite_asset_urls(css, names).encode("utf-8")
    names["site.css"] = hashed_name("site.css", css_bytes, minified=True)
    (assets_dir / names["site.css"]).write_bytes(css_bytes)

    js_bytes = minify_js((SRC / "js" / "site.js").read_text(encoding="utf-8")).encode("utf-8")
    names["site.js"] = hashed_name("site.js", js_bytes, minified=True)
    (assets_dir / names["site.js"]).write_bytes(js_bytes)

    return names


# --- pages -------------------------------------------------------------------

def page_url(site_url: str, lang: str) -> str:
    return f"{site_url}{LANG_PATHS[lang]}"


def json_ld(profile: dict, ui: dict, other_name: str, site_url: str, lang: str) -> str:
    home = page_url(site_url, DEFAULT_LANG)
    url = page_url(site_url, lang)
    contacts = profile["contacts"]
    same_as = [contacts["linkedin"], contacts["github"]]
    if contacts.get("telegram"):
        same_as.append(contacts["telegram"])

    crumbs = [{"@type": "ListItem", "position": 1, "name": profile["name"], "item": home}]
    if lang != DEFAULT_LANG:
        crumbs.append({
            "@type": "ListItem",
            "position": 2,
            "name": ui["lang_switch"][f"to_{lang}"],
            "item": url,
        })

    graph = [
        {
            "@type": "WebSite",
            "@id": f"{home}#website",
            "url": home,
            "name": profile["name"],
            "inLanguage": list(LANGS),
        },
        {
            "@type": "ProfilePage",
            "@id": f"{url}#webpage",
            "url": url,
            "name": ui["meta"]["title"],
            "description": ui["meta"]["description"],
            "inLanguage": lang,
            "isPartOf": {"@id": f"{home}#website"},
            "mainEntity": {"@id": f"{home}#person"},
            "breadcrumb": {"@id": f"{url}#breadcrumb"},
            "primaryImageOfPage": f"{site_url}/assets/og.webp",
        },
        {
            "@type": "Person",
            "@id": f"{home}#person",
            "name": profile["name"],
            "alternateName": other_name,
            "givenName": profile["given_name"],
            "familyName": profile["family_name"],
            "jobTitle": ui["meta"]["job_title"],
            "worksFor": {"@type": "Organization", "name": profile["company"]},
            "url": home,
            "image": f"{site_url}/assets/photo-512.webp",
            "email": f"mailto:{contacts['email']}",
            "sameAs": same_as,
            "address": {"@type": "PostalAddress", "addressCountry": profile["country_code"]},
            "alumniOf": {"@type": "CollegeOrUniversity", "name": profile["education"][0]["school"]},
            "knowsLanguage": ["ru", "en"],
        },
        {
            "@type": "BreadcrumbList",
            "@id": f"{url}#breadcrumb",
            "itemListElement": crumbs,
        },
    ]
    text = json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, separators=(",", ":"))
    return text.replace("</", "<\\/")


def page_context(profile_all: dict, ui_all: dict, site_url: str, lang: str) -> dict:
    profile = localize(copy.deepcopy(profile_all), lang)
    ui = localize(copy.deepcopy(ui_all), lang)
    other = next(code for code in LANGS if code != lang)
    other_name = localize(copy.deepcopy(profile_all["name"]), other)

    for job in profile["experience"]:
        job["start_label"] = format_date(job["start"], lang)
        job["end_label"] = format_date(job["end"], lang)
        job["has_points"] = bool(job["points"])
    for item in profile["certificates"] + profile["publications"] + profile["recommendations"]:
        item["date_label"] = format_date(item["date"], lang)

    return {
        "lang": lang,
        "is_en": lang == "en",
        "is_ru": lang == "ru",
        "site_url": site_url,
        "page_url": page_url(site_url, lang),
        "page_path": LANG_PATHS[lang],
        "url_en": page_url(site_url, "en"),
        "url_ru": page_url(site_url, "ru"),
        "og_locale": OG_LOCALES[lang],
        "og_locale_alt": OG_LOCALES[other],
        "year": dt.date.today().year,
        "p": profile,
        "ui": ui,
        "json_ld": json_ld(profile, ui, other_name, site_url, lang),
    }


def compact_html(text: str) -> str:
    lines = (line.strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line) + "\n"


def check_page(name: str, text: str) -> None:
    problems = []
    title = re.search(r"<title>(.*?)</title>", text, flags=re.S)
    title_text = html.unescape(title.group(1).strip()) if title else ""
    if not TITLE_RANGE[0] <= len(title_text) <= TITLE_RANGE[1]:
        problems.append(f"title is {len(title_text)} characters, expected {TITLE_RANGE[0]}-{TITLE_RANGE[1]}")

    description = re.search(r'<meta name="description" content="([^"]*)"', text)
    description_text = html.unescape(description.group(1)) if description else ""
    if not DESCRIPTION_RANGE[0] <= len(description_text) <= DESCRIPTION_RANGE[1]:
        problems.append(
            f"description is {len(description_text)} characters, "
            f"expected {DESCRIPTION_RANGE[0]}-{DESCRIPTION_RANGE[1]}"
        )

    h1_count = len(re.findall(r"<h1[\s>]", text))
    if h1_count != 1:
        problems.append(f"page has {h1_count} h1 headings, expected 1")

    levels = [int(level) for level in re.findall(r"<h([1-6])[\s>]", text)]
    if any(later > earlier + 1 for earlier, later in zip(levels, levels[1:])):
        problems.append("heading levels skip a level")

    for tag in re.findall(r"<img\b[^>]*>", text):
        for attribute in ("alt", "width", "height"):
            if not re.search(rf"\s{attribute}=", tag):
                problems.append(f"img without {attribute}: {tag[:80]}")

    if problems:
        raise BuildError(f"{name}: " + "; ".join(problems))


def sitemap(site_url: str) -> str:
    today = dt.date.today().isoformat()
    alternates = "".join(
        f'\n    <xhtml:link rel="alternate" hreflang="{lang}" href="{page_url(site_url, lang)}"/>'
        for lang in LANGS
    )
    alternates += f'\n    <xhtml:link rel="alternate" hreflang="x-default" href="{page_url(site_url, DEFAULT_LANG)}"/>'
    entries = "".join(
        f"\n  <url>\n    <loc>{page_url(site_url, lang)}</loc>\n    <lastmod>{today}</lastmod>{alternates}\n  </url>"
        for lang in LANGS
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/1999/xhtml">'
        f"{entries}\n</urlset>\n"
    )


def build(site_url: str, out_dir: Path) -> None:
    profile_all = load_json(CONTENT / "profile.json")
    ui_all = load_json(CONTENT / "ui.json")
    site_url = (site_url or profile_all["site_url"]).rstrip("/")
    if not re.match(r"https?://", site_url):
        raise BuildError(f"Site URL must start with http:// or https://, got {site_url!r}")

    if out_dir == ROOT or out_dir in ROOT.parents or (out_dir / ".git").exists():
        raise BuildError(f"Refusing to replace {out_dir}: the output directory is wiped on every build")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    names = build_assets(out_dir)

    for lang in LANGS:
        context = page_context(profile_all, ui_all, site_url, lang)
        text = compact_html(rewrite_asset_urls(render_template("page.html", context), names))
        check_page(f"{lang} page", text)
        target = out_dir / LANG_PATHS[lang].strip("/") / "index.html"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    not_found = page_context(profile_all, ui_all, site_url, DEFAULT_LANG)
    text = compact_html(rewrite_asset_urls(render_template("404.html", not_found), names))
    (out_dir / "404.html").write_text(text, encoding="utf-8", newline="\n")

    for path in sorted((SRC / "static").iterdir()):
        text = path.read_text(encoding="utf-8").replace("{{site_url}}", site_url)
        (out_dir / path.name).write_text(text, encoding="utf-8", newline="\n")
    (out_dir / "sitemap.xml").write_text(sitemap(site_url), encoding="utf-8", newline="\n")

    files = [path for path in out_dir.rglob("*") if path.is_file()]
    size = sum(path.stat().st_size for path in files)
    print(f"Built {len(files)} files ({size / 1024:.0f} KB) for {site_url} into {out_dir}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the site into dist/")
    parser.add_argument("--site-url", default=os.environ.get("SITE_URL", ""),
                        help="Public address of the site, no trailing slash")
    parser.add_argument("--out", default=str(ROOT / "dist"), help="Output directory")
    args = parser.parse_args()
    try:
        build(args.site_url, Path(args.out).resolve())
    except BuildError as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
