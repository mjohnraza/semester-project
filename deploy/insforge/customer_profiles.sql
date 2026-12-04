-- InsForge table for the customer-profile mirror (src/integrations/hooks.py).
--
-- Apply once against the configured InsForge deployment, either from the
-- InsForge SQL editor or with the admin migration endpoint:
--
--   curl -X POST "$INSFORGE_BASE_URL/api/database/migrations" \
--     -H "Authorization: Bearer $INSFORGE_ADMIN_KEY" \
--     -H "Content-Type: application/json" \
--     -d '{"version":"20261204000000","name":"customer-profiles",
--          "sql":"'"$(tr '\n' ' ' < deploy/insforge/customer_profiles.sql | sed "s/'/''/g")"'"}'
--
-- The app writes with INSFORGE_ANON_KEY and `Prefer: resolution=merge-duplicates`,
-- so profile_id must stay a primary key (or unique) for upserts to replace the
-- same row instead of appending duplicates.

create table if not exists public.customer_profiles (
    profile_id   text primary key,
    name         text not null,
    segment      text,
    contact      text,
    pain_points  jsonb not null default '[]'::jsonb,
    symptoms     jsonb not null default '[]'::jsonb,
    root_cause   text,
    notes        text,
    brief        text,
    updated_at   timestamptz,
    created_at   timestamptz not null default now()
);

create index if not exists customer_profiles_segment_idx
    on public.customer_profiles (segment);

create index if not exists customer_profiles_created_at_idx
    on public.customer_profiles (created_at desc);

comment on table public.customer_profiles is
    'Mirror of Agentic Studio Serve Your Customers profiles (one row per profile_id).';

-- Row Level Security is intentionally left disabled for this server-side mirror.
-- If you enable it, add a policy that lets the key used by INSFORGE_ANON_KEY
-- insert and update every row of this table, otherwise the mirror will report
-- HTTP 401/403 in /api/health.
