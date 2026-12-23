# Apple Health

Apple Health has no server API. The iPhone must send the data. Two sources feed the Salud (health) tab.

## History

On the iPhone open Salud, tap your picture and choose Exportar todos los datos de salud. Move the ZIP to this computer, outside the project folder. Then run:

```sh
(set -a; . ./.env; set +a; .venv/bin/python -m tools.import_health /path/to/export.zip --dry-run)
(set -a; . ./.env; set +a; .venv/bin/python -m tools.import_health /path/to/export.zip)
```

The first command only shows a summary. The import keeps daily values, sleep and workouts. Raw samples, routes, clinical records and personal details are not sent. A new import replaces the previous one and keeps phone syncs. The ZIP is not encrypted, so delete or protect it afterwards.

## Phone sync with Health Auto Export

On the iPhone open the portal, sign in, and go to Salud, Conectar el iPhone. Each link opens the app and creates one automation, following the [deep link format](https://help.healthyapps.dev/en/health-auto-export/automations/deep-link/). Workout routes are off. Review and enable each automation in the app. The links contain the phone credential, so do not share them.

The same screen can copy the URL and headers for manual setup. Do not open the URL in a browser. It only accepts data and answers Unauthorized. For manual setup, create an automation:

| Setting | Value |
| --- | --- |
| Type | REST API |
| URL and headers | Copied from the portal |
| Data type | Health Metrics. Create separate automations for Workouts and State of Mind |
| Format | JSON |
| Time Grouping | Day |
| Summarize Data | On |
| Date Range | Default (previous day and today) |

Setting names come from the app documentation and can differ by version. The server refuses hourly points and unsummarised sleep, because partial data would give wrong daily totals. The Salud tab shows the last error and any data it does not use.

The metric list is METRICS in services/api/web/health.js. Weight, cardio recovery, walking steadiness and stair speed are not in the link, because the documentation does not give a single exact name for them. The history import does include walking steadiness, stair speed, weight and cardio recovery. The server lists any name or unit that it does not know.

Not used: nutrition, blood glucose, swimming, skiing, skating, paddling, body mass index, lean mass, effort scores and alerts.

## Access

POST /v1/health/sync needs HEALTH_TOKEN and, through Cloudflare, a service token. Neither can read data or open the portal. Values are encrypted with DATA_KEY. Dates and event types are visible to database operators.

After the [remote access setup](portal.md#remote-access-with-github-login):

1. In Cloudflare Zero Trust, create a service token for the phone. Its secret is shown once.
2. Create a second Access application for only the path v1/health/sync of the portal hostname. Give it one Service Auth policy that includes only that token.
3. In the tunnel, add a rule for that path before the general one, with the same service and the audience tag of the second application.
4. Add these lines to .env and recreate the api service. Older installations also need HEALTH_TOKEN, a random value of at least 32 characters.

```sh
HEALTH_CF_ID=<service token client ID>
HEALTH_CF_SECRET=<service token client secret>
```

Renew the service token before it expires.

## How values are combined

- Synced values replace imported ones for the same day. Apple already merges watch and phone in them.
- The export lists watch and phone separately. In each 15-minute slot the importer uses the watch, and another device only where the watch has nothing. This matched the iPhone step and distance totals exactly in a two-day comparison.
- Sleep that starts after 18:00 belongs to the next day. One device is used per night, preferring one with sleep stages.
- Data deleted on the iPhone is not deleted here. Import a new export or erase everything in the Salud tab.
- The Salud tab compares the median of the last 14 full days with every 14-day median of the previous year. It marks values outside the 5 to 95 percent range. It needs 7 days in each window and 90 past windows. With many metrics, some will fall outside by chance.
- Wearing the watch less lowers active energy, exercise and standing hours. Check that before reading a drop as a real change.
- Handwashing, mindful minutes, weight and blood pressure can have several entries per day. They are added or averaged.
- These values are for personal exploration. They do not diagnose anything.
