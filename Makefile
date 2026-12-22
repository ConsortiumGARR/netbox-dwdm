PYTHON_VER?=3.12
NETBOX_VER?=v4.7.5

NAME=netbox-dwdm

COMPOSE_FILE=./develop/docker-compose.yml
BUILD_NAME=netbox_dwdm
VERFILE=./netbox_dwdm/version.py


cbuild:
	docker compose -f ${COMPOSE_FILE} \
		-p ${BUILD_NAME} build \
		--build-arg netbox_ver=${NETBOX_VER} \
		--build-arg python_ver=${PYTHON_VER}

debug:
	@echo "Starting Netbox .. "
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} up

start:
	@echo "Starting Netbox in detached mode.. "
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} up -d

stop:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} down

destroy:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} down
	docker volume rm -f ${BUILD_NAME}_pgdata_netbox_dwdm

nbshell:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} run netbox python manage.py nbshell

shell:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} run netbox python manage.py shell

adduser:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} run netbox python manage.py createsuperuser

collectstatic:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} run netbox python manage.py collectstatic

migrations:
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} up -d netbox-postgres
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} \
	run netbox python manage.py makemigrations --name ${BUILD_NAME}
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} down

pbuild:
	python3 -m pip install --upgrade build
	python3 -m build

relpatch:
	$(eval GSTATUS := $(shell git status --porcelain))
ifneq ($(GSTATUS),)
	$(error Git status is not clean. $(GSTATUS))
endif
	git checkout main
	git remote update
	git pull origin main
	$(eval CURVER := $(shell cat $(VERFILE) | grep -oE '[0-9]+\.[0-9]+\.[0-9]+'))
	$(eval NEWVER := $(shell pysemver bump patch $(CURVER)))
	$(eval RDATE := $(shell date '+%Y-%m-%d'))
	git checkout -b release-$(NEWVER) origin/main
	echo '__version__ = "$(NEWVER)"' > $(VERFILE)
	git commit -am 'bump ver'
	git push origin release-$(NEWVER)
	git checkout main


# `make test` leaves out the tests tagged "slow" (the routing scenarios and the fuzz, checked
# against the exhaustive oracle: ~25 minutes). `make test-all` runs them too: do it when
# routing, the claims or the SQL change, and before a release.
# --noinput: a test database left by a --keepdb run is dropped instead of asking (no TTY here).
test: TEST_ARGS=--exclude-tag slow
test test-all: cbuild
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} run --rm --remove-orphans netbox python manage.py test --noinput ${BUILD_NAME} ${TEST_ARGS}; \
	status=$$?; \
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} down; \
	exit $$status


# Record the SQL query-count baselines in netbox_dwdm/tests/query_counts.json.
# Must run serially (UPDATE_QUERY_COUNTS is incompatible with --parallel).
# The slow tests record no counts (plain TestCases), so they are left out; the file is merged,
# entries of tests not run stay. Commit the regenerated file.
update-query-counts: cbuild
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} run --rm --remove-orphans \
		-e UPDATE_QUERY_COUNTS=1 netbox python manage.py test --noinput ${BUILD_NAME} --exclude-tag slow; \
	status=$$?; \
	docker compose -f ${COMPOSE_FILE} -p ${BUILD_NAME} down; \
	exit $$status
