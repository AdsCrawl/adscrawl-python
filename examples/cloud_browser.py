import time
from adscrawl import AdsCrawl

client = AdsCrawl()
browser_id = client.cloud_browsers.create({
    "remark": "Agent workflow", "browserSettings": {"countryCode": "GLOBAL"},
})["id"]
try:
    result = client.cloud_browsers.start(browser_id)
    runtime = result["runtime"]
    print(browser_id, runtime["status"], bool(runtime.get("cdpBaseUrl")))
    # Connect your CDP client using runtime["cdpBaseUrl"] when available.
    # Open runtime["connectUrl"] privately as the profile owner to intervene.
    # Retry cdp_endpoint(browser_id, runtime["sessionId"]) if CDP issuance failed.
finally:
    end = time.monotonic() + 120
    stopped = client.cloud_browsers.stop(browser_id, timeout_ms=10_000)
    while stopped["runtime"]["status"] != "stopped" and time.monotonic() < end:
        time.sleep(1)
        stopped = client.cloud_browsers.get(browser_id, timeout_ms=10_000)
    if stopped["runtime"]["status"] != "stopped":
        raise RuntimeError(f"Stop unconfirmed for {browser_id}; inspect the profile and retry stop.")
