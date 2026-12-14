"""Chameleon Coffee backend services (stdlib only).

One file, three roles selected by the ROLE environment variable:

  catalog   GET  /api/products            product list
  checkout  POST /api/cart                add an item to a cart
            POST /api/checkout            price the cart (calls catalog),
                                          charge it (calls payment), place order
  payment   POST /pay                     simulated payment gateway

Every role serves /healthz and Prometheus metrics on /metrics.
"""

import json
import math
import os
import random
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROLE = os.environ.get("ROLE", "catalog")
PORT = int(os.environ.get("PORT", "8080"))
CATALOG_URL = os.environ.get("CATALOG_URL", "http://catalog-api")
PAYMENT_URL = os.environ.get("PAYMENT_URL", "http://payment-service")
PAYMENT_FAILURE_RATE = float(os.environ.get("PAYMENT_FAILURE_RATE", "0.03"))
PAYMENT_LATENCY_MS = float(os.environ.get("PAYMENT_LATENCY_MS", "180"))

PRODUCTS = [
    {"id": "geeko-espresso", "name": "Geeko Espresso", "notes": "Dark roast, cocoa and toasted hazelnut.", "price": 14.50, "color": "#30ba78"},
    {"id": "pine-forest", "name": "Pine Forest", "notes": "Medium roast, brown sugar and cedar.", "price": 13.00, "color": "#0c322c"},
    {"id": "mint-morning", "name": "Mint Morning", "notes": "Light roast, citrus and jasmine.", "price": 15.25, "color": "#90ebcd"},
    {"id": "lab-decaf", "name": "Lab Decaf", "notes": "Swiss-water decaf, caramel finish.", "price": 12.75, "color": "#fe7c3f"},
]
PRICES = {p["id"]: p["price"] for p in PRODUCTS}


# --------------------------------------------------------------------------
# Minimal Prometheus client
# --------------------------------------------------------------------------
class Metric:
    def __init__(self, name, help_text, kind, labels=(), buckets=None):
        self.name, self.help, self.kind, self.labels = name, help_text, kind, labels
        self.buckets = buckets
        self.values = {}
        self.lock = threading.Lock()
        REGISTRY.append(self)

    def _key(self, labels):
        return tuple(str(labels.get(l, "")) for l in self.labels)

    def inc(self, amount=1.0, **labels):
        with self.lock:
            k = self._key(labels)
            self.values[k] = self.values.get(k, 0.0) + amount

    def set(self, value, **labels):
        with self.lock:
            self.values[self._key(labels)] = value

    def observe(self, value, **labels):
        with self.lock:
            k = self._key(labels)
            h = self.values.setdefault(k, {"buckets": [0] * len(self.buckets), "sum": 0.0, "count": 0})
            for i, b in enumerate(self.buckets):
                if value <= b:
                    h["buckets"][i] += 1
            h["sum"] += value
            h["count"] += 1

    @staticmethod
    def _fmt(names, values, extra=None):
        pairs = list(zip(names, values)) + (extra or [])
        if not pairs:
            return ""
        return "{" + ",".join('%s="%s"' % (n, v) for n, v in pairs) + "}"

    def render(self):
        out = ["# HELP %s %s" % (self.name, self.help), "# TYPE %s %s" % (self.name, self.kind)]
        with self.lock:
            for k, v in sorted(self.values.items()):
                if self.kind == "histogram":
                    for b, c in zip(self.buckets, v["buckets"]):
                        out.append("%s_bucket%s %d" % (self.name, self._fmt(self.labels, k, [("le", b)]), c))
                    out.append("%s_bucket%s %d" % (self.name, self._fmt(self.labels, k, [("le", "+Inf")]), v["count"]))
                    out.append("%s_sum%s %f" % (self.name, self._fmt(self.labels, k), v["sum"]))
                    out.append("%s_count%s %d" % (self.name, self._fmt(self.labels, k), v["count"]))
                else:
                    out.append("%s%s %f" % (self.name, self._fmt(self.labels, k), v))
        return "\n".join(out)


REGISTRY = []
LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)

HTTP_REQUESTS = Metric("shop_http_requests_total", "HTTP requests handled.", "counter", ("service", "route", "method", "code"))
HTTP_DURATION = Metric("shop_http_request_duration_seconds", "HTTP request latency.", "histogram", ("service", "route"), LATENCY_BUCKETS)

PRODUCT_VIEWS = Metric("shop_catalog_views_total", "Catalog page loads.", "counter")
CART_ADDS = Metric("shop_cart_additions_total", "Items added to a cart.", "counter", ("product",))
ORDERS = Metric("shop_orders_total", "Checkout attempts by outcome.", "counter", ("status",))
REVENUE = Metric("shop_revenue_usd_total", "Revenue from completed orders, in USD.", "counter")
ORDER_VALUE = Metric("shop_order_value_usd", "Value of completed orders, in USD.", "histogram", (), (10, 20, 30, 50, 75, 100, 150))
ITEMS_SOLD = Metric("shop_items_sold_total", "Units sold per product.", "counter", ("product",))
PAYMENTS = Metric("shop_payments_total", "Payment gateway results.", "counter", ("result",))
PAYMENT_DURATION = Metric("shop_payment_duration_seconds", "Payment gateway processing time.", "histogram", (), LATENCY_BUCKETS)
INFLIGHT = Metric("shop_requests_in_flight", "Requests currently being processed.", "gauge", ("service",))


