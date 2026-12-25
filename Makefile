.DEFAULT_GOAL := help
.PHONY: help up stop down start purge status verify sell drill case big load patch prune explain \
	servers secrets packages generate lint test mutants test-lab check

# A global PYTHONPATH, such as the one a sourced ROS 2 setup sets, would put its packages and pytest plugins ahead of
# the virtual environment's.
unexport PYTHONPATH

SCALE ?= small
MINUTES ?= 10
PER_SECOND ?= 20
TO ?= update
GB ?= 120
TIMES ?= 1
# --locked: exactly the versions in uv.lock, or an error.
OPSLAB := uv run --locked opslab

help:
	@echo "up         build the whole lab, or bring it up to date: make up SCALE=tiny, small or year"
	@echo "stop       stop everything, which gives the memory back; the databases stay (also: make down)"
	@echo "start      start a lab that was stopped"
	@echo "purge      delete the lab: containers, databases, backups, images, packages and secrets"
	@echo ""
	@echo "status     one look at everything"
	@echo "verify     check what the lab promises; fails if a promise is not kept"
	@echo "sell       let cashiers sell: make sell MINUTES=10 PER_SECOND=20"
	@echo "drill      break something, repair it, measure: make drill NAME=power-cut TIMES=1, or without a name for the list"
	@echo "case       a slow query, its repair, and both times: make case NAME=sniffing, or without a name for the list"
	@echo "big        a database of many gigabytes on an instance of its own: make big GB=120"
	@echo ""
	@echo "load       make a new history of sales: make load SCALE=tiny, small or year"
	@echo "patch      update SQL Server on one server after the other: make patch TO=update, installed or same"
	@echo "prune      delete backups that nobody needs any more"
	@echo "explain    the trade system's tables by the names people know: make explain TABLE=_Document40"
	@echo ""
	@echo "servers    settings, logins and jobs of all servers, after a change under infra/ or db/dba"
	@echo "secrets    passwords, keys and certificates that are missing"
	@echo "packages   download Microsoft's packages and check their checksums"
	@echo "generate   write ssis/, monitoring/grafana/dashboards/ and the measured numbers in docs/"
	@echo "check      lint, test, and look whether the tests notice faults that are made on purpose; without the lab"
	@echo "test-lab   the tests that need the lab to be up"
	@echo ""
	@echo "Everything else: uv run opslab --help"

up:
	$(OPSLAB) up --scale $(SCALE)

stop start status verify prune servers secrets packages:
	$(OPSLAB) $@

down: stop

purge:
	$(OPSLAB) purge
	rm -rf .venv .mypy_cache .ruff_cache .pytest_cache .ansible .mutants
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

sell:
	$(OPSLAB) sell --minutes $(MINUTES) --per-second $(PER_SECOND)

drill:
	$(OPSLAB) drill $(NAME) --times $(TIMES)

case:
	$(OPSLAB) case $(NAME)

big:
	$(OPSLAB) big --gb $(GB)

load:
	$(OPSLAB) load --scale $(SCALE) --replace

patch:
	$(OPSLAB) patch --to $(TO)

explain:
	$(OPSLAB) explain $(TABLE)

generate:
	$(OPSLAB) ssis
	$(OPSLAB) dashboards
	$(OPSLAB) numbers

lint:
	uv run --locked ruff format --check .
	uv run --locked ruff check .
	uv run --locked mypy
	uv run --locked sqlfluff lint db
	cd infra/ansible && uv run --locked ansible-lint --offline

# The alert rules are tested with Prometheus' own tool, in its image. That needs Docker, but not the lab.
test:
	uv run --locked pytest -n auto tests/unit tests/alerts

mutants:
	uv run --locked python tests/mutants.py

test-lab:
	uv run --locked pytest -n 4 --dist loadgroup tests/lab

check: lint test mutants
