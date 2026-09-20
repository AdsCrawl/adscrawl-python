import sys

from adscrawl import AdsCrawl

client = AdsCrawl()
print(client.markdown({
    "url": sys.argv[1] if len(sys.argv) > 1 else "https://www.adscrawl.net",
    "waitUntil": "domcontentloaded",
}))
