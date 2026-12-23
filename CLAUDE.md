# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

`netbox-dwdm` is a [NetBox](https://github.com/netbox-community/netbox) plugin for documenting DWDM optical network objects. It is distributed as `netbox-dwdm` and installs as a Django app named `netbox_dwdm`.

**Status: hardware, installed pins, cross-connects, services, spectrum claims, site diagram.** The plugin describes what each NetBox device type and module type can do: its optics as `OpticalBlock`, `DeviceOrModuleTypeOpticalPin` and `InternalOpticalLink`, its digital layer on NetBox's own interface and module bay templates as `Transceiver` (with its `TransceiverMode`s) and `OduBlock` (an ODU mux or switch) (see `docs/hardware.md`). Every installed device and module has its pins, and every port position its fibres (`DeviceOrModuleOpticalPin`, kept by the database). On installed units it records the cross-connects set on switching blocks (`OpticalCrossConnect`, which belong to the spectrum services that use them) and on ODU switches (`DigitalCrossConnect`, between two installed interfaces). It stores services by their ends (`OpticalSpectrumService` between two add/drop ports, both ways, `OpticalTransportSignal`, `OpticalDigitalService`; see `docs/services.md`). The database follows each spectrum service's light pin by pin (`SpectrumClaim`) and refuses any write that would make two lights overlap in frequency on one pin; the services' state comes from the claims. A site diagram draws it all (`docs/diagram.md`). Path computation (`docs/routing.md`) finds routes for spectrum services (the cross-connects to set, checked by following their light against the claims) and for digital services (line transceivers, transport signals, digital cross-connects). The designs and their checklists are in `docs/design/` (`site-diagram-and-services.md`, `spectrum-claims.md`, `path-computation.md`, then `digital-layer.md`).

Design rules to keep:

- **The hardware is described on types; only what is configured or ordered refers to installed units.** Blocks, pins, links and ODU blocks belong to exactly one device type or module type; a transceiver to its interface template. The digital layer has no pins: a pluggable goes into the ODU block that has its bay (the nearest one), worked out by `digital.py`. Optical cross-connects belong to one installed device or module (`InstalledUnitModel`, device xor module) and refer to the pins its type describes; digital ones join two installed interfaces; services refer to installed front ports and interfaces. Neither copies what the types or NetBox record. Installed units are joined by what NetBox already records: cables, front ⇄ rear port mappings, and cards in module bays (a card pin's `connector` meets the parent's pin with the same `module_bay_template` + `connector`). Backplanes are internal links on the chassis type. NetBox does not record which template a component came from: `Tracer.installed` finds it by the template's resolved name, or, for components people renamed, by creation order (NetBox creates a unit's components at once, in its templates' order). Never rely on component names alone.
- **Derive, don't store — except what a database constraint must see.** A link's hardware type comes from its pins; OTN capacity comes from a mode's `signal` via `g709.py`, and an ODU mux's tributary slots from the line's mode; the site diagram is laid out from the rows on every load; a service's path, platforms and state are worked out. Installed pins (`DeviceOrModuleOpticalPin`) and spectrum claims (`SpectrumClaim`) are stored because the exclusion constraint that makes overlapping light impossible needs rows; the database keeps them right (triggers in `sql/`, cascades), they are never written by people, and they can always be recomputed from what people enter. Claims have no pages of their own (REST API and GraphQL only): pages show what they say, as the light and free spectrum on pins and ports and a service's state. The stored pieces of presentation are `OpticalLayout` (where people placed blocks and ports on a type's Optical Internals diagram) and `SiteDiagramLayout` (a named saved view of the site diagram: a scope, its filters, where people put, turned and mirrored the units, and which are open; the page opens the one its URL names, `view`, with whatever filters are then set, or the one with exactly its scope and filters; the page's **Saved view** picker lists them), each saved for everyone at their request; they have no list or form views, only their diagram, the REST API and GraphQL.
- **Single-row rules are database constraints** (with a `violation_error_message` written for people); rules that need other rows go in `clean()`. The exception is a rule that concurrent writers (orchestrator, scripts, people) could race, or one about how rows of several tables fit together: optical cross-connect overlaps and spectrum claim overlaps are PostgreSQL exclusion constraints (`btree_gist`); digital slot overlaps are re-checked on save under a per-unit `pg_advisory_xact_lock`; installed pins, cross-connect ownership and transport signal carriers are checked by triggers in `sql/`, at the statement or at commit, raising SQLSTATE `DW001`. Foreign keys the database must cascade are declared `on_delete=DO_NOTHING, db_constraint=False` in Django (its `DB_CASCADE` is refused next to NetBox's models, check `fields.E323`) and get their `ON DELETE CASCADE` constraint in the migration's SQL. Never add the `intarray` extension: it redefines `&&` on integer arrays and breaks NetBox's own array queries.

The NetBox ⇄ plugin version pairing is strict (declared in `netbox_dwdm/__init__.py` via `min_version`/`max_version` and tabulated in `COMPATIBILITY.md`, linked from `README.md`). The current version (`0.1.0`, in `netbox_dwdm/version.py`) targets NetBox 4.7.x (`min_version = '4.7.0'`, `max_version = '4.7.99'`). Changing the plugin's NetBox version range almost always requires migrations and import changes against NetBox internals — add a new row to `COMPATIBILITY.md` when you do.

## Development workflow

The `develop/` directory contains a full Docker Compose stack (NetBox + worker + Postgres + Redis). The plugin source is bind-mounted into the NetBox container, so edits on the host take effect after a container restart (or `runserver` autoreload). The `Makefile` wraps everything — prefer it over raw `docker compose`.

The stack depends on nothing outside this repository; example-orchestrator-optical includes `develop/docker-compose.yml` as it is (hence the `netbox-` prefix on every service name), and that is where the user runs NetBox day to day, together with the orchestrator. Keep the file usable both ways: paths relative to `develop/`, no dependency on the orchestrator. `make test` and `make migrations` run in their own project (`netbox_dwdm`) and work while the orchestrator stack runs; `make start` does not (both publish port 8000).

Common commands (all run via `make`):

- `make cbuild` — build the dev image. Pass `NETBOX_VER=vX.Y.Z PYTHON_VER=3.12` to target a different NetBox tag.
- `make debug` / `make start` / `make stop` — run the stack in foreground / detached / stop.
- `make destroy` — stop the stack **and drop the Postgres volume** (`netbox_dwdm_pgdata_netbox_dwdm`). Use when migrations get wedged.
- `make migrations` — generate Django migrations for the plugin (writes into `netbox_dwdm/migrations/`). Required after any `models.py` change.
- `make test` — run `python manage.py test --noinput netbox_dwdm --exclude-tag slow` inside the container (`--noinput` drops a test database a `--keepdb` run left behind instead of asking): about 5 minutes of tests, plus about 7 to create the test database (migrations) since it runs without `--keepdb`. Tests live in `netbox_dwdm/tests/`. Run a single test with: `docker compose -f develop/docker-compose.yml -p netbox_dwdm run netbox python manage.py test netbox_dwdm.tests.test_api.SomeTestCase.test_method`.
- `make test-all` — the whole suite, about 26 minutes on an otherwise idle machine. The tests tagged `@tag("slow")`, `test_routing.ScenarioTest` (~7.5 min) and `test_routing_fuzz.FuzzTest` (~17 min), are nearly all of it: they check the route finder against the exhaustive oracle (`tests/oracle.py`), which simulates the light in PostgreSQL for every combination of cross-connects. Run it when routing, the claims or the SQL change, and before a release, without a short timeout; a new oracle-checked test gets `@tag("slow")`. While working, run the modules you touched (several at once: `manage.py test --keepdb netbox_dwdm.tests.test_models netbox_dwdm.tests.test_views …`). Never run two test runs at once: they share the `--keepdb` test database, and a run that overlaps another (or a busy dev stack) takes far longer. Killing `docker compose run` (a timeout) leaves its container running: stop that container before starting again.
- `make update-query-counts` — record the SQL query-count baselines NetBox 4.7's test framework asserts against, into `netbox_dwdm/tests/query_counts.json`. Must run serially. The baselines are merged into the file, so running only the affected modules with `-e UPDATE_QUERY_COUNTS=1` updates just their entries.
- `make nbshell` / `make shell` — NetBox shell / Django shell.
- `make adduser` — create a superuser.
- `make pbuild` — build sdist/wheel. Releases are published by `.github/workflows/publish-pypi.yaml` when a `vX.Y.Z` tag is pushed (see `CONTRIBUTING.md`).
- `make relpatch` — bump patch version on a release branch (requires clean working tree; runs `pysemver bump patch` against `netbox_dwdm/version.py`).

The version string lives in a single place: `netbox_dwdm/version.py` (read by both `pyproject.toml` and `PluginConfig`).

## Architecture

This is a standard NetBox plugin — `netbox_dwdm/__init__.py` exposes a `PluginConfig` subclass as `config`, which NetBox discovers when the plugin is listed in `PLUGINS`. Everything else follows NetBox's plugin conventions.

### Surface area (one module per concern)

As models are added, use the same module layout as certified netbox plugins:

- `models.py` — models inheriting from `netbox.models.NetBoxModel`.
- `api/` — DRF serializers/viewsets mounted via `NetBoxRouter`.
- `graphql/` — strawberry-django schema, types, filters.
- `filtersets.py` / `forms.py` / `tables.py` — FilterSets, edit/filter/bulk forms, django-tables2 tables.
- `urls.py` — uses `utilities.urls.get_model_urls()` rather than hand-written URL patterns.
- `views.py` — model views registered with `register_model_view()`.
- `views.py` also registers the **Optical** tab on `DeviceType` and `ModuleType` pages.
- `navigation.py` — menu items.
- `search.py` — `SearchIndex` subclasses for NetBox global search.
- `panels.py` — detail pages are built from NetBox 4.7 panels and layouts (`template_name = "generic/object.html"`), not per-object templates.
- `g709.py` — ITU-T G.709 tables (client mapping, tributary slots).
- `trace.py` — where light goes through installed hardware (cables, port mappings, bays, links, blocks, cross-connects); it ends at a transceiver's interface.
- `digital.py` — the digital layer of installed units (`docs/design/digital-layer.md`): the transceiver an interface is, the signals it may run at (described, or named by its NetBox type), the ODU block its signal goes into (nearest block wins), a mux's slots from the line's mode, the digital walk a digital service's state comes from, and the G.709 rules of a digital cross-connect.
- `services.py` — each service's state: a spectrum service's from its claims, the trace saying why light stops; a transport signal's from the trace (from its transceivers' interfaces); a digital service's from the digital walk.
- `spectrum.py` — what an installed pin carries and the spectrum still free on it (from the claims).
- `routing.py` — path computation (`docs/design/path-computation.md`): `Network` reads the installed graph for one request and follows light with hypothetical cross-connects in one query (`netbox_dwdm_light_through()`, `sql/0002_routing.sql`), checking it against the claims; `Way` is one way on the graph of switch decisions (A*, Yen); `routes()` pairs the ways (always symmetric); `create_service`, `create_with`, `reroute_with` write a route in one transaction. Parity with the claims is tested: change one, change both.
- `spectrum_assignment.py` — routes regardless of frequency with the bands that fit (`usable`), a chosen band checked (`with_band`), first fit.
- `routing_digital.py` — digital services: the line each client reaches (a mux client its line, a switch port every line of its switch), an existing transport signal or a new one with its spectrum service, the line slots (a mux's fixed ones, or the lowest free G.709 asks for, on new digital cross-connects); each plan checked in a savepoint.
- `diagram.py` — the site diagram's data (JSON), including each hardware type's Optical Internals data (`panels.type_diagram`); `ServiceChainData` is the service viewer's (the same page and script, the devices on a service's way in its order, `chain`, placed one under the other by `chainPlace`, each box turned and mirrored the way that makes its routed lines shortest); `static/netbox_dwdm/site-diagram.js` lays it out and draws it, drawing each unit the way its type's tab does (`optical-diagram.js`: pads, cell, layout) and sharing helpers via `diagram-common.js`. The layout functions also run in Node (`module.exports`).
- `network_map.py` — the network map's data (`docs/map.md`), written into the page: the sites with optical hardware at NetBox's coordinates, one line per pair of sites joined by fibres, the services on each cable (its claims), and a service's way (`state_of().way`); `static/netbox_dwdm/network-map.js` draws it with Leaflet (vendored unmodified in `static/netbox_dwdm/vendor/leaflet/`; update it as its `README.md` there says). Names are written as text, never as HTML.
- `static/netbox_dwdm/optical-diagram.js` — the Optical Internals diagram; its starting layout comes from ELK (elkjs, vendored unmodified in `static/netbox_dwdm/vendor/elkjs/` with its EPL-2.0 licence; no CDN, installations may be offline). Update it as its `README.md` there says.
- `migrations/` — always generated via `make migrations`, never hand-written. The exceptions are `BtreeGistExtension()`, the first operation of `0001_initial`, added by hand because Django cannot generate extensions, and `0002_functions_and_triggers`, which loads the SQL in `sql/` (`0002_installed_pins.sql`, `0002_optical_next.sql`, `0002_cross_connect_services.sql`, `0002_spectrum_claims.sql`, `0002_routing.sql`: functions, triggers, the `ON DELETE CASCADE` constraints of foreign keys Django declares `DO_NOTHING`, and the fibres of the ports a NetBox in use has already) and removes it all when reversed; `0003_retune` replaces two of its triggers, so that a spectrum service's band and its transport signals' carriers can change in one transaction (`OpticalSpectrumService.save()` moves the carriers and WSS slots with the band, `docs/services.md`). Every SQL function sets `search_path FROM CURRENT` and no trigger has a `WHEN` clause (NetBox lost its own triggers on dump and restore that way). An SQL file is versioned with its migration, named after it, and never edited afterwards: a change is a new file and a new migration, with its `reverse_sql`. A model renamed together with its related names is generated in two steps (rename first), or Django drops and recreates it. Files generated in the container belong to root: `chown` them back.
- `installed.py`, `signals.py`, `middleware.py`, `sql/` — `docs/design/spectrum-claims.md`: the installed pins (kept by the database, told by `signals.py` which template each component came from), the edges of the light in SQL (`netbox_dwdm_optical_next`, parity-tested against `trace.py`; in `sql/0002_optical_next.sql`), the spectrum claims and their propagation, the cable profiles copied after `migrate`. Refusals raise SQLSTATE `DW001` with a sentence, which `middleware.py` shows to people. Light is propagated in loops, never in nested triggers (paths are long); removing a claim's parent sets it NULL and a row trigger deletes the subtree flat.
- Tests that expect a check at commit to refuse run `tests/test_installed.at_commit()`: it defers the constraints at the test's level first, because PostgreSQL restores the constraint mode a savepoint saved at its first `SET CONSTRAINTS`. Run the suite serially: with `--keepdb`, `--parallel` clones miss new migrations.

### Plugin settings

`DWDMConfig.default_settings` is empty. Access settings at runtime via `settings.PLUGINS_CONFIG['netbox_dwdm']`, and document each new one in `docs/configuration.md`.

## Architecture Conventions

Inherited from NetBox core (https://github.com/netbox-community/netbox/blob/main/CLAUDE.md) — this plugin follows the same conventions as a NetBox Django app:

- **Apps**: Each Django app owns its models, views, API serializers, filtersets, forms, and tests.
- **Views**: Use `register_model_view()` to register model views by action (e.g. "add", "list", etc.). List views typically don't need to add `select_related()` or `prefetch_related()` on their querysets: Prefetching is handled dynamically by the table class so that only relevant fields are prefetched.
- **REST API**: DRF serializers live in `<app>/api/serializers.py`; viewsets in `<app>/api/views.py`; URLs auto-registered in `<app>/api/urls.py`. REST API views typically don't need to add `select_related()` or `prefetch_related()` on their querysets: Prefetching is handled dynamically by the serializer so that only relevant fields are prefetched.
- **GraphQL**: Strawberry types in `<app>/graphql/types.py`.
- **Filtersets**: `<app>/filtersets.py` — used for both UI filtering and API `?filter=` params.
- **Tables**: `django-tables2` used for all object list views (`<app>/tables.py`).
- **Detail pages**: NetBox 4.7 panels and layouts in `panels.py` / `views.py` (no per-object templates).
- **Tests**: Mirror the app structure in `<app>/tests/`. Use `netbox.configuration_testing` for test config. Prefer NetBox's `APIViewTestCases`/`ViewTestCases` base classes over hand-written `test_*` methods.

## Coding Standards

Inherited from NetBox core:

- Follow existing Django conventions; don't reinvent patterns already present in the codebase.
- New models must include `created`, `last_updated` fields (inherit from `NetBoxModel` where appropriate).
- Every model exposed in the UI needs: model, serializer, filterset, form, table, views, URL route, and tests.
- API serializers must include a `url` field (absolute URL of the object).
- Use `FeatureQuery` for generic relations (config contexts, custom fields, tags, etc.).
- Avoid adding new dependencies without strong justification.
- Avoid running `ruff format` on existing files, as this tends to introduce unnecessary style changes.
- Don't craft Django database migrations manually: Prompt the user to run `make migrations` instead (which runs `manage.py makemigrations` inside the dev container).

## Test conventions

Test file layout (`test_filtersets.py`, `test_forms.py` and `test_search.py` are not written yet):

| File | What it covers |
|---|---|
| `test_models.py` | Model `__str__`, `clean()` validation, property logic, unique constraints |
| `test_g709.py` | The G.709 tables |
| `test_api.py` | REST API + GraphQL via `APIViewTestCases` base classes |
| `test_views.py` | UI views via `ViewTestCases` base classes |
| `test_filtersets.py` | FilterSet `search()` and explicit filter fields |
| `test_forms.py` | Form-level logic not exercised by view tests |
| `test_search.py` | `SearchIndex` registration and `to_cache()` field capture |

- `_get_base_url()` must return `'plugins:netbox_dwdm:{model_name}_{{}}'`.
- Use `setUpTestData` for all fixtures; set dynamic `cls.form_data` (FK PKs) inside `setUpTestData`, not as a class attribute.
- `develop/configuration.py` sets `DEBUG = 'test' not in sys.argv` so that `debug_toolbar` is excluded from `INSTALLED_APPS` during test runs.

## Conventions to preserve

- When adding a model, add it across **all** of: `models.py`, `forms.py`, `tables.py`, `filtersets.py`, `api/serializers.py`, `api/views.py`, `api/urls.py`, `graphql/types.py`, `graphql/filters.py`, `graphql/schema.py`, `navigation.py`, `urls.py`, `search.py` (if it should appear in global search), `panels.py` (detail page), a migration, tests, and `docs/models/<name>.md` (listed in the `mkdocs.yml` nav). Missing any of these breaks either the UI, REST API, GraphQL, or global search.
- GraphQL query fields are prefixed `netbox_dwdm_` (e.g. `netbox_dwdm_device_or_module_type_optical_pin_list`); types that have a `_name` natural-ordering column exclude it.
- GraphQL filter classes need an alias at the conventional `netbox_dwdm.graphql.filters.<Model>Filter` path, which NetBox 4.7 uses to discover a model's filter.
- Set `verbose_name_plural` explicitly whenever Django's default pluraliser gets it wrong.
