# Neural Journal

Self-hosted recorder for a Muse 2 headband, phone activity and Apple Health data. An ESP32-S3 receives the headband over Bluetooth and uploads it over HTTPS to a server you run. A web portal shows the signals live, keeps the history and exports it.

> For personal exploration only. This is not a medical device and it does not diagnose anything. The project is not affiliated with InteraXon, the maker of Muse.

## Features

- **Gateway.** ESP32-S3 firmware for EEG, optical and motion data. It reconnects by itself after a power cut and opens a Wi-Fi setup portal when no known network is available.
- **Reliable uploads.** The board keeps each batch until the server confirms the database commit. Retries never create duplicates, and gaps are recorded.
- **Live and history.** Signals appear right after they are stored. Past sessions can be browsed and downloaded as CSV.
- **Phone activity.** An installable web app records location and movement, including without a connection.
- **Apple Health.** Import the full history and receive daily updates from the Health Auto Export app. The portal compares the last 14 days with your usual range.
- **Privacy.** Recordings are encrypted before they reach the database. There are no analytics. Remote access is optional.

The portal is in Spanish and English. It follows the browser language, and a selector at the bottom of each view changes it.

## Screenshots

All values are invented.

| Summary | One measure | Live | Sessions |
| --- | --- | --- | --- |
| <img src="docs/images/summary.png" width="200" alt="Summary view with the board state and pinned health measures"> | <img src="docs/images/measure.png" width="200" alt="Resting heart rate over six months"> | <img src="docs/images/live.png" width="200" alt="Live recording with the contact of each sensor and the EEG bands"> | <img src="docs/images/sessions.png" width="200" alt="Recordings grouped by day"> |

<img src="docs/images/health-dark.png" width="800" alt="Health view on a desktop in dark mode, with measures outside the usual range">

## How it works

```mermaid
flowchart LR
  Muse[Muse 2] -- Bluetooth LE --> ESP[ESP32-S3]
  ESP -- HTTPS, private CA --> Ingest[Ingest service]
  Phone[Phone web app] -- HTTPS --> API[API and portal]
  Health[Health Auto Export] -- HTTPS --> API
  Ingest --> DB[(PostgreSQL)]
  API <--> DB
```

Built with ESP-IDF and NimBLE, FastAPI, SQLAlchemy, PostgreSQL 17 and plain JavaScript.

## Quick start

You need Docker Engine with Compose v2, [uv](https://docs.astral.sh/uv/) and Python 3.12 or later. No hardware is required: a simulator sends a synthetic recording.

```sh
git clone https://github.com/jparadasb/neural-journal.git
cd neural-journal
uv sync --locked
.venv/bin/python tools/setup.py
docker compose up --build --wait api
docker compose run --rm --build simulator
```

Open http://127.0.0.1:8080 and enter the ADMIN_TOKEN value from `.env`. The simulated session appears under Histórico (history).

`tools/setup.py` creates `.env` once with random credentials and refuses to overwrite it. **Back up `.env` securely.** Without its DATA_KEY, existing recordings cannot be read.

## Guides

| Guide | Content |
| --- | --- |
| [Gateway](docs/gateway.md) | Build, install and set up the ESP32-S3 |
| [Portal](docs/portal.md) | Recording, endpoints, phone app and remote access with GitHub login |
| [Apple Health](docs/health.md) | History import, daily sync and how values are combined |
| [Transport](docs/transport.md) | Batch format and delivery rules |
| [Architecture](docs/architecture.md) | Decisions, roadmap and hardware references |

## Repository layout

| Path | Content |
| --- | --- |
| `firmware/esp32-s3` | Gateway firmware |
| `services/api` | API, database migrations and web portal |
| `services/signal_processing` | Muse packet decoding and sample timing |
| `packages/protocols` | Data formats shared by the services and tools |
| `tools` | Setup, simulator, board control and Apple Health import |
| `tests` | Python, C and browser tests |

## Development

```sh
.venv/bin/ruff check .
.venv/bin/pytest -q
(set -a; . ./.env; set +a; .venv/bin/pytest -q)
```

The first test run needs no services, only a C compiler. The second also tests the running API. It creates its own sessions and removes them. The `.cjs` files are browser tests that need Node.js and Playwright. `portal_live.cjs` starts a real recording when a headband is ready.

The API contract is at http://127.0.0.1:8080/openapi.json while the API runs.

## Security and limits

- Port 8080 listens only on the local computer. Do not expose it directly. Use the [remote access setup](docs/portal.md#remote-access-with-github-login).
- The gateway endpoint is meant for a trusted private network, not the internet.
- Recording times, activity types and session metadata are not encrypted in the database.
- The board stores its Wi-Fi password and upload token without encryption. The token can only upload data.
- There are no automatic backups. `docker compose down` keeps the data. Removing the volume destroys it.
- One headband and one user are supported. A long outage or a power cut can lose data that the board had not uploaded.
- Signal quality and calibration are not verified.

## Credits

The packet layout follows the work of [Muse LSL](https://github.com/alexandrebarachant/muse-lsl) and [BrainFlow](https://github.com/brainflow-dev/brainflow).

## License

[MIT](LICENSE)
