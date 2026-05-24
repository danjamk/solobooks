# =============================================================================
# solobooks
# =============================================================================

PROJECT := solobooks
DATA_DIR := data
DB := $(DATA_DIR)/billing.db
REPO_DIR := $(shell pwd)
UV := uv

# Load a value from .env / .env.local (last match wins)
define load_env
$(strip $(shell (grep '^$(1)=' .env 2>/dev/null ; \
                 grep '^$(1)=' .env.local 2>/dev/null) | \
                tail -1 | cut -d '=' -f2-))
endef

SB_ENV := $(or $(call load_env,SB_ENV),prod)
BACKUP_DIR := $(subst ~,$(HOME),$(or $(call load_env,SB_BACKUP_DIR),backups))
SERVICE_LABEL := com.solobooks.$(SB_ENV)
PLIST := $(HOME)/Library/LaunchAgents/$(SERVICE_LABEL).plist
WEB_PORT := $(shell $(UV) run python -c "from app.config import settings; print(settings.web_port)" 2>/dev/null || echo 8000)

# Environment guards
define require_prod
@if [ "$(SB_ENV)" != "prod" ]; then \
	echo "$(COLOR_RED)Error: make $(1) can only run in prod (current: $(SB_ENV))$(COLOR_RESET)"; exit 1; \
fi
endef

define require_dev
@if [ "$(SB_ENV)" != "dev" ]; then \
	echo "$(COLOR_RED)Error: make $(1) can only run in dev (current: $(SB_ENV))$(COLOR_RESET)"; exit 1; \
fi
endef

