.PHONY: install fixtures test cov lint run clean

install:
	python -m pip install -r requirements.txt

fixtures:
	python scripts/make_fixtures.py

test:
	python -m pytest -q

cov:
	python -m pytest --cov=app --cov-report=term-missing

lint:
	python -m compileall -q app tests scripts

run:
	uvicorn app.main:app --reload --port 8000

clean:
	rm -rf .pytest_cache __pycache__ htmlcov .coverage
