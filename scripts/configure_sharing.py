"""Set static preview URLs in a deployed copy of the Ravin library."""

import argparse
import html
import re
from pathlib import Path
from urllib.parse import urlsplit


def configure(public: Path, base_url: str) -> None:
    url = urlsplit(base_url)
    if (url.scheme != "https" or not url.hostname or url.username is not None
            or url.query or url.fragment or re.search(r'[\s\\?#]', base_url)):
        raise ValueError("Provide an absolute HTTPS directory URL without credentials, query or fragment")
    base = base_url.rstrip("/") + "/"
    pages = {}
    for name in ("index.html", "course.html"):
        path = public / name
        page = path.read_text(encoding="utf-8")
        for field in ("og:url", "og:image", "twitter:image"):
            value = base if field == "og:url" else base + "assets/share.png"
            page, count = re.subn(
                rf'((?:property|name)="{field}" content=")[^"]*"',
                lambda match: match[1] + html.escape(value) + '"', page,
            )
            if count != 1:
                raise ValueError(f"{path} needs exactly one {field} tag")
        pages[path] = page
    for path, page in pages.items():
        path.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public", type=Path, default=Path("public"))
    parser.add_argument("--base-url", required=True)
    args = parser.parse_args()
    try:
        configure(args.public, args.base_url)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
