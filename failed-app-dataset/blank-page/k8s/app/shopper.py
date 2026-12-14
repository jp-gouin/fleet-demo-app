"""Simulated Chameleon Coffee customers (stdlib only).

Each session behaves like a browser going through the public Ingress:
load the page and its assets, browse the catalog, add items to the cart,
and sometimes check out. A visitor whose page fails to load (missing
JS/CSS, i.e. a blank page) leaves straight away, so a front-end outage
shows up in the shop's business metrics as lost orders and revenue.

Traffic follows a slow wave (quiet hours / rush hours) so that dashboards
have some shape to them.
"""

import json
import math
import os
import random
import threading
import time
import urllib.error
import urllib.request

TARGET = os.environ.get("TARGET_URL", "http://127.0.0.1")   # ingress controller address
HOST = os.environ.get("HOST_HEADER", "")                     # virtual host of the Ingress
SHOPPERS = int(os.environ.get("SHOPPERS", "4"))              # concurrent visitors
BASE_RATE = float(os.environ.get("SESSIONS_PER_MIN", "40"))  # average sessions per minute
WAVE_MIN = float(os.environ.get("WAVE_PERIOD_MIN", "30"))    # traffic wave period
CHECKOUT_RATE = float(os.environ.get("CHECKOUT_RATE", "0.4"))

AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148",
    "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
]

stats = {"purchased": 0, "abandoned": 0, "browsed": 0, "bounced": 0}
lock = threading.Lock()


def request(path, agent, payload=None):
    headers = {"User-Agent": agent, "Content-Type": "application/json"}
    if HOST:
        headers["Host"] = HOST
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(TARGET + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = r.read()
            return r.status, body
    except urllib.error.HTTPError as e:
        return e.code, b""
    except Exception:
        return 0, b""


def session():
    agent = random.choice(AGENTS)

    # 1. Page load, like a browser: HTML, then its stylesheet and script.
    page = [request(p, agent)[0] for p in ("/", "/assets/style.css", "/assets/app.js")]
    if any(code != 200 for code in page):
        return "bounced"            # blank page: the visitor gives up

    # 2. The SPA loads the catalog.
    code, body = request("/api/products", agent)
    if code != 200:
        return "bounced"
    products = json.loads(body)["products"]
    time.sleep(random.uniform(1, 4))  # reading product cards

    # 3. Add 0-3 products to the cart.
    cart = []
    for p in random.sample(products, random.randint(0, 3)):
        qty = random.choice((1, 1, 1, 2, 3))
        if request("/api/cart", agent, {"id": p["id"], "qty": qty})[0] == 200:
            cart.append({"id": p["id"], "qty": qty})
        time.sleep(random.uniform(0.5, 2))
    if not cart:
        return "browsed"

    # 4. Some of them check out.
    if random.random() > CHECKOUT_RATE:
        return "abandoned"
    code, _ = request("/api/checkout", agent, {"items": cart})
    return "purchased" if code == 200 else "abandoned"


def current_rate():
    """Sessions per minute, oscillating between 30% and 170% of the base rate."""
    phase = 2 * math.pi * (time.time() / 60.0) / WAVE_MIN
    return max(1.0, BASE_RATE * (1 + 0.7 * math.sin(phase)))


def shopper():
    while True:
        outcome = session()
        with lock:
            stats[outcome] += 1
        # Each shopper contributes rate/SHOPPERS sessions per minute.
        time.sleep(random.expovariate(current_rate() / SHOPPERS / 60.0))


def reporter():
    while True:
        time.sleep(60)
        with lock:
            snapshot = dict(stats)
            for k in stats:
                stats[k] = 0
        print("last minute: rate=%.0f/min %s" % (current_rate(), json.dumps(snapshot)), flush=True)


if __name__ == "__main__":
    print("shoppers=%d target=%s host=%s base=%s/min" % (SHOPPERS, TARGET, HOST, BASE_RATE), flush=True)
    for _ in range(SHOPPERS):
        threading.Thread(target=shopper, daemon=True).start()
    reporter()
