# Building Location

Enter a metric Cartesian point `(x, y, z)` to find its building and floor. A Python/FastAPI backend validates a JSON dataset of 3D building and floor outlines at startup and queries it in memory; a plain TypeScript frontend provides the form and results.

I built this as a take-home coding challenge (September 2026): a backend endpoint that locates a 3D point in a set of buildings and floors, a small frontend, and a note on what a public production deployment would still need ([PRODUCTION_READINESS.md](PRODUCTION_READINESS.md)).

**Tech:** Python 3.12, FastAPI, Pydantic, Shapely, TypeScript, Vite, Docker Compose, Playwright, GitHub Actions. **Tests:** 71 backend unit and API tests plus Playwright browser tests.

## Key decisions

| Decision             | Justification                                                           |
| -------------------- | ----------------------------------------------------------------------- |
| In-memory storage    | Static input and small scope; a database adds no required capability.   |
| Shapely              | Reliable polygon predicates, including concave outlines.                |
| Startup validation   | Prevents serving queries against partially valid data.                  |
| Linear lookup        | Keeps lookup simple; add indexing when measurements justify it.         |
| Building-only result | A building's volume can include gaps or areas outside floor footprints. |

For this challenge, validated dataset loading, point lookup, and clear frontend results are essential; richer diagnostics and public-deployment hardening are optional future work.

## Run

Clone the repository and, with Docker and Compose v2 installed, run from its root:

```sh
docker compose up -d --build --wait --wait-timeout 120
```

The first build requires internet access to download images and locked dependencies.

