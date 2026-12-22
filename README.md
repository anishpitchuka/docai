# DocAI

Document Q&A that knows when one document replaces another. See [PROJECT.md](PROJECT.md)
for the spec.

**Status:** step 1 of 8 is done: database, login and tenant isolation. There is no file
upload, search, AI or UI yet. Documents are only titles for now.

## Run it

Needs Docker, and [uv](https://docs.astral.sh/uv/) for the tests.

1. Copy `.env.example` to `.env` and fill in the three values.
2. `docker compose up -d --build`
3. Open http://localhost:8000/docs

The database passwords are set when the volume is first created, so changing them in `.env`
later has no effect on an existing database.

## Test it

```
docker compose up -d --wait db
cd backend
uv run pytest
```

The tests use real Postgres, in a separate `docai_test` database that is recreated each run.

## How tenants are kept apart

1. **The API** takes the tenant from the signed login token, never from the request, and
   filters every query by it.
2. **Postgres** row-level security hides other tenants' rows even if a query forgets the
   filter. The API logs in as `docai_app`, which owns no tables and cannot bypass this.

The tenant is set per transaction, so it cannot carry over to the next request on the same
connection. If none is set, no rows are visible. The one exception is `find_login`, a
database function that looks up a single email at login, before the tenant is known.

## Known limitations

- One email belongs to one organisation.
- No email is sent. An admin passes on temporary passwords, and there is no self-service
  reset: a sole admin who forgets their password is locked out.
- Sign-up reveals whether an email is already registered.
- No rate limit on login attempts yet.
- Changing a password does not cancel tokens already issued. They last up to 60 minutes.
  Removing a user does take effect at once.
