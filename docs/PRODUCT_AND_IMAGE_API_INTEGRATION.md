# Product & Product Image API — Frontend Integration Guide

Base URL: `http://localhost:8000/api/v1` (Swagger UI at `/docs`).

> **Auth & Role Requirement:** Creating, updating, and deleting products or product images requires `Authorization: Bearer <access_token>` from a **`SELLER`** or **`SUPER_ADMIN`** user. Public/buyer users can only read `ACTIVE`, non-deleted products.
>
> See [AUTH_AND_USER_API_INTEGRATION.md](AUTH_AND_USER_API_INTEGRATION.md) for login, `apiFetch`, and automatic refresh-token retry handling.

---

## 1. Recommended Frontend Creation Flow (Upload First → Attach `image_ids`)

1. **Fetch categories** (`GET /api/v1/categories`) to populate the `category_id` select dropdown.
2. **Upload images as the user selects files** (`POST /api/v1/product-images/upload`) using `multipart/form-data` → uploads to Cloudinary and returns each `product_image` object with its `id` (`product_id: null`).
   - If the user removes a preview before submitting, delete it via `DELETE /api/v1/product-images/{image_id}`.
3. **Create the product** (`POST /api/v1/products`) passing `image_ids: [id1, id2, ...]` → attaches those uploaded `product_images` rows to the newly created `DRAFT` product in a single transaction.
4. **Publish when ready** (`PUT /api/v1/products/{product_id}`) with `{"status": "ACTIVE"}` (or keep it in `DRAFT`).

*(On edit, `PUT /api/v1/products/{product_id}` also accepts `image_ids: [...]` to keep existing IDs, attach newly uploaded IDs, and remove omitted IDs.)*

---

## 1A. Category Endpoints (for `category_id` Dropdowns & Admin)

### List Categories (Public)

`GET /api/v1/categories?page=1&page_size=50&search=`

**Response (`200 OK`):**
```json
{
  "items": [
    {
      "id": "11111111-1111-1111-1111-111111111111",
      "name": "Electronics",
      "slug": "electronics",
      "description": "Phones, laptops, and accessories",
      "created_at": "2026-12-07T16:30:00Z"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 50,
  "total_pages": 1
}
```

### Get Category By ID (Public)

`GET /api/v1/categories/{category_id}`

### Create / Update / Delete Category (`SUPER_ADMIN` Only)

- `POST /api/v1/categories` (`slug` is optional — auto-generated from `name` if omitted):
  ```json
  {
    "name": "Home Appliances",
    "description": "Kitchen and home electronics"
  }
  ```
- `PUT /api/v1/categories/{category_id}`: updates `name`, `slug`, and/or `description`.
- `DELETE /api/v1/categories/{category_id}`: deletes unused category (`409` if products still reference it).

---

## 2. Listing Types & Pricing Validation Rules

| `listing_type` | Required Fields (`> 0`) | Optional Fields (`> 0`) | Must Be Omitted / `null` |
|---|---|---|---|
| `FIXED_PRICE` | `price` | — | `starting_price`, `buy_now_price`, `min_bid_increment` |
| `AUCTION` | `starting_price`, `min_bid_increment` | — | `price`, `buy_now_price` |
| `AUCTION_WITH_BUY_NOW` | `starting_price`, `buy_now_price` (`> starting_price`), `min_bid_increment` | — | `price` |

Other validation rules:
- `title`: non-empty, max `200` chars.
- `description`: non-empty.
- `stock`: integer `>= 0`.
- `specifications`: valid JSON object (e.g. `{"brand": "Apple", "color": "Black"}`).
- `images`: at most **one** image can have `is_primary: true`.

---

## 3. Product Endpoints

### 3.1 Create Product

`POST /api/v1/products`

- **Auth:** `Bearer <access_token>` (`SELLER` or `SUPER_ADMIN`)
- **Note:** `seller_id` is taken from the JWT automatically (sending `seller_id` or `status` returns `422`). New products always start with `status: "DRAFT"` and `embedding_status: "PENDING"`.

**Example — `FIXED_PRICE`:**
```json
{
  "title": "Samsung Galaxy S25 Ultra",
  "description": "Flagship smartphone with titanium frame",
  "category_id": "11111111-1111-1111-1111-111111111111",
  "listing_type": "FIXED_PRICE",
  "price": "100000.00",
  "stock": 5,
  "specifications": {
    "storage": "512GB",
    "color": "Titanium Black"
  },
  "image_ids": [
    "22222222-2222-2222-2222-222222222222",
    "33333333-3333-3333-3333-333333333333"
  ]
}
```

**Example — `AUCTION_WITH_BUY_NOW`:**
```json
{
  "title": "Vintage Mechanical Watch",
  "description": "1970s Swiss automatic chronograph",
  "category_id": "11111111-1111-1111-1111-111111111111",
  "listing_type": "AUCTION_WITH_BUY_NOW",
  "starting_price": "250.00",
  "buy_now_price": "650.00",
  "min_bid_increment": "15.00",
  "stock": 1,
  "specifications": {
    "movement": "Automatic",
    "year": 1974
  },
  "images": []
}
```

