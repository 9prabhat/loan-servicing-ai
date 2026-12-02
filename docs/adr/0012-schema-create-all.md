# 0012 · Schema via create_all in the POC; Alembic in production

## Context
The schema will change several times during a short build, and reviewers run the system from scratch.

## Decision
Services create their tables at start-up with SQLAlchemy `create_all`; the seed script reloads data in seconds.

## Alternatives considered
- **Alembic migrations from day one:** the production answer, but each early change would need a migration with no deployed data to protect.

## Consequences
- Fast iteration; a fresh database every time.
- Production adds Alembic with an initial migration generated from the final models.