COLOR_RESET := \033[0m
COLOR_BOLD := \033[1m
COLOR_GREEN := \033[32m
COLOR_YELLOW := \033[33m
COLOR_RED := \033[31m
COLOR_CYAN := \033[36m

.DEFAULT_GOAL := help

# =============================================================================
# Help
# =============================================================================

.PHONY: help
help: ## Show available commands
	@echo ""
	@echo "$(COLOR_BOLD)$(PROJECT) [$(SB_ENV)] — Available Commands$(COLOR_RESET)"
	@echo ""
	@echo "$(COLOR_BOLD)  Development$(COLOR_RESET)"
	@grep -E '^(run|lint|format|test):.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "    $(COLOR_CYAN)%-20s$(COLOR_RESET) %s\n", $$1, $$2}'
	@echo ""
	@echo "$(COLOR_BOLD)  Data$(COLOR_RESET)"
	@grep -E '^(migrate|provision|provision-sample|seed-test-data|clean-test-data|import|backup|restore):.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "    $(COLOR_CYAN)%-20s$(COLOR_RESET) %s\n", $$1, $$2}'
	@echo ""
	@echo "$(COLOR_BOLD)  Services$(COLOR_RESET)"
	@grep -E '^(deploy|health|service-install|service-uninstall|service-status):.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "    $(COLOR_CYAN)%-20s$(COLOR_RESET) %s\n", $$1, $$2}'
	@echo ""

# =============================================================================
# Development
# =============================================================================

.PHONY: run
run: ## Run web UI (dev=8001, prod=8000)
	$(UV) run uvicorn app.main:app --reload --port $(WEB_PORT)

.PHONY: lint
lint: ## Run linter
	$(UV) run ruff check .

.PHONY: format
format: ## Format code
	$(UV) run ruff format .

.PHONY: test
test: ## Run all tests
	$(UV) run pytest

# =============================================================================
# Data
# =============================================================================

.PHONY: migrate
migrate: ## Run database migrations
	$(UV) run python scripts/migrate.py

.PHONY: provision
provision: ## Migrate + interactive setup (company, consultant, client)
	$(UV) run python scripts/bootstrap.py

.PHONY: provision-sample
provision-sample: ## Migrate + load sample data (no prompts)
	$(UV) run python scripts/bootstrap.py --sample

.PHONY: seed-test-data
seed-test-data: ## Load test scenario data (Widgets Inc client)
	$(UV) run python scripts/seed_test_data.py

.PHONY: clean-test-data
clean-test-data: ## Remove test scenario data
	$(UV) run python scripts/clean_test_data.py

.PHONY: import
import: ## Import xlsx data (one-time)
	$(UV) run python scripts/import_sheets.py

.PHONY: restore
restore: ## Restore DB from a backup (interactive selection)
	@RESTORE_DIR="$(BACKUP_DIR)"; \
	if [ ! -d "$$RESTORE_DIR" ]; then \
		echo "$(COLOR_RED)Error: backup directory $$RESTORE_DIR not found$(COLOR_RESET)"; exit 1; \
	fi; \
	BACKUPS=$$(find "$$RESTORE_DIR" -maxdepth 1 -name 'billing-*.db' -print0 \
		| xargs -0 ls -t 2>/dev/null); \
	if [ -z "$$BACKUPS" ]; then \
		echo "$(COLOR_RED)No backups found in $$RESTORE_DIR$(COLOR_RESET)"; exit 1; \
	fi; \
	COUNT=$$(echo "$$BACKUPS" | wc -l | tr -d ' '); \
	echo ""; \
	echo "$(COLOR_BOLD)Backups in:$(COLOR_RESET) $$RESTORE_DIR"; \
	echo "$(COLOR_BOLD)Showing newest 20 of $$COUNT:$(COLOR_RESET)"; \
	echo ""; \
	echo "$$BACKUPS" | head -20 | awk '{ \
		cmd = "du -h \"" $$0 "\" 2>/dev/null | cut -f1"; \
		cmd | getline size; close(cmd); \
		n = split($$0, parts, "/"); \
		printf "  \033[36m%2d)\033[0m %-45s %s\n", NR, parts[n], size; \
	}'; \
	echo ""; \
	read -p "Select backup number (or q to cancel): " choice; \
	if [ "$$choice" = "q" ] || [ -z "$$choice" ]; then \
		echo "Cancelled."; exit 0; \
	fi; \
	SELECTED=$$(echo "$$BACKUPS" | sed -n "$${choice}p"); \
	if [ -z "$$SELECTED" ]; then \
		echo "$(COLOR_RED)Invalid selection$(COLOR_RESET)"; exit 1; \
	fi; \
	echo ""; \
	echo "$(COLOR_BOLD)Integrity check...$(COLOR_RESET)"; \
	INTEGRITY=$$(sqlite3 "$$SELECTED" "PRAGMA integrity_check" 2>&1); \
	if [ "$$INTEGRITY" != "ok" ]; then \
		echo "$(COLOR_RED)Integrity check failed: $$INTEGRITY$(COLOR_RESET)"; \
		echo "$(COLOR_RED)Aborting restore.$(COLOR_RESET)"; exit 1; \
	fi; \
	echo "  $(COLOR_GREEN)ok$(COLOR_RESET)"; \
	echo ""; \
	echo "$(COLOR_YELLOW)This will replace $(DB) with:$(COLOR_RESET)"; \
	echo "  $$(basename "$$SELECTED")"; \
	read -p "Continue? [y/N] " confirm; \
	if [ "$$confirm" != "y" ]; then \
		echo "Cancelled."; exit 0; \
	fi; \
	echo ""; \
	echo "Backing up current DB before restore..."; \
	mkdir -p "$(BACKUP_DIR)"; \
	STAMP=$$(date +%Y-%m-%d-%H%M%S); \
	PRE_DEST="$(BACKUP_DIR)/billing-$(SB_ENV)-$$STAMP-pre-restore.db"; \
	if [ -f "$(DB)" ]; then \
		sqlite3 "$(DB)" ".backup '$$PRE_DEST'"; \
		echo "  $(COLOR_GREEN)$$PRE_DEST$(COLOR_RESET)"; \
	else \
		echo "  $(COLOR_YELLOW)No existing DB to back up$(COLOR_RESET)"; \
	fi; \
	echo "Restoring..."; \
	cp "$$SELECTED" "$(DB)"; \
	echo ""; \
	echo "$(COLOR_GREEN)Restored $(DB) from $$(basename "$$SELECTED")$(COLOR_RESET)"

.PHONY: backup
backup: ## Backup local DB with timestamp
	@mkdir -p "$(BACKUP_DIR)"
	@if [ ! -f "$(DB)" ]; then \
		echo "$(COLOR_RED)Error: $(DB) not found$(COLOR_RESET)"; exit 1; \
	fi
	@STAMP=$$(date +%Y-%m-%d-%H%M%S); \
	DEST="$(BACKUP_DIR)/billing-$(SB_ENV)-$$STAMP.db"; \
	sqlite3 "$(DB)" ".backup '$$DEST'"; \
	if [ -f "$$DEST" ]; then \
		SIZE=$$(du -h "$$DEST" | cut -f1); \
		echo "$(COLOR_GREEN)Backed up to $$DEST ($$SIZE)$(COLOR_RESET)"; \
	else \
		echo "$(COLOR_RED)Backup failed$(COLOR_RESET)"; exit 1; \
	fi

# =============================================================================
# Services (launchd)
# =============================================================================

define PLIST_CONTENT
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$(SERVICE_LABEL)</string>
  <key>ProgramArguments</key>
  <array>
    <string>$(UV)</string>
    <string>run</string>
    <string>uvicorn</string>
    <string>app.main:app</string>
    <string>--port</string>
    <string>$(WEB_PORT)</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$(REPO_DIR)</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$(REPO_DIR)/logs/web.log</string>
  <key>StandardErrorPath</key>
  <string>$(REPO_DIR)/logs/web-error.log</string>
</dict>
</plist>
endef
export PLIST_CONTENT

.PHONY: service-install
service-install: ## Install launchd service for web UI
	@echo "Installing $(SERVICE_LABEL) on port $(WEB_PORT)..."
	@mkdir -p $(HOME)/Library/LaunchAgents $(REPO_DIR)/logs
	@launchctl bootout gui/$$(id -u)/$(SERVICE_LABEL) 2>/dev/null || true
	@echo "$$PLIST_CONTENT" > $(PLIST)
	@launchctl bootstrap gui/$$(id -u) $(PLIST)
	@echo "$(COLOR_GREEN)$(SERVICE_LABEL) installed and running$(COLOR_RESET)"
	@echo "  Web UI: http://localhost:$(WEB_PORT)"

.PHONY: service-uninstall
service-uninstall: ## Uninstall launchd service
	@launchctl bootout gui/$$(id -u)/$(SERVICE_LABEL) 2>/dev/null || true
	@rm -f $(PLIST)
	@echo "$(COLOR_GREEN)$(SERVICE_LABEL) uninstalled$(COLOR_RESET)"

.PHONY: service-status
service-status: ## Show launchd service status
	@echo "$(COLOR_BOLD)Service: $(SERVICE_LABEL)$(COLOR_RESET)"
	@launchctl print gui/$$(id -u)/$(SERVICE_LABEL) 2>/dev/null \
		| grep -E '(state|pid|last exit)' \
		|| echo "  $(COLOR_YELLOW)Not installed$(COLOR_RESET)"
	@echo ""
	@echo "$(COLOR_BOLD)Port $(WEB_PORT):$(COLOR_RESET)"
	@lsof -i :$(WEB_PORT) -P -n 2>/dev/null | head -3 \
		|| echo "  $(COLOR_YELLOW)Nothing listening$(COLOR_RESET)"

.PHONY: health
health: ## Check service, web UI, and database health
	@echo ""
	@echo "$(COLOR_BOLD)Health Check — $(PROJECT) [$(SB_ENV)]$(COLOR_RESET)"
	@echo ""
	@echo "$(COLOR_BOLD)Git:$(COLOR_RESET)"
	@SHA=$$(git rev-parse --short HEAD 2>/dev/null || echo "unknown"); \
	BRANCH=$$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown"); \
	DIRTY=$$(git diff --quiet 2>/dev/null && echo "" || echo " $(COLOR_YELLOW)(dirty)$(COLOR_RESET)"); \
	echo "  $$BRANCH @ $$SHA$$DIRTY"
	@echo ""
	@echo "$(COLOR_BOLD)Service:$(COLOR_RESET)"
	@if launchctl print gui/$$(id -u)/$(SERVICE_LABEL) >/dev/null 2>&1; then \
		echo "  $(COLOR_GREEN)$(SERVICE_LABEL) is registered$(COLOR_RESET)"; \
		PID=$$(launchctl print gui/$$(id -u)/$(SERVICE_LABEL) 2>/dev/null | grep 'pid =' | awk '{print $$NF}'); \
		if [ -n "$$PID" ] && [ "$$PID" != "0" ]; then \
			echo "  PID: $$PID"; \
			STARTED=$$(ps -o lstart= -p $$PID 2>/dev/null); \
			[ -n "$$STARTED" ] && echo "  Up since: $$STARTED"; \
		fi; \
	else \
		echo "  $(COLOR_RED)$(SERVICE_LABEL) not found — run make service-install$(COLOR_RESET)"; \
	fi
	@echo ""
	@echo "$(COLOR_BOLD)Web UI (port $(WEB_PORT)):$(COLOR_RESET)"
	@if curl -sf -o /dev/null http://localhost:$(WEB_PORT)/ 2>/dev/null; then \
		echo "  $(COLOR_GREEN)Responding on http://localhost:$(WEB_PORT)$(COLOR_RESET)"; \
	else \
		echo "  $(COLOR_RED)Not responding on port $(WEB_PORT)$(COLOR_RESET)"; \
	fi
	@echo ""
	@echo "$(COLOR_BOLD)Database:$(COLOR_RESET)"
	@if [ -f "$(DB)" ]; then \
		echo "  $(COLOR_GREEN)$(DB) exists$(COLOR_RESET)"; \
		SIZE=$$(du -h "$(DB)" | cut -f1); \
		echo "  Size: $$SIZE"; \
	else \
		echo "  $(COLOR_RED)$(DB) not found$(COLOR_RESET)"; \
	fi
	@echo ""
	@echo "$(COLOR_BOLD)Migrations:$(COLOR_RESET)"
	@APPLIED=$$(sqlite3 "$(DB)" "SELECT COUNT(*) FROM schema_migration" 2>/dev/null || echo 0); \
	AVAILABLE=$$(ls -1 migrations/*.sql 2>/dev/null | wc -l | tr -d ' '); \
	if [ "$$APPLIED" = "$$AVAILABLE" ]; then \
		echo "  $(COLOR_GREEN)All $$AVAILABLE migrations applied$(COLOR_RESET)"; \
	else \
		echo "  $(COLOR_YELLOW)$$APPLIED of $$AVAILABLE migrations applied — run make migrate$(COLOR_RESET)"; \
	fi
	@echo ""

.PHONY: deploy
deploy: ## Stop service, backup DB, migrate, restart service
	$(call require_prod,deploy)
	@echo "$(COLOR_BOLD)Deploying $(PROJECT) [$(SB_ENV)]...$(COLOR_RESET)"
	@echo ""
	@echo "Stopping service..."
	@launchctl bootout gui/$$(id -u)/$(SERVICE_LABEL) 2>/dev/null || true
	@sleep 1
	@echo "Rotating logs..."
	@for f in $(REPO_DIR)/logs/web.log $(REPO_DIR)/logs/web-error.log; do \
		[ -f "$$f" ] && mv "$$f" "$$f.prev"; \
	done
	@echo "Backing up database..."
	@mkdir -p "$(BACKUP_DIR)"
	@STAMP=$$(date +%Y-%m-%d-%H%M%S); \
	DEST="$(BACKUP_DIR)/billing-$(SB_ENV)-$$STAMP.db"; \
	sqlite3 "$(DB)" ".backup '$$DEST'"; \
	if [ -f "$$DEST" ]; then \
		echo "  $(COLOR_GREEN)$$DEST$(COLOR_RESET)"; \
	else \
		echo "  $(COLOR_RED)Backup failed — aborting deploy$(COLOR_RESET)"; exit 1; \
	fi
	@echo "Running migrations..."
	@$(UV) run python scripts/migrate.py
	@echo "Starting service..."
	@launchctl bootstrap gui/$$(id -u) $(PLIST)
	@sleep 1
	@echo ""
	@echo "$(COLOR_GREEN)Deploy complete$(COLOR_RESET)"
	@echo ""
	@$(MAKE) --no-print-directory health
