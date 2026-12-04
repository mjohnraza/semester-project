# InsForge setup for the customer-profile mirror

The app mirrors every saved customer profile into InsForge when
`INSFORGE_BASE_URL` and `INSFORGE_ANON_KEY` are set. The mirror targets the table
named by `INSFORGE_CUSTOMER_TABLE` (default `customer_profiles`) and upserts on
`profile_id`, so that column must be the primary key.

## 1. Create the table

Run `customer_profiles.sql` in the InsForge SQL editor, or use the admin
migration endpoint:

```bash
curl -X POST "$INSFORGE_BASE_URL/api/database/migrations" \
  -H "Authorization: Bearer $INSFORGE_ADMIN_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"version\":\"20261204000000\",\"name\":\"customer-profiles\",\"sql\":$(python -c 'import json,sys; print(json.dumps(open("deploy/insforge/customer_profiles.sql").read()))')}"
```

## 2. Configure the app

```dotenv
INSFORGE_BASE_URL="http://localhost:7130"
INSFORGE_ANON_KEY="<anon key>"
INSFORGE_CUSTOMER_TABLE="customer_profiles"
```

## 3. Confirm

- `GET /api/health` lists `insforge` under `integrations` as `configured`, or
  `failing` with the HTTP status if the table is unreadable.
- Saving a profile on **Serve Your Customers** writes a row; the
  `/api/integrations/insforge/probe` probe reports the table check too.

The table definition matches the mirror payload exactly: `profile_id`, `name`,
`segment`, `contact`, `pain_points`, `symptoms`, `root_cause`, `notes`, `brief`,
`updated_at`. `created_at` is filled by the default.
