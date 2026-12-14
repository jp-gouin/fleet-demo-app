# Scenario 2 — "The page is blank" (misconfigured Ingress)

**Chameleon Coffee** is a small storefront: a single-page frontend (`storefront`,
nginx serving `index.html` plus `/assets/app.js` and `/assets/style.css`) and a JSON
backend (`catalog-api`, `/api/products`). Both sit behind one Traefik Ingress.

From Kubernetes' point of view **everything is green**:

- all pods are `Running` and `Ready`, with no restarts
- readiness and liveness probes pass
- no Warning events
- the Fleet bundle is `Ready`

Yet the site at http://storefront.10.144.103.243.sslip.io shows an **empty white
page**.

## Root cause (spoiler)

`k8s/ingress.yaml` routes `/` with `pathType: Exact`. Only the literal `/` request
reaches the `storefront` Service. The browser gets the HTML shell, which is just an
empty `<div id="app">`, but the requests for `/assets/app.js` and
`/assets/style.css` match no Ingress rule. Traefik answers them with
`404 page not found`, so the JavaScript that renders the page never loads.

The evidence is spread across several resources:

| Where | What you see |
|---|---|
| `Ingress storefront` | `/` → `storefront`, `pathType: Exact`; `/api` → `catalog-api`, `Prefix` |
| `ConfigMap storefront-web` | `index.html` loads `/assets/app.js` and `/assets/style.css` |
| `storefront` pod logs | only `GET /` requests, never `GET /assets/...` |
| `catalog-api` | healthy; `/api/products` returns 200 (a red herring) |

**Fix:** change `pathType: Exact` to `pathType: Prefix` on the `/` path, then commit
it (Fleet redeploys) or let Liz open a PR. The store renders right away.

## Demo flow

1. Open http://storefront.10.144.103.243.sslip.io. The page is blank.
2. In Rancher, go to **downstream → Workloads**, namespace `storefront`. Show that
   every pod is green.
3. Open Liz and ask, for example:
   > The Chameleon Coffee storefront in namespace `storefront` on the downstream
   > cluster shows a blank page in the browser, but all the pods look healthy.
   > Can you troubleshoot it?
4. Liz should walk the chain: pods healthy → Services and endpoints fine → Ingress
   rules → `index.html` asset paths. It should conclude that `/assets/*` is not
   routed because of `pathType: Exact`.
5. Apply the fix, either by having Liz raise a PR against this repo or by hand, then
   refresh the browser.

## Deploy / reset

Register with Fleet (Rancher management cluster):

```sh
kubectl apply -f failed-app-dataset/blank-page/gitrepo.yaml
```

The bundle targets the `downstream` cluster, which runs Traefik on 10.144.103.243.
To use another cluster, change `ingressClassName` and `host` in `k8s/ingress.yaml`.
Any `<name>.<node-ip>.sslip.io` hostname works.

**Reset after a demo:** if the fix was merged to `main`, revert that commit.
If someone patched the Ingress in the cluster directly, Fleet marks the bundle
`Modified`. Run **Force Update** on the GitRepo, or delete the Ingress, and Fleet
restores the broken version from Git.