# --------------------------------------------------------------------------
# HTTP plumbing
# --------------------------------------------------------------------------
def call(url, payload, timeout=5):
    req = urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None,
                                 headers={"Content-Type": "application/json"},
                                 method="POST" if payload is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
    except Exception as e:  # connection refused, timeout, DNS...
        return 503, {"error": str(e)}


class Handler(BaseHTTPRequestHandler):
    server_version = "chameleon/" + ROLE
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if self.path not in ("/healthz", "/metrics"):
            print("%s %s" % (ROLE, fmt % args), flush=True)

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        return code

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return {}

    def dispatch(self, method):
        path = self.path.split("?")[0]
        if path == "/healthz":
            return self.send(200, {"status": "ok", "role": ROLE})
        if path == "/metrics":
            text = "\n".join(m.render() for m in REGISTRY if m.values) + "\n"
            return self.send(200, text.encode(), "text/plain; version=0.0.4")

        route = ROUTES.get((method, path))
        if route is None:
            return self.send(404, {"error": "not found"})
        start = time.time()
        INFLIGHT.inc(1, service=ROLE)
        code = 500
        try:
            code = route(self)
        finally:
            INFLIGHT.inc(-1, service=ROLE)
            HTTP_REQUESTS.inc(service=ROLE, route=path, method=method, code=code)
            HTTP_DURATION.observe(time.time() - start, service=ROLE, route=path)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")


# --------------------------------------------------------------------------
# Business logic
# --------------------------------------------------------------------------
def list_products(h):
    time.sleep(random.uniform(0.005, 0.04))
    PRODUCT_VIEWS.inc()
    return h.send(200, {"products": PRODUCTS})


def add_to_cart(h):
    item = h.body()
    if item.get("id") not in PRICES:
        return h.send(400, {"error": "unknown product"})
    time.sleep(random.uniform(0.003, 0.02))
    CART_ADDS.inc(product=item["id"])
    return h.send(200, {"ok": True})


def checkout(h):
    cart = h.body().get("items", [])
    if not cart:
        return h.send(400, {"error": "empty cart"})

    # Price the cart against the live catalog.
    code, catalog = call(CATALOG_URL + "/api/products", None)
    if code != 200:
        ORDERS.inc(status="catalog_error")
        return h.send(502, {"error": "catalog unavailable"})
    prices = {p["id"]: p["price"] for p in catalog["products"]}
    total = round(sum(prices.get(i["id"], 0) * int(i.get("qty", 1)) for i in cart), 2)

    code, payment = call(PAYMENT_URL + "/pay", {"amount": total})
    if code != 200:
        ORDERS.inc(status="payment_failed")
        return h.send(402 if code == 402 else 502, {"error": payment.get("error", "payment failed")})

    ORDERS.inc(status="completed")
    REVENUE.inc(total)
    ORDER_VALUE.observe(total)
    for i in cart:
        ITEMS_SOLD.inc(int(i.get("qty", 1)), product=i["id"])
    return h.send(200, {"order": str(uuid.uuid4())[:8], "total": total, "payment": payment["transaction"]})


def pay(h):
    req = h.body()
    # Log-normal latency around PAYMENT_LATENCY_MS, like a real gateway.
    latency = random.lognormvariate(math.log(PAYMENT_LATENCY_MS / 1000.0), 0.5)
    time.sleep(min(latency, 4.0))
    PAYMENT_DURATION.observe(latency)
    roll = random.random()
    if roll < PAYMENT_FAILURE_RATE * 0.7:
        PAYMENTS.inc(result="declined")
        return h.send(402, {"error": "card declined"})
    if roll < PAYMENT_FAILURE_RATE:
        PAYMENTS.inc(result="error")
        return h.send(503, {"error": "gateway timeout"})
    PAYMENTS.inc(result="approved")
    return h.send(200, {"transaction": "tx-" + str(uuid.uuid4())[:12], "amount": req.get("amount")})


ROUTES = {
    "catalog": {("GET", "/api/products"): list_products},
    "checkout": {("POST", "/api/cart"): add_to_cart, ("POST", "/api/checkout"): checkout},
    "payment": {("POST", "/pay"): pay},
}[ROLE]


if __name__ == "__main__":
    print("chameleon %s listening on :%d" % (ROLE, PORT), flush=True)
    ThreadingHTTPServer(("", PORT), Handler).serve_forever()
