# Contributing

Thanks for contributing to `netbox-dwdm`. This document covers the development
environment, the test workflow, and the conventions to follow when adding to the plugin.

## Requirements

* Docker with Compose v2 (`docker compose`, not `docker-compose`)
* GNU Make

Everything runs inside a Docker Compose stack, so no local Python environment or
PostgreSQL install is needed.

## Branches

Branch from `main` and open pull requests against it. Release branches
(`release-X.Y.Z`) are cut from `main`.

## Development environment

`develop/` contains a Compose stack (NetBox + worker + PostgreSQL + Redis). The plugin
source is bind-mounted into the NetBox container, so edits on the host apply after a
container restart, or immediately under `runserver` autoreload.

The stack is self-contained: it depends on nothing outside this repository. Stacks that
use the plugin, such as example-orchestrator-optical, include `develop/docker-compose.yml`
as it is; its services are named `netbox`, `netbox-worker`, `netbox-postgres` and
`netbox-redis` so they do not clash with theirs. Run one of the two at a time: both
publish NetBox on port 8000. `make test` and `make migrations` use their own containers
and work while the other stack runs.

Always drive the stack through `make` rather than raw `docker compose`, so the project
name and compose file stay consistent.

| Command | What it does |
|---|---|
| `make cbuild` | Build the dev image |
| `make debug` | Run the stack in the foreground |
| `make start` | Run the stack detached |
| `make stop` | Stop the stack |
| `make destroy` | Stop the stack **and drop the PostgreSQL volume** |
| `make adduser` | Create a superuser |
| `make nbshell` / `make shell` | NetBox shell / Django shell |
| `make migrations` | Generate migrations for the plugin |
| `make test` | Build the image, then run the test suite without the slow tests |
| `make test-all` | Build the image, then run the whole test suite, slow tests included |
| `make update-query-counts` | Regenerate the query-count baselines (see below) |
| `make collectstatic` | Run `collectstatic` |

To target a different NetBox version or Python version, override the build args — the
defaults live at the top of the `Makefile`:

```
make cbuild NETBOX_VER=v4.7.0 PYTHON_VER=3.12
```

Use `make destroy` when migrations get wedged; it drops the database volume so the next
start applies migrations from scratch.

## Tests

```
make test
```

This builds the image and runs `python manage.py test --noinput netbox_dwdm --exclude-tag slow`
inside the container: about 5 minutes of tests, plus about 7 to create the test database
from the migrations. The tests tagged `slow` (the routing scenarios and the
fuzz test, which check the route finder against an exhaustive search) take about 25 minutes
more; run them with

```
make test-all
```

when routing, the spectrum claims or the SQL change, and before a release.

To run a single test:

```
docker compose -f develop/docker-compose.yml -p netbox_dwdm run netbox \
  python manage.py test netbox_dwdm.tests.test_api.SomeTestCase.test_method
```

Tests live in `netbox_dwdm/tests/`, mirroring the structure of the plugin. Prefer NetBox's
`ViewTestCases`/`APIViewTestCases` base classes: adding a model to a subclass pulls in a
large amount of coverage for free.

### Query-count baselines

NetBox asserts that list views execute a known number of SQL queries, using per-app
baselines committed at `netbox_dwdm/tests/query_counts.json`. A test fails if the
recorded key is missing or the count has changed.

If you add a model with a list view, or change prefetching, serializers, or table
columns in a way that moves the query count, regenerate the baselines and commit the
result:

```
make update-query-counts
```

This runs the suite with `UPDATE_QUERY_COUNTS=1`, which records observed counts instead
of asserting them. It must run serially — the update mode refuses to run under
`--parallel`. Review the diff before committing: an unexpected jump usually means an
N+1 was introduced rather than that the baseline was stale.

## Migrations

Never hand-write migrations. After any change to `models.py`:

```
make migrations
```

This runs `makemigrations` inside the container and writes into
`netbox_dwdm/migrations/`. Commit the generated file with the model change.

