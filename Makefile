.PHONY: up demo down logs

.env:
	@set -eu; umask 077; set -C; { \
		printf 'RABBITMQ_PASSWORD=%s\n' "$$(openssl rand -hex 24)"; \
		printf 'JWT_SECRET=%s\n' "$$(openssl rand -hex 32)"; \
		printf 'SERVICE_TOKEN=%s\n' "$$(openssl rand -hex 32)"; \
		printf 'DEMO_PASSWORD=%s\n' "$$(openssl rand -hex 12)"; \
		printf 'SCHEDULER_PASSWORD=%s\n' "$$(openssl rand -hex 12)"; \
		printf 'ADMIN_EMAIL=admin@ffs.local\n'; \
		printf 'ADMIN_PASSWORD=%s\n' "$$(openssl rand -hex 12)"; \
	} > "$@"

up demo: .env
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f