**Response (`201 Created`):**
```json
{
  "id": "uuid",
  "seller_id": "uuid",
  "category_id": "uuid",
  "title": "Samsung Galaxy S25 Ultra",
  "description": "Flagship smartphone with titanium frame",
  "listing_type": "FIXED_PRICE",
  "price": "100000.00",
  "starting_price": null,
  "buy_now_price": null,
  "min_bid_increment": null,
  "stock": 5,
  "specifications": {
    "storage": "512GB",
    "color": "Titanium Black"
  },
  "status": "DRAFT",
  "embedding_status": "PENDING",
  "embedding_version": 1,
  "embedding_updated_at": null,
  "is_deleted": false,
  "images": [],
  "created_at": "2026-12-07T16:30:00Z",
  "updated_at": "2026-12-07T16:30:00Z"
}
```

**Errors:** `401` (unauthenticated), `403` (buyer), `404` (category not found), `422` (validation error).

---

### 3.2 Update Product (Details, Pricing, Status, Category, Images)

`PUT /api/v1/products/{product_id}`

- **Auth:** `Bearer <access_token>` (Product owner `SELLER` or `SUPER_ADMIN`)
- Supports sending only the fields you want to change (or all editable fields).
- **Immutable fields** (`id`, `seller_id`, `created_at`, `embedding_status`, `embedding_version`, `is_deleted`) are rejected with `422`.
- When switching `listing_type`, supply the required pricing fields for the new listing type (incompatible pricing fields from the previous type are cleared automatically unless explicitly passed).

**Example — Update fields & publish (`DRAFT` → `ACTIVE`):**
```json
{
  "title": "Samsung Galaxy S25 Ultra (512GB)",
  "price": "95000.00",
  "stock": 4,
  "status": "ACTIVE",
  "specifications": {
    "storage": "512GB",
    "color": "Titanium Black",
    "warranty": "1 Year"
  }
}
```

**Example — Sync image URLs/order inside `PUT /api/v1/products/{product_id}`:**
- Existing images included **with `id`** are updated.
- Items **without `id`** are added.
- Existing images **omitted** from `images` are removed.
```json
{
  "images": [
    {
      "id": "existing-image-uuid",
      "image_url": "https://res.cloudinary.com/.../front.jpg",
      "display_order": 0,
      "is_primary": true
    },
    {
      "image_url": "https://res.cloudinary.com/.../side.jpg",
      "display_order": 1,
      "is_primary": false
    }
  ]
}
```

**Response (`200 OK`):** Updated `ProductResponse`.

**Errors:** `401`, `403` (not owner/admin), `404` (product or category not found), `422`.

---

### 3.3 List Products (Search, Filter, Sort, Pagination)

`GET /api/v1/products?page=1&page_size=20&search=&category_id=&listing_type=&status=&sort_by=newest`

- **Query Params:**
  - `page` (`>= 1`, default `1`)
  - `page_size` (`1..100`, default `20`)
  - `search` (keyword across `title` and `description`)
  - `category_id` (UUID)
  - `listing_type` (`FIXED_PRICE` | `AUCTION` | `AUCTION_WITH_BUY_NOW`)
  - `status` (`DRAFT` | `ACTIVE` | `INACTIVE` — drafts/inactive only visible to the owning seller)
  - `sort_by` (`newest` | `price_asc` | `price_desc`)

---

### 3.4 Get Single Product

`GET /api/v1/products/{product_id}`

- Returns `ProductResponse` with ordered `images`.
- `ACTIVE` products are public; `DRAFT`/`INACTIVE` products are visible only to their owner.

---

### 3.5 Soft Delete Product

`DELETE /api/v1/products/{product_id}`

- **Auth:** `Bearer <access_token>` (Product owner `SELLER` or `SUPER_ADMIN`)
- Sets `is_deleted = true` without removing the DB row. Excluded from all list/get responses afterwards.

---

## 4. Product Image Endpoints (Cloudinary)

### 4.0 Standalone Image Upload & Delete (Before Creating Product)

- **Upload:** `POST /api/v1/product-images/upload` (`multipart/form-data`: `file`, `display_order`, `is_primary`) → returns `ProductImage` with `id` and `product_id: null`.
- **Delete staged/owned image:** `DELETE /api/v1/product-images/{image_id}` → deletes from DB and Cloudinary.

### 4.1 Upload Image Directly to Existing Product (`POST`)

`POST /api/v1/products/{product_id}/images`

- **Content-Type:** `multipart/form-data`
- **Form Fields:**
  - `file` (required): JPEG, PNG, WebP, GIF, or AVIF (max `10 MB`)
  - `display_order` (integer `>= 0`, default `0`)
  - `is_primary` (boolean, default `false` — if `true`, any previous primary image on this product is automatically unmarked)

