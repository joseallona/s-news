build:
	docker compose build

up:
	docker compose up -d

down:
	docker compose down

setup: up
	sleep 3
	docker compose exec web python manage.py makemigrations
	docker compose exec web python manage.py migrate
	docker compose exec web python manage.py createsuperuser

makemigrations:
	docker compose exec web python manage.py makemigrations

migrate:
	docker compose exec web python manage.py migrate

shell:
	docker compose exec web python manage.py shell

pull-model:
	docker compose exec ollama ollama pull qwen2.5:14b

logs:
	docker compose logs -f

logs-api:
	docker compose logs -f api

test:
	docker compose exec web python manage.py test
