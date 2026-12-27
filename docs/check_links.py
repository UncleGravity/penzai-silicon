"""Check local documentation paths without a network, Git checkout or build."""

from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

root = Path(__file__).resolve().parents[1]
pages = list(root.glob("*.md"))
for name in ("docs", "hardware", "nix", "releases", "verification", "runtime", "examples", "cli"):
    pages.extend((root / name).rglob("*.md"))
pages.append(root / "docs/viz/index.html")
ElementTree.parse(root / "docs/diagrams/architecture.svg")


def headings(page):
    titles = re.findall(r"^#+ (.*)$", page.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in titles}


missing = []
for page in pages:
    pattern = r'(?:href|src)="([^"]+)"' if page.suffix == ".html" else r'\]\(([^)]+)\)'
    for line_number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        for link in re.findall(pattern, line):
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            target = page.parent / unquote(url.path) if url.path else page
            if not target.exists():
                missing.append(f"{page.relative_to(root)}:{line_number} missing {link}")
            elif url.fragment and target.suffix == ".md" and unquote(url.fragment) not in headings(target):
                missing.append(f"{page.relative_to(root)}:{line_number} missing heading in {link}")
if missing:
    raise SystemExit("\n".join(missing))
print(f"Checked local links in {len(pages)} documents")
