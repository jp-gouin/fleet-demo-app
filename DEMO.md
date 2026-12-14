# Liz (Rancher AI) demo scenarios

Three scenarios, ordered from simple to advanced. All of them are deployed by Fleet
from this repo, on the lab Rancher (`rancher.lab.jpgouin.com`).

| # | Scenario | Cluster / namespace | Fleet GitRepo | Path |
|---|---|---|---|---|
| 1 | Crashing app | `local` / `failapp` | `fleet-local/fail-app` | `failed-app-dataset/redis-java` |
| 2 | Blank page (misconfigured Ingress), then a SUSE Observability dashboard | `local` / `blank-demo` | `fleet-local/blank-page-demo` | `failed-app-dataset/blank-page/k8s` |
| 3 | php2shell CVE remediation | `local` / `php2shell-demo` | `fleet-local/php2shell-demo` | `cve/php2shell/k8s` |

## 1. Crashing app: "Ask Liz" one-click troubleshooting

**Setup:** `redis-pinger-deployment` is in `CrashLoopBackOff`. A healthy
`redis-deployment` runs next to it.

**Flow:**

1. Rancher → `local` → Workloads → `failapp/redis-pinger-deployment`, then open
   the crashing pod.
2. Click **Ask Liz** and run the troubleshoot.
3. Liz reads the logs (`exec /usr/local/openjdk-11/bin/java: exec format error`)
   and concludes that the image `jpgouin/redis-pinger:arm64` was built for the
   wrong CPU architecture. The nodes are amd64.
4. Fix: use `jpgouin/redis-pinger:amd64` (or `:latest`), either as a PR to
   `failed-app-dataset/redis-java/deployment.yaml` or as a direct edit.

**Message:** red workload → one click → root cause and fix in plain English.

## 2. Blank page, then a SUSE Observability dashboard

**Setup:** see [failed-app-dataset/blank-page/README.md](failed-app-dataset/blank-page/README.md).
The Chameleon Coffee shop (storefront, catalog, checkout and payment services) runs on
`local`, which SUSE Observability observes. A `shopper` deployment simulates
customers. http://storefront.10.144.103.244.sslip.io loads an empty white page,
while all pods, probes, events and the Fleet bundle are healthy.

**Flow, part A (Liz troubleshooting):**

1. Open the URL. The page is blank. Show the green workloads in Rancher.
2. Ask Liz:
   > The Chameleon Coffee storefront in namespace `blank-demo` on the local
   > cluster shows a blank page in the browser, but all the pods look healthy.
   > Can you troubleshoot it?
3. Liz has to correlate several resources: Ingress rules, Services and endpoints,
   and the `index.html` in the `storefront-web` ConfigMap. It should find that the
   `/` path uses `pathType: Exact`, so `/assets/app.js` and `/assets/style.css` are
   never routed and return 404 from the ingress.
4. Fix: change `pathType: Exact` to `Prefix` in `k8s/ingress.yaml`, then refresh.
   The store renders, and the simulated shoppers start buying again.

**Flow, part B (SUSE Observability agent):**

5. Ask Liz:
   > Create a dashboard for the most important metrics of my Chameleon Coffee
   > storefront app in the `blank-demo` namespace.
6. The dashboard is built from business metrics (orders, revenue, conversion,
   payment failures and latency), per-service RED metrics and eBPF HTTP telemetry.
   The revenue panel shows the outage from part A: zero while the page was blank,
   then the recovery after the fix.

**Message:** Liz reasons across resources, then turns raw telemetry into a business
view in one sentence.

**Requires:** deploy at least 30–60 min before the demo so the charts have history.

## 3. php2shell: CVE detection to GitOps remediation

**Setup:** see [cve/php2shell/README.md](cve/php2shell/README.md). The app runs
`harbor.10.144.103.243.sslip.io/demo/php2shell-demo:8.3.6`, and its banner shows
**VULNERABLE** (CVE-2026-109618 / CVE-2026-109619).

**Flow:**

1. Show the app's red VULNERABLE banner. The Service is ClusterIP only, so use
   port-forward or the Rancher service proxy.
2. Ask Liz which workloads are affected by CVE-2026-109618 / 109619, and to fix
   them. It can use the Harbor scan data through the Harbor MCP.
3. Liz opens a PR that bumps the image to the patched `:8.3.6.13`.
4. Merge. Fleet rolls out the new image and the banner turns **SECURE**.

**Requires:** Harbor must be up, because the Deployment uses `imagePullPolicy: Always`.

## Reset checklist (before each demo)

- **Scenario 1:** `deployment.yaml` on `main` references `:arm64`. If someone fixed
  it in the cluster directly, the GitRepo shows `Modified`: run **Force Update**.
- **Scenario 2:** `k8s/ingress.yaml` on `main` has `pathType: Exact`. Same Force
  Update rule applies. Delete the dashboard Liz created in SUSE Observability.
- **Scenario 3:** `cve/php2shell/k8s/deployment.yaml` on `main` references `:8.3.6`.
  Revert the fix PR after each run.
- Check that `harbor.10.144.103.243.sslip.io` answers before scenario 3.
