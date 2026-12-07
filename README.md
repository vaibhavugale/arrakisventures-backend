# Akkai Marketplace — Backend Foundation

Backend database and configuration foundation for a Catalogue + Bidding Marketplace with AI-powered product search and RAG, built with **FastAPI**, **SQLModel**, **PostgreSQL**, **SQLAlchemy (async)**, **Alembic**, **pgvector**, **Pydantic Settings**, and **uv**.

## Project Structure

```text
app/
├── main.py                        # FastAPI application, lifespan, and API v1 router registration
├── api/
│   └── v1/
│       ├── router.py              # API v1 router aggregator (/api/v1)
│       └── endpoints/
│           └── products.py        # Product CRUD HTTP endpoints
├── core/
│   ├── config.py                  # Pydantic Settings environment and JWT configuration
│   ├── database.py                # Async SQLAlchemy engine, pool, session factory, and lifecycle helpers
│   ├── dependencies.py            # Auth and role-based FastAPI dependencies
│   └── security.py                # JWT access token creation and verification helpers
├── enums/
│   ├── __init__.py
│   └── marketplace.py             # Domain enums (UserRole, ListingType, ProductStatus, etc.)
├── models/
│   ├── __init__.py                # Registers all models for SQLModel.metadata
│   ├── base.py                    # Shared UTC timestamp helper
│   ├── user.py                    # User model
│   ├── category.py                # Category model
│   ├── product.py                 # Product model with pricing/stock DB constraints
│   ├── product_image.py           # ProductImage model with single-primary-image constraint
│   ├── product_embedding.py       # ProductEmbedding model with pgvector column & HNSW index
│   └── ingestion_job.py           # IngestionJob queue model for async worker processing
├── repositories/
│   ├── __init__.py
│   └── product_repository.py      # Async SQLModel queries and transactional persistence
├── schemas/
│   ├── __init__.py
│   └── product.py                 # Pydantic v2 request/response schemas and pricing validation
└── services/
    ├── __init__.py
    └── product_service.py         # Product business logic and ownership/visibility rules

alembic/
├── env.py                         # Async Alembic environment bound to SQLModel.metadata
├── script.py.mako                 # Migration template
└── versions/                      # Database migration revisions

tests/
├── test_database_smoke.py         # Database connectivity, constraint, and vector smoke tests
└── test_products_api.py           # Product CRUD API, validation, auth, and visibility tests
```

## Prerequisites

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- PostgreSQL 16+ with the `pgvector` extension available

## Setup Commands

1. **Install dependencies with `uv`:**

   ```bash
   uv sync
   ```

2. **Create your `.env` file from `.env.example`:**

   ```bash
   cp .env.example .env
   ```

   Update `DATABASE_URL` and settings in `.env` as needed:

   - `APP_NAME`: Application title
   - `DATABASE_URL`: Async PostgreSQL connection string (`postgresql+asyncpg://...`)
   - `ENVIRONMENT`: `development`, `staging`, `production`, or `test`
   - `DEBUG`: `true` or `false`
   - `EMBEDDING_DIMENSIONS`: Vector dimension size (for example, `1536`)
   - `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET`: Cloudinary credentials for `product_images` upload/delete
   - `CLOUDINARY_UPLOAD_FOLDER`: Cloudinary folder prefix (default `marketplace/products`)

3. **Create the PostgreSQL database** (if it does not exist yet):

   ```bash
   createdb marketplace_db
   ```

4. **Apply Alembic migrations** (enables `pgvector` and creates all tables, constraints, and indexes):

   ```bash
   uv run alembic upgrade head
   ```

5. **Verify migrations and schema:**

   ```bash
   uv run alembic check
   uv run pytest -v
   ```

6. **Run the FastAPI application:**

   ```bash
   uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

