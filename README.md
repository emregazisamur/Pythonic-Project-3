# Pythonic-Project-3
# Game Sales Hunter (COE203 Project)

A CLI game price tracker built with Python and PostgreSQL. It monitors prices across digital storefronts via CheapShark and Steam APIs, converts USD prices to TRY using live exchange rates, scrapes upcoming seasonal sale dates, evaluates 7 discount and budget rules, and sends deduplicated alerts via Telegram and the terminal.

## Quick Start (For Evaluation)

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Run Automated Tests (No Database or `.env` Required)
Because business rules are decoupled via the **Repository Pattern** (`InMemoryRepository` vs `PostgresRepository`), you can verify all rules, multi-cycle price drops, and OOP invariants immediately without configuring PostgreSQL:
```bash
python -m pytest -v
```

### 3. Connect Your Own PostgreSQL Database
Copy `.env.example` to `.env` and provide any PostgreSQL connection URI (local PostgreSQL or Neon):
```bash
cp .env.example .env
```

Initialize the schema and load the storefront catalog in one command:
```bash
python cli.py init-db
```

## CLI Usage

Launch the interactive menu with no arguments:
```bash
python cli.py
```

Or run direct subcommands:
```bash
# Register a user (links Telegram chat_id automatically, or pass --chat-id <id>)
python cli.py register --name Alice --budget 5000

# Add a game to the wishlist (supports typo suggestions)
python cli.py add "Hades" --target 10.00

# Fetch current prices, evaluate rules, and send alerts (--console skips Telegram)
python cli.py check --console

# Start periodic background monitoring (interval in minutes)
python cli.py watch --interval 15 --console

# View formatted wishlist report with live USD -> TRY conversion
python cli.py report
```