Open **[http://127.0.0.1:8080](http://127.0.0.1:8080)**. The default dataset is [example_data.json](backend/tests/fixtures/example_data.json). One container serves the frontend and API. To stop it:

```sh
docker compose down
```

Optionally copy `.env.example` to `.env` before starting. `APP_PORT` changes the localhost port; `DATASET_FILE` selects an existing file, relative to `compose.yaml` or absolute. The file must be readable by container UID 10001. Compose mounts it read-only. Missing or invalid data aborts startup; a valid empty dataset is allowed.

## Example query

```sh
curl 'http://127.0.0.1:8080/api/v1/locations/query?x=11&y=11&z=11'
```

```json
{"outcome":"FLOOR_FOUND","building":"Office building","floor":"Floor 3"}
```

The other successful response shapes are:

```json
{"outcome":"BUILDING_FOUND","building":"Office building","floor":null,"reason":"NO_FLOOR_AT_LOCATION"}
{"outcome":"NO_BUILDING","building":null,"floor":null,"reason":"OUTSIDE_BUILDINGS"}
{"outcome":"NO_BUILDING","building":null,"floor":null,"reason":"EMPTY_DATASET"}
```

The GET endpoint requires finite numeric `x`, `y`, and `z`. Unknown query parameters are rejected with FastAPI's standard 422 response. Negative numbers, decimals, and scientific notation are accepted; missing or invalid values, NaN, infinity, and overflow also receive 422. Unexpected failures return a generic 500 response. Responses use `Cache-Control: no-store`.

API documentation: `/docs` or `/redoc`; schema: `/openapi.json`. Health checks: `/health/live` and `/health/ready`.

## Local development

Use Python 3.12+, Node.js 22.12+ (the image uses Node 24), and npm. Commands below start in the project root. Install the locked backend dependencies:

```sh
python3.14 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r backend/requirements-build.lock -r backend/requirements-test.lock
.venv/bin/python -m pip install --no-deps --no-build-isolation -e ./backend
```

Start the backend on port 8000:

```sh
DATASET_PATH=backend/tests/fixtures/example_data.json \
  .venv/bin/python -m uvicorn building_location.api.app:create_app \
  --factory --host 127.0.0.1 --port 8000 \
  --no-access-log --no-proxy-headers --log-config backend/logging.json
```

In another terminal, start the frontend:

```sh
cd frontend
npm ci
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Vite proxies `/api` to port 8000; set `BACKEND_URL` when starting Vite to change the proxy target. The frontend uses relative `/api/v1` requests with a 10-second timeout, cancellation, stale-response protection, runtime result validation, and retry feedback. Stop development servers with Ctrl-C.

`npm run build` in `frontend/` produces `frontend/dist/`; `npm run preview` serves a local preview. The backend works independently with `STATIC_DIR` unset. To serve built assets locally through FastAPI, set `STATIC_DIR` to the absolute path of `frontend/dist` in the backend command. Static files mount after API, health, and documentation routes; missing paths return 404 without a client-route fallback.

### Backend settings

| Variable                          | Default / meaning                                               |
| --------------------------------- | --------------------------------------------------------------- |
| `DATASET_PATH`                    | Required startup JSON path; Compose sets `/data/buildings.json` |
| `STATIC_DIR`                      | Unset for backend-only operation; image sets `/app/static`      |
| `ALLOWED_HOSTS`                   | `localhost,127.0.0.1`; comma-separated exact hostnames          |
| `ALLOWED_ORIGINS`                 | Empty; optional explicit browser origins, comma-separated       |
| `DATASET_MAX_BYTES`               | `10485760` (10 MiB)                                             |
| `DATASET_MAX_BUILDINGS`           | `1000`                                                          |
| `DATASET_MAX_FLOORS_PER_BUILDING` | `200`                                                           |
| `DATASET_MAX_VERTICES`            | `100000`, across all outlines including closing vertices        |

Limits must be positive integers. Compose forwards host and dataset-limit settings from `.env`; it does not forward `ALLOWED_ORIGINS` because the packaged frontend is same-origin.

Docker's readiness probe connects to `127.0.0.1` and sends the first configured allowed hostname as its `Host` header. For example, `ALLOWED_HOSTS=buildings.example.com` works without adding loopback to the allowlist. Other requests must also use an allowed hostname.

## Tests and validation

After local dependency installation, run from the project root:

```sh
(cd backend && ../.venv/bin/python -W error -m unittest discover -s tests -v)
.venv/bin/validate-buildings backend/tests/fixtures/example_data.json
```

The validator exits 0 for valid data, 1 for invalid/unreadable data, and 2 for invalid arguments. Its `--help` lists admission-limit flags; these CLI flags use their own defaults rather than the server environment settings.

Install Chromium once, then run browser tests:

```sh
cd frontend
PLAYWRIGHT_BROWSERS_PATH=.browsers npx playwright install chromium --no-shell
npm test
```

On Linux, browser installation may also need `--with-deps`. `npm test` builds the frontend and starts temporary backend and preview servers on ports 8001 and 4173; both ports must be free. It requires the project-root `.venv` installed above. Failure traces/screenshots go to `frontend/test-results/`.

To check the packaged application, from the project root:

```sh
docker build --target test -t building-location-test .
docker compose up -d --build --wait --wait-timeout 120
python3 deploy/smoke.py http://127.0.0.1:8080
(cd frontend && BASE_URL=http://127.0.0.1:8080 npx playwright test)
docker compose down
```

The browser command requires the frontend dependencies and Chromium installation above. Adjust both URLs if `APP_PORT` differs. The smoke script expects the supplied dataset and checks static assets, API results, health, documentation, validation, and missing routes. For custom data, also query a point with a known expected result.

These startup checks must exit nonzero:

```sh
docker compose run --rm -e DATASET_PATH=/missing.json app
docker compose run --rm -v "$PWD/backend/tests/fixtures/touching_floors.json:/data/buildings.json:ro" app
```

Regenerate the committed API contract after intentional schema changes:

```sh
(cd backend && ../.venv/bin/python scripts/export_contract.py)
```

The [CI workflow](.github/workflows/ci.yml) defines container backend tests, packaged smoke/startup checks, browser tests, and a healthcheck regression check with `ALLOWED_HOSTS=buildings.example.com`. It expects this project at the checkout root; its presence does not establish a successful hosted run.

## Design and geometry assumptions

- `backend/` and `frontend/` are separate sources. The root `Dockerfile` builds both into one Python runtime image using dependency locks and pinned base images.
- `Point3D`, `Building`, and `Floor` are immutable domain values. The HTTP-independent `LocationService` owns a tuple of validated buildings and returns Pydantic results. There is no database or live dataset reload.
- Each outline is a simple polygon extruded through an inclusive height interval. Coordinates share one metric reference frame. Rings must explicitly close; holes, multipolygons, automatic repair, and tolerance buffers are unsupported.
- Point containment includes XY edges/vertices and both height endpoints. Buildings cannot overlap or touch one another in 3D; floors in the same building cannot overlap or touch. Floors must fit within their building and may touch its boundary.
- Height gaps between floors represent slab thickness. A point in a slab or outside a smaller floor footprint returns the same `NO_FLOOR_AT_LOCATION` result; no slab or neighboring-floor detail is exposed.
- Building names are unique across the dataset; floor names are unique within a building. Comparisons are exact and case-sensitive. Empty datasets and floorless buildings are valid.
- The loader validates the complete dataset before serving requests. Queries reuse validated polygons, filter candidates by height/bounds, then perform exact containment checks. Multiple matches and geometry failures are errors, not no-match results.

## Logging

The shipped `backend/logging.json` sends logs to the console at INFO. Dataset startup reports building/floor counts and elapsed milliseconds. Location requests report start and completion, including status, duration, and outcome when available; validation failures and unexpected errors are included. Health and static requests emit no application flow logs.

Each location request gets an internal correlation ID shared by API and service flow logs. It is not returned in responses. DEBUG adds point acceptance, empty-dataset handling, candidate/exact-match counts, floor checks, and final outcome.

Uvicorn logs unexpected exceptions with their normal tracebacks and messages; these server logs do not carry the internal request ID. Building coordinates are treated as nonsensitive for this challenge, and exception details are retained for diagnosis. Clients still receive a generic error. Uvicorn access logs are disabled by default to avoid duplicating the request flow logs.

To enable DEBUG, change only `loggers.building_location.level` from `INFO` to `DEBUG` in `backend/logging.json`. Restart the local backend with the documented `--log-config backend/logging.json` command. For Docker, that file is copied into the image, so rebuild and recreate:

```sh
docker compose up -d --build --force-recreate --wait
docker compose logs -f app
```

Restore `INFO` and restart (or rebuild/recreate Docker) to turn DEBUG off. Changing Uvicorn's own log level does not enable service DEBUG logs. Logs use the existing console handler; no separate collection service is required for local inspection.

## Operation

Use `docker compose ps` for health and `docker compose logs --tail=100 app` for startup/error diagnostics. Unexpected failures produce normal Uvicorn exception tracebacks while clients receive a generic error. Compose waits for startup health but does not automatically repair an unhealthy application. Shutdown allows 20 seconds in Uvicorn and 30 seconds in Compose.

To update data, retain the old file and place the replacement at a new `DATASET_FILE` path in `.env`. Validate it with `docker compose run --rm app validate-buildings /data/buildings.json` (pass CLI limit flags if server limits differ), then apply it with `docker compose up -d --no-build --force-recreate --wait`. Check readiness and a known query. Restore the old path and repeat the recreation command to roll back. Do not overwrite a mounted file: the running process retains its startup data. This single-instance procedure involves downtime.

For application releases, build under a new `APP_TAG` and retain the previous image and configuration for rollback. Use `--no-build` when restoring a retained image. Dependency locks and base-image pins need deliberate security updates and verification.

See [Production readiness](PRODUCTION_READINESS.md) before exposing the application publicly.

## AI Conversations (GPT-6 Astra Medium)

[Main chat](https://chatgpt.com/s/cx_6aba3d58c8648191ab247f323c6013e4)
[Code simplification by Ponytail plugin](https://chatgpt.com/s/cx_6aba3d6f49948191b3d544efb0d6b4f3)
[Code Review](https://chatgpt.com/s/cx_6aba3d8490b48191b1fdf0b9f194c0d9)
