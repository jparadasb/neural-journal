# Portal and data access

## Path of a batch

1. The ESP32 keeps notifications in its RAM queue until the server acknowledges them.
2. The API validates, encrypts and commits the batch. The same transaction issues a PostgreSQL NOTIFY with the batch ID.
3. PostgreSQL delivers the notice only after the commit. The API then reads, decrypts and decodes that batch and sends it to open live views as server-sent events.

There is no write queue on the server. A commit took about 3 ms on the development host. Queueing it would let the server acknowledge data that it could still lose. Everything shown live is therefore already stored. A viewer that disconnects misses live batches but can read them in the history. A slow or closed viewer never delays ingestion.

## Recording control

While idle, the board calls GET /v1/gateway on the ingest service every two seconds with its state in X-Gateway-State. While recording, each batch carries the same header. The response can include X-Command with start or stop. A command is delivered once and expires after 15 seconds, so an offline board does not start recording later. The response also carries X-Time, which sets the board clock between sessions. After a reboot the board resumes by itself with its saved configuration.

## Views

Resumen shows the board, the pinned measures and the last recording. Each measure in Salud opens its own page, where it can be pinned. The pinned list is kept in that browser only. Each view has its own address, so reload and the back button work.

Charts show single days for a week or a month. Longer ranges average the days in each week, month or quarter. Daily totals leave today out of the average because the day is not complete.

## Languages

The portal starts in the first browser language that it supports, or in English. The selector at the bottom of each view changes it, and that browser keeps the choice. Dates and numbers follow the same language, always with a 24-hour clock.

The Spanish text in the source is the key. To add a language, add its name to LANGUAGES and its texts to DICTIONARY in `services/api/web/i18n.js`. `tests/test_i18n.py` reports texts without a translation. The setup page that the board shows is separate and stays in Spanish.

## Sensor contact

En vivo rates each EEG channel from its last two seconds. A clipping channel, or more than 100 µV RMS between 1 and 44 Hz, is Malo. More than 40 µV RMS, or more than 100 µV RMS of 50 or 60 Hz mains noise, is Regular. The mark is the middle of the last five readings. The limits were chosen from a few recordings of one person. They do not measure impedance, and movement or blinks also raise the values.

## 3D waves

The ribbons are decorative. Each height follows that band's share of 1–44 Hz EEG power over the last two seconds, averaged over channels that are not clipping. Blinks, muscle activity and poor contact change it. The view honours the reduced-motion setting.

## Phone activity

Actividad stores location fixes and one movement value per second. Data goes to IndexedDB every ten seconds and leaves the phone only after the server confirms it, so it survives a lost connection. The server encrypts it with DATA_KEY. Start and end times and the activity type are visible to database operators.

A web app cannot record in the background. The browser stops location and motion events when the phone is locked or another app is in front. The app keeps the screen on while recording. Geolocation, motion and installation need HTTPS or localhost. The browser has no access to the phone step counter or to watch data.

## Remote access with GitHub login

Cloudflare Access performs the GitHub login. The API then verifies the signed Access token, its audience and the email. Order matters: create the Access application before the public hostname.

1. In Cloudflare Zero Trust, add a self-hosted Access application for the chosen hostname. Allow only your own email, with GitHub as the only login method. Copy its Application Audience (AUD) tag.
2. Create a tunnel with the Docker connector and copy its token. Do not add the hostname yet.
3. Add these lines to .env. Never commit it.

```sh
ACCESS_TEAM_DOMAIN=<team>.cloudflareaccess.com
ACCESS_AUD=<AUD tag>
ACCESS_EMAILS=<primary email of the GitHub account>
TUNNEL_TOKEN=<tunnel token>
```

4. Start it with `tools/compose-gateway -f compose.tunnel.yml up -d --wait api cloudflared`. Include the same file in later commands that recreate the api service.
5. Add the public hostname to the tunnel with the service http://api:8000. In a private window, confirm that it asks for the GitHub login. Turn on Protect with Access for the hostname, so the tunnel also checks the token.

Cloudflare terminates TLS and can technically read the traffic, including EEG and location. This computer must stay on.

## Endpoints

All require ADMIN_TOKEN as a bearer token or a verified Access login, and exist only on the loopback API, not on the gateway service.

| Endpoint | Content |
| --- | --- |
| GET /v1/overview | Latest 200 sessions with batch and gap counts |
| GET /v1/live | Server-sent events, one per committed batch |
| GET /v1/sessions/{sid}/signals?offset=0&limit=75 | Decoded batches, up to 150 per request |
| GET /v1/sessions/{sid}/export.csv | Whole session, one row per sample and channel |
| GET /v1/status, POST /v1/control | Board state, start and stop |
| /v1/activities | Phone activities: list, read, save and delete |

CSV files are not encrypted. Protect them like the recording key.

## Sample times

BLE delivers packets in bursts. utc_arrival is the gateway receipt time of the packet. utc_estimated spaces samples by the native counter and an assumed rate, then anchors them to the earliest recent arrival. It includes the minimum BLE latency and the gateway clock error, which is up to about 100 ms from USB setup plus later drift. The rates are 256 Hz EEG, 64 Hz optical and 49.6 Hz motion. The motion value comes from one 12-second recording and needs confirmation on a longer one. Estimates in a history window can differ slightly from the export because each starts its own clock.

Originals remain unchanged in the database. Decoding can be corrected later and applied to old sessions.