**Response (`201 Created`):**
```json
{
  "id": "image-uuid",
  "product_id": "product-uuid",
  "image_url": "https://res.cloudinary.com/<cloud>/image/upload/.../image.png",
  "display_order": 0,
  "is_primary": true,
  "created_at": "2026-12-07T16:31:00Z"
}
```

### 4.2 List Images (`GET`)

`GET /api/v1/products/{product_id}/images`

Returns `ProductImageResponse[]` ordered by `display_order` ascending.

### 4.3 Replace Image File or Metadata (`PUT`)

`PUT /api/v1/products/{product_id}/images/{image_id}`

- **Content-Type:** `multipart/form-data`
- **Form Fields** (provide at least one):
  - `file` (optional replacement image file — uploads new asset to Cloudinary and deletes old asset)
  - `display_order` (optional integer `>= 0`)
  - `is_primary` (optional boolean)

### 4.4 Update Image Metadata Only (`PATCH`)

`PATCH /api/v1/products/{product_id}/images/{image_id}`

- **Content-Type:** `application/json`
```json
{
  "display_order": 0,
  "is_primary": true
}
```

### 4.5 Delete Image (`DELETE`)

`DELETE /api/v1/products/{product_id}/images/{image_id}`

Removes the `product_images` database record and deletes the asset from Cloudinary.

---

## 5. TypeScript Frontend Integration Helpers

```ts
import { apiFetch } from "./api"; // from AUTH_AND_USER_API_INTEGRATION.md

export type ListingType = "FIXED_PRICE" | "AUCTION" | "AUCTION_WITH_BUY_NOW";
export type ProductStatus = "DRAFT" | "ACTIVE" | "INACTIVE";

export interface ProductImage {
  id: string;
  product_id: string;
  image_url: string;
  display_order: number;
  is_primary: boolean;
  created_at: string;
}

export interface Product {
  id: string;
  seller_id: string;
  category_id: string;
  title: string;
  description: string;
  listing_type: ListingType;
  price: string | null;
  starting_price: string | null;
  buy_now_price: string | null;
  min_bid_increment: string | null;
  stock: number;
  specifications: Record<string, unknown>;
  status: ProductStatus;
  embedding_status: "PENDING" | "PROCESSING" | "COMPLETED" | "FAILED";
  embedding_version: number;
  is_deleted: boolean;
  images: ProductImage[];
  created_at: string;
  updated_at: string;
}

export interface CreateProductPayload {
  title: string;
  description: string;
  category_id: string;
  listing_type: ListingType;
  price?: string | number | null;
  starting_price?: string | number | null;
  buy_now_price?: string | number | null;
  min_bid_increment?: string | number | null;
  stock: number;
  specifications?: Record<string, unknown>;
  image_ids?: string[];
}

export async function uploadStagedProductImage(
  file: File,
  options: { displayOrder?: number; isPrimary?: boolean } = {},
): Promise<ProductImage> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("display_order", String(options.displayOrder ?? 0));
  formData.append("is_primary", String(options.isPrimary ?? false));

  const res = await apiFetch("/product-images/upload", {
    method: "POST",
    body: formData,
  });
  if (!res.ok) throw await res.json();
  return res.json();
}

export async function deleteStagedProductImage(imageId: string): Promise<void> {
  const res = await apiFetch(`/product-images/${imageId}`, {
    method: "DELETE",
  });
  if (!res.ok) throw await res.json();
}

export async function createProduct(payload: CreateProductPayload): Promise<Product> {
  const res = await apiFetch("/products", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw await res.json();
  return res.json();
}

export async function updateProduct(
  productId: string,
  payload: Partial<CreateProductPayload> & { status?: ProductStatus },
): Promise<Product> {
  const res = await apiFetch(`/products/${productId}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw await res.json();
  return res.json();
}

export async function uploadProductImage(
  productId: string,
  file: File,
  options: { displayOrder?: number; isPrimary?: boolean } = {},
): Promise<ProductImage> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("display_order", String(options.displayOrder ?? 0));
  formData.append("is_primary", String(options.isPrimary ?? false));

  // Do NOT set Content-Type manually; browser sets multipart boundary automatically.
  const res = await apiFetch(`/products/${productId}/images`, {
    method: "POST",
    body: formData,
  });
  if (!res.ok) throw await res.json();
  return res.json();
}

export async function updateProductImageMetadata(
  productId: string,
  imageId: string,
  payload: { display_order?: number; is_primary?: boolean },
): Promise<ProductImage> {
  const res = await apiFetch(`/products/${productId}/images/${imageId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw await res.json();
  return res.json();
}

export async function deleteProductImage(
  productId: string,
  imageId: string,
): Promise<void> {
  const res = await apiFetch(`/products/${productId}/images/${imageId}`, {
    method: "DELETE",
  });
  if (!res.ok) throw await res.json();
}
```

