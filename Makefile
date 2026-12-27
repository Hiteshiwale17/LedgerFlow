.PHONY: install up down migrate seed test lint fmt bench api-dev worker web-dev web-build

install:
	pip install -e ".[dev]"
	cd web && npm install

up:
	docker compose up --build -d

down:
	docker compose down

migrate:
	alembic upgrade head

seed:
	ledgerflow seed-demo

test:
	pytest --cov=ledgerflow --cov-report=term-missing

lint:
	ruff check src tests benchmarks
	ruff format --check src tests benchmarks
	mypy src

fmt:
	ruff check --fix src tests benchmarks
	ruff format src tests benchmarks

bench:
	python benchmarks/bench_ingest.py
	python benchmarks/bench_workers.py

api-dev:
	uvicorn ledgerflow.interfaces.api.app:create_app --factory --reload --host 0.0.0.0 --port 8000

worker:
	ledgerflow worker run

web-dev:
	cd web && npm run dev

web-build:
	cd web && npm run build
