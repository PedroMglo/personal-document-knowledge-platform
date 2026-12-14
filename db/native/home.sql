CREATE SCHEMA core;

CREATE TABLE core.properties (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE core.rooms (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    property_id uuid NOT NULL REFERENCES core.properties(id),
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z][a-z0-9_]{1,48}$'),
    display_name text NOT NULL,
    schema_name text NOT NULL UNIQUE,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX rooms_property_idx ON core.rooms(property_id);

-- Global identities remain stable even when an asset moves to another room.
CREATE TABLE core.assets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id),
    name text NOT NULL,
    category text NOT NULL,
    manufacturer text,
    model text,
    serial_number text,
    acquired_on date,
    warranty_until date,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    verification_status text NOT NULL DEFAULT 'pending'
        CHECK (verification_status IN ('pending','confirmed','conflict')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX assets_room_category_idx ON core.assets(room_id, category);
CREATE INDEX assets_name_idx ON core.assets(name);

CREATE TABLE core.finishes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id),
    location text NOT NULL, -- e.g. north wall, island worktop, flooring
    material_type text,
    brand text,
    product_reference text,
    color_reference text,
    care_instructions text,
    verification_status text NOT NULL DEFAULT 'pending'
        CHECK (verification_status IN ('pending','confirmed','conflict')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX finishes_room_idx ON core.finishes(room_id);

CREATE TABLE core.issues (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id),
    asset_id uuid REFERENCES core.assets(id) ON DELETE SET NULL,
    finish_id uuid REFERENCES core.finishes(id) ON DELETE SET NULL,
    title text NOT NULL,
    description text,
    priority text NOT NULL DEFAULT 'normal'
        CHECK (priority IN ('low','normal','high','urgent')),
    state text NOT NULL DEFAULT 'open'
        CHECK (state IN ('open','in_progress','resolved','dismissed')),
    reported_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz
);
CREATE INDEX issues_room_state_idx ON core.issues(room_id, state);

CREATE TABLE core.maintenance (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id), -- location at intervention time
    asset_id uuid REFERENCES core.assets(id) ON DELETE SET NULL,
    issue_id uuid REFERENCES core.issues(id) ON DELETE SET NULL,
    description text NOT NULL,
    performed_on date,
    cost_amount numeric(12,2) CHECK (cost_amount IS NULL OR cost_amount >= 0),
    currency char(3) NOT NULL DEFAULT 'EUR',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX maintenance_room_date_idx ON core.maintenance(room_id, performed_on DESC);

-- Exact, referentially valid links between a document and house entities.
CREATE TABLE documents.room_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    room_id uuid NOT NULL REFERENCES core.rooms(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, room_id)
);
CREATE TABLE documents.asset_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    asset_id uuid NOT NULL REFERENCES core.assets(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, asset_id)
);
CREATE TABLE documents.finish_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    finish_id uuid NOT NULL REFERENCES core.finishes(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, finish_id)
);
CREATE TABLE documents.issue_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    issue_id uuid NOT NULL REFERENCES core.issues(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, issue_id)
);

CREATE TABLE core.asset_movements (
 id bigserial PRIMARY KEY, asset_id uuid NOT NULL REFERENCES core.assets(id),
 from_room_id uuid NOT NULL REFERENCES core.rooms(id),
 to_room_id uuid NOT NULL REFERENCES core.rooms(id), actor text NOT NULL,
 moved_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE core.facts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), entity_id uuid NOT NULL REFERENCES core.assets(id),
 predicate text NOT NULL, value jsonb NOT NULL, proposal_id uuid,
 state text NOT NULL CHECK(state IN ('confirmed','conflict','outdated')),
 UNIQUE(entity_id,predicate)
);
