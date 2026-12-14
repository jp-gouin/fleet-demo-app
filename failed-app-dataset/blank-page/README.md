# Scenario 2: "The page is blank", then observe it with SUSE Observability

**Chameleon Coffee** is a small online coffee shop on the `local` cluster
(namespace `blank-demo`), which is observed by SUSE Observability:

```
                      ingress-nginx  (storefront.10.144.103.244.sslip.io)
                     /      |       \
     /  (Exact!)    /  /api/products \  /api/cart, /api/checkout
          storefront     catalog-api  <---  checkout-api ---> payment-service
          (nginx SPA)    (python)           (python)          (python)

     shopper: simulated customers browsing and buying through the Ingress
```

- `storefront`: nginx serving a single-page app (`index.html` plus `/assets/app.js`
  and `/assets/style.css`).
- `catalog-api`, `checkout-api`, `payment-service`: one stdlib-only Python script
  (`shop.py` in [k8s/configmap-shop-app.yaml](k8s/configmap-shop-app.yaml)) running in the stock `python:3.13-alpine`
  image, with the `ROLE` env var selecting the service. Checkout prices the cart
  against the catalog and charges it through payment, which has realistic latency
  and a ~3 % failure rate.
- `shopper`: a traffic generator (`shopper.py` in the same ConfigMap). It
  starts ~40 sessions/min on a 30-minute wave. Each session loads the page **like a
  browser** (HTML, CSS, JS), browses, adds to cart and sometimes checks out. **If the
  page doesn't load, the visitor leaves**, so a front-end outage shows up as lost
  orders and revenue.

There is nothing to build: all code ships as plain ConfigMaps
([configmap-shop-app.yaml](k8s/configmap-shop-app.yaml),
[configmap-storefront-web.yaml](k8s/configmap-storefront-web.yaml)). After editing
them, restart the pods (`kubectl rollout restart`), because a ConfigMap change
doesn't roll them by itself.

## Part A: troubleshoot the blank page with Liz

From Kubernetes' point of view **everything is green**: pods Ready, probes passing,
no Warning events, Fleet bundle Ready. The API works (`/api/products` returns 200).
Yet http://storefront.10.144.103.244.sslip.io shows an **empty white page**.

**Root cause (spoiler):** [k8s/ingress.yaml](k8s/ingress.yaml) routes `/` with
`pathType: Exact`. Only the literal `/` reaches `storefront`. The browser gets the
HTML shell, an empty `<div id="app">`, but `/assets/app.js` and `/assets/style.css`
match no rule. ingress-nginx answers them with 404, so the app never renders.

| Where | What you see |
|---|---|
| `Ingress storefront` | `/` → `storefront` with `pathType: Exact`; the `/api/*` paths are `Prefix` |
| `ConfigMap storefront-web` | `index.html` loads `/assets/app.js` and `/assets/style.css` |
| `storefront` pod logs | only `GET /`, never `GET /assets/...` |
| `shopper` logs | every session `bounced`, no purchases |
| SUSE Observability | `chameleon_shop_synthetic_sessions{outcome="bounced"}` climbing, `chameleon_shop_synthetic_page_requests{code="404"}` for `/assets/*`, `chameleon_shop_orders` flat at zero |

**Fix:** change `pathType: Exact` to `Prefix` on the `/` path. Commit it (Fleet
redeploys) or let Liz open a PR.

## Part B: SUSE Observability dashboard

With the shop fixed, orders flow again. Ask the SUSE Observability agent:

> Create a dashboard for the most important metrics of my Chameleon Coffee
> storefront app in the `blank-demo` namespace on the `local` cluster.

What SUSE Observability has for this app. These are the names as stored: the agent
adds the `chameleon_` prefix and drops `_total`. Every series carries `namespace`,
`deployment`, `service`, `pod_name` and `cluster_name` labels.

| Source | Metrics |
|---|---|
| **Business metrics** (`/metrics` on the backend pods, scraped by the agent via the `ad.stackstate.com/app.*` annotations) | `chameleon_shop_orders{status}` (completed / payment_failed / catalog_error), `chameleon_shop_revenue_usd`, `chameleon_shop_order_value_usd_bucket/_sum/_count`, `chameleon_shop_items_sold{product}`, `chameleon_shop_cart_additions{product}`, `chameleon_shop_catalog_views`, `chameleon_shop_payments{result}`, `chameleon_shop_payment_duration_seconds_bucket/_sum/_count` |
| **Per-service RED** (same endpoint) | `chameleon_shop_http_requests{service,route,code}`, `chameleon_shop_http_request_duration_seconds_bucket/_sum/_count`, `chameleon_shop_requests_in_flight` |
| **Synthetic monitoring** (`shopper` pod) | `chameleon_shop_synthetic_sessions{outcome}` (purchased / abandoned / browsed / bounced), `chameleon_shop_synthetic_page_requests{path,code}`: page-load requests for `/`, `/assets/app.js` and `/assets/style.css` |
| **eBPF, no instrumentation** | HTTP request rate, latency and error ratio between ingress → services → payment, plus the service topology |
| **Kubernetes** | CPU, memory, restarts and replicas per workload |

Counters are cumulative, so use `rate()` or `increase()`. Business counters are
exported at 0 from startup, which makes an outage show up as a flat zero rather
than missing data.

A good dashboard shows orders/min, revenue/min, checkout conversion, bounce rate,
payment failure ratio, p95 checkout and payment latency, and request rate and errors
per service. If you run Part B **after** Part A, the dashboard tells the whole story:
while the page was blank, the bounce rate was 100 %, `/assets/*` page requests
returned 404, and orders and revenue were flat at zero. After the fix, all of them
recover.

Optional extras for Q&A:

- *Is anything in a critical state in namespace storefront?*
- *What are the dependencies of checkout-api?* (ingress → checkout → catalog / payment)
- Make payment slow or flaky to show a dashboard reacting: set
  `PAYMENT_LATENCY_MS` (default 180) or `PAYMENT_FAILURE_RATE` (default 0.03) in
  [k8s/backend.yaml](k8s/backend.yaml).

## Deploy / reset

```sh
# On the Rancher management (local) cluster:
kubectl apply -f failed-app-dataset/blank-page/gitrepo.yaml
```

Deploy it **at least 30–60 minutes before the demo** so SUSE Observability has
history to chart.

**Reset after a demo:** if the fix was merged, revert it on `main`. If the Ingress
was patched in the cluster directly, Fleet marks the bundle `Modified`. Run **Force
Update** on the GitRepo, or delete the Ingress, and Fleet restores the broken
version from Git.

Notes:

- The OpenMetrics pod annotations are the Agent V2 mechanism. SUSE documents them
  as deprecated in favour of OTel `PodMonitor` scraping, which needs
  `otel.enabled=true` in the agent chart (currently off on this lab).
- To run on another cluster, change `ingressClassName` and `host` in
  `k8s/ingress.yaml`, plus `HOST_HEADER` in `k8s/shopper.yaml`.
