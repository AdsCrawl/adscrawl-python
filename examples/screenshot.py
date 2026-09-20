import sys
from pathlib import Path

from adscrawl import AdsCrawl

client = AdsCrawl()
png = client.screenshot({
    "url": sys.argv[1] if len(sys.argv) > 1 else "https://www.adscrawl.net",
    "fullPage": True,
})
Path(sys.argv[2] if len(sys.argv) > 2 else "page.png").write_bytes(png)
