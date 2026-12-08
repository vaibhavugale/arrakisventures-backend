# Arrakis Ventures — Marketplace & Bidding Backend

FastAPI + PostgreSQL (`pgvector`) backend for a fixed-price & live-auction marketplace with AI-powered natural-language search, semantic recommendations, background embedding ingestion, cart, mocked checkout, and real-time bidding.

---

## 1. Prerequisites

- **Python 3.13+**
- **[uv](https://docs.astral.sh/uv/)** (`brew install uv`)
- **PostgreSQL 15+** with the **`pgvector`** extension enabled

---

## 2. Local Setup

### 2.1 Install Dependencies
```bash
uv sync
```

### 2.2 Configure Environment Variables
Copy `.env.example` to `.env` and fill in your values:
```bash
cp .env.example .env
```

Key variables in `.env`:
```env
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/arrakis_marketplace
JWT_SECRET_KEY=change-me-in-production

# AI Provider: "gemini" (default) (local)
AI_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_CHAT_MODEL=gemini-2.5-flash
GEMINI_EMBEDDING_MODEL=models/gemini-embedding-001

# If using local Ollama instead:
# AI_PROVIDER=ollama
# OLLAMA_BASE_URL=http://localhost:11434
# OLLAMA_CHAT_MODEL=llama3.2
# OLLAMA_EMBEDDING_MODEL=nomic-embed-text
```

---

## 3. Database Migration & Seed Data

### 3.1 Run Alembic Migrations
```bash
uv run alembic upgrade head
```

### 3.2 Seed Users (1 Super Admin, 2 Buyers, 2 Sellers)
```bash
uv run python -m scripts.seed_users
```

| Role | Email | Password |
| :--- | :--- | :--- |
| `SUPER_ADMIN` | `superadmin@arrakisventures.com` | `SuperAdmin@123` |
| `BUYER` | `buyer1@arrakisventures.com` | `Buyer@123` |
| `BUYER` | `buyer2@arrakisventures.com` | `Buyer@123` |
| `SELLER` | `seller1@arrakisventures.com` | `Seller@123` |
| `SELLER` | `seller2@arrakisventures.com` | `Seller@123` |

### 3.3 Seed Products, Categories & Embeddings
Injects 32 realistic products across 5 categories (`FIXED_PRICE`, `AUCTION`, `AUCTION_WITH_BUY_NOW`), test users, `ingestion_jobs`, and `product_embeddings`:
```bash
uv run python -m scripts.seed_products
```

---

## 4. Run the Server Locally

```bash
uv run uvicorn app.main:app --reload
```

- **API Docs (Swagger):** `http://localhost:8000/docs`
- **Health Check:** `GET http://localhost:8000/health`
- **Background Worker:** Starts automatically inside FastAPI `lifespan` and polls `ingestion_jobs` every 5 seconds.

---

## 5. Run Automated Tests

```bash
uv run pytest
```

Or run specific suites:
```bash
uv run pytest tests/test_database_smoke.py tests/test_cart_checkout_orders.py tests/test_embedding_worker.py tests/test_websocket_bids.py -v
```

---

