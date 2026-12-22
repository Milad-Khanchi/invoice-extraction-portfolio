# Invoice desk

React, TypeScript and Vite power a single-document review screen. Select or drop a PDF, PNG or JPEG, run extraction, inspect the score and source excerpts, then download the JSON. Selecting a different file clears the previous result. In saved mode, refreshing restores a valid session and History reopens previous results.

## Container image

Use `make build-frontend-image IMAGE_TAG=demo` to build `invoice-frontend:demo`. Nginx serves the static bundle on port 8080 and routes `/v1/` and `/health/` to the API. The build needs no provider credentials. See [container operations](../README.md#run-with-docker-compose).

## Private Cloud Run preview

Once both Iowa services are deployed, run `make forward-cloud` from the repository root with GOOGLE_CLOUD_PROJECT set and your gcloud login and backend development dependencies installed. Open [http://127.0.0.1:8181](http://127.0.0.1:8181) after the access checks pass. Stop with Ctrl+C. Restart to renew an expired identity token.

The loopback proxy serves the deployed static bundle and routes session, health and extraction requests directly to the deployed API. Both services require your Google identity. The browser receives no Google credentials. Other processes on your machine can reach the local port while it runs. Use a trusted workstation. Each extraction can incur model fees. The deployed API uses saved mode with `APP_ORIGIN=http://127.0.0.1:8181`. Sign in with your cloud account. The forwarder routes login, logout, history and originals using a separate HttpOnly invoice_cloud_session cookie. Local Vite and Compose are unchanged.

## Run locally

Use Node 22.12+ and npm. From the repository root, run `make setup-app` and `make start`. Open [Invoice desk](http://127.0.0.1:5173). See the [backend setup](../backend/README.md) for document tools and provider configuration.

To work on the UI independently, run these commands inside `frontend/`.

```sh
npm ci
npm run dev
```

The app asks the backend on port 8000 which mode is active. For [saved mode](../README.md#run-with-docker-compose), sign in and use History to search by vendor or number, filter by UTC upload dates and status, view evidence and inspect model attempts. The browser uses a session cookie. The provider key stays in the backend. Each submission can incur provider fees.

## Find the code

| Path | Responsibility |
| --- | --- |
| `src/App.tsx` | Workspace switching, session restore and logout |
| `src/api/client.ts`, `src/api/session.ts` | Same-origin requests and session expiry |
| `src/components/SignIn.tsx` | Sign-in form |
| `src/components/Upload.tsx` | File selection, idempotency keys, size checks and loading |
| `src/components/History.tsx` | Search, filtering and cursor pagination |
| `src/components/DocumentView.tsx` | Original preview, download, fields, raw JSON and model costs |
| `src/api/extractions.ts` | Multipart request and TypeScript view of the v1 response |
| `src/components/Results.tsx` | Review reasons, invoice data, evidence and JSON download |
| `src/styles.css` | Shared styles, responsive layout and keyboard focus |
| `vite.config.ts` | Local port and API proxy |

## Build and verify

Run `npm run check` for types or `npm run build` for a type check and a static build in `dist/`. Serve the build separately, forwarding same-origin `/v1/` and `/health/` requests to the API. Vite supplies this proxy only during development.

With both local services running, use `make smoke` from the repository root. It checks connectivity and error handling without sending an invoice. Keep the demo private. It uses local accounts and per-worker throttling.