A migration that also *moves data* — a `RunPython` or `RunSQL` operation — must set
`fake_on_branch` on the `Migration` class to declare how it behaves inside a
[netbox-branching](https://github.com/netboxlabs/netbox-branching) branch schema.

## Adding a model

A model has to be wired through every layer, or the UI, REST API, GraphQL, or global
search will be silently incomplete. Add it to all of:

`models.py`, `forms.py`, `tables.py`, `filtersets.py`, `api/serializers.py`,
`api/views.py`, `api/urls.py`, `graphql/types.py`, `graphql/filters.py`,
`graphql/schema.py`, `navigation.py`, `urls.py`, `search.py` (if it should be
searchable), `panels.py` (the detail page), a migration, and tests.

Then document it: add `docs/models/<name>.md` and a matching entry under **Data Model** in
the `nav` section of `mkdocs.yml`. A page that is not listed in the nav is built but
unreachable.

See [CLAUDE.md](CLAUDE.md) for a fuller description of the architecture and conventions.

## Documentation

Prose documentation lives in `docs/` and is built with
[MkDocs](https://www.mkdocs.org/) using the Material theme. `mkdocs.yml` at the repository
root defines the theme and the navigation tree.

The build tooling is not part of the plugin's dependencies. To preview locally:

```
pip install mkdocs-material
mkdocs serve
```

`README.md` is deliberately kept short: it covers what the plugin is, a brief install, and
a table of contents pointing into `docs/`. Anything longer belongs on a docs page.

`docs/changelog.md` pulls in the root `CHANGELOG.md` via a snippet include, so release
notes are written in one place only. `COMPATIBILITY.md` stays at the root and is linked to.

## Coding standards

The plugin follows NetBox core's conventions:

* Mirror the patterns used by existing models rather than introducing new ones.
* Models exposed in the UI inherit from `NetBoxModel`, which provides change logging,
  tags, custom fields, and journaling.
* API serializers include a `url` field.
* List and API views generally don't need `select_related()` / `prefetch_related()` —
  prefetching is derived from the table and serializer.
* Don't run `ruff format` across existing files; it produces large unrelated diffs.
* Avoid new dependencies without strong justification.

## Compatibility and releases

The version string has a single home: `netbox_dwdm/version.py`, read by both `pyproject.toml`
and `PluginConfig`.

The NetBox ⇄ plugin version pairing is strict, and it is recorded in four places that
must be kept in step:

1. `min_version` / `max_version` in `netbox_dwdm/__init__.py`
2. The table in `COMPATIBILITY.md`
3. The table under *Compatibility* in `README.md`
4. The `compatibility` list in `netbox-plugin.yaml`

The CI workflow (`.github/workflows/ci.yaml`) runs the tests against the NetBox versions in
its matrix: add a new supported NetBox release there too.

User-visible changes go in `CHANGELOG.md` under the target release. Each release opens with a
short summary saying whether it is a major, minor or patch release and what kind of changes it
brings; breaking changes go under a bold **Breaking Changes** header, with links to their
issues, and an upgrade note where one is needed.

To release:

1. Run `make test-all`.
2. Set the version in `netbox_dwdm/version.py` (`make relpatch` bumps the patch version on a
   release branch; it requires a clean working tree) and date the release in `CHANGELOG.md`.
3. Merge to `main`, then tag it: `git tag vX.Y.Z && git push origin vX.Y.Z`. The tag must be
   the version in `version.py`, with a `v` in front.
4. The `publish-pypi.yaml` workflow builds the package and publishes it to PyPI by trusted
   publishing (no token). Then create the GitHub release from the tag, with the changelog
   section as its notes.

`make pbuild` builds the sdist and wheel locally, to check what will ship.

If you add non-Python files that need to ship in the package, add them to `MANIFEST.in`:
setuptools includes in the package the data files the sdist has, and nothing else.
