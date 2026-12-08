# Auth Flow (HttpOnly Refresh Cookie + Access Token) & User API Integration Guide

Base URL: `http://localhost:8000/api/v1` (Swagger UI available at `/docs`).

---

## 1. Authentication & Refresh Token Architecture

- **Access Token (`access_token`)**: Short-lived JWT (`ACCESS_TOKEN_EXPIRE_MINUTES`, default `60` minutes) returned in the JSON response body and sent by the frontend in `Authorization: Bearer <access_token>`.
- **Refresh Token (`refresh_token`)**: Longer-lived JWT (`REFRESH_TOKEN_EXPIRE_DAYS`, default `7` days) set automatically in an **`HttpOnly` cookie** (`refresh_token`, `Path=/api/v1/auth`, `SameSite=Lax`, `Secure=true` in production). It is never exposed in JSON responses.
- **Rotation**: Calling `POST /api/v1/auth/refresh` with `credentials: "include"` reads the `refresh_token` cookie, rotates it via `Set-Cookie`, and returns a fresh `access_token` in JSON.
- **Logout**: `POST /api/v1/auth/logout` clears the `refresh_token` cookie.
- **CORS**: `allow_credentials=true` is enabled for configured `CORS_ORIGINS` (e.g. `http://localhost:3000`, `http://localhost:5173`), so always pass `credentials: "include"` on `fetch()` calls.

```mermaid
sequenceDiagram
    participant Client
    participant API as FastAPI Backend
    Client->>API: POST /api/v1/auth/login (email or userId + password, credentials: include)
    API-->>Client: 200 { access_token, token_type, expires_in } + Set-Cookie: refresh_token (HttpOnly)
    Client->>API: GET /api/v1/users/me (Bearer access_token)
    API-->>Client: 200 UserResponse
    Note over Client,API: Access token expires
    Client->>API: GET /api/v1/users/me (expired access_token)
    API-->>Client: 401 Unauthorized
    Client->>API: POST /api/v1/auth/refresh (credentials: include, sends refresh_token cookie)
    API-->>Client: 200 { new access_token, expires_in } + rotated Set-Cookie: refresh_token
    Client->>API: Retry GET /api/v1/users/me (new access_token)
    API-->>Client: 200 UserResponse
```

---

## 2. Auth Endpoints

### 2.1 Register (Buyer Sign-Up)

`POST /api/v1/auth/register`

Creates a new `BUYER` account, sets the `refresh_token` `HttpOnly` cookie, and returns `access_token` + `user`.

**Request Body:**
```json
{
  "name": "Rahul Sharma",
  "email": "rahul@example.com",
  "password": "StrongPassword!123"
}
```

**Response (`201 Created` + `Set-Cookie: refresh_token=...; HttpOnly`):**
```json
{
  "access_token": "<jwt-access-token>",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": {
    "id": "29d680a9-944b-4344-ac17-b787a1c95d8e",
    "name": "Rahul Sharma",
    "email": "rahul@example.com",
    "role": "BUYER",
    "is_active": true,
    "created_at": "2026-12-07T15:30:00Z",
    "updated_at": "2026-12-07T15:30:00Z"
  }
}
```

---

### 2.2 Login (`email` or `user_id`/`userId` + `password`)

`POST /api/v1/auth/login`

**Request Body (Email + Password):**
```json
{
  "email": "vaibhav1262002@gmail.com",
  "password": "Vaibhav@123"
}
```

**Response (`200 OK` + `Set-Cookie: refresh_token=...; HttpOnly`):**
```json
{
  "access_token": "<jwt-access-token>",
  "token_type": "bearer",
  "expires_in": 3600
}
```

---

### 2.3 Refresh Access Token (Cookie)

`POST /api/v1/auth/refresh`

No request body is needed — send with `credentials: "include"` so the browser attaches the `refresh_token` `HttpOnly` cookie. Rotates the cookie and returns a new `access_token`.

**Response (`200 OK` + rotated `Set-Cookie: refresh_token=...; HttpOnly`):**
```json
{
  "access_token": "<new-jwt-access-token>",
  "token_type": "bearer",
  "expires_in": 3600
}
```

---

### 2.4 Logout

`POST /api/v1/auth/logout`

Clears the `refresh_token` `HttpOnly` cookie.

---

### 2.5 Forgot Password & Reset Password

- `POST /api/v1/auth/forgot-password` — Body: `{"email": "..."}` → sends `{request_origin}/reset/{token}` via SMTP.
- `POST /api/v1/auth/reset/{token}` — Body: `{"new_password": "..."}` → resets password using the one-time token from the link.

---

### 2.6 Get Current Auth User

`GET /api/v1/auth/me`

- **Header:** `Authorization: Bearer <access_token>`
- **Response (`200 OK`):** `UserResponse` object.

---

## 3. User Endpoints

- `GET /api/v1/users/me` — Get current user's profile.
- `PATCH /api/v1/users/me` — Update current user's `name` and/or `password`.
- `GET /api/v1/users` — `SUPER_ADMIN` only paginated user list (`page`, `page_size`, `search`, `role`, `is_active`).
- `GET /api/v1/users/{user_id}` — Self or `SUPER_ADMIN`.
- `PATCH /api/v1/users/{user_id}` — `SUPER_ADMIN` only update of `name`, `role` (`BUYER` | `SELLER` | `SUPER_ADMIN`), `is_active`.

---

## 4. Frontend Integration Example (TypeScript)

```ts
const API_BASE = "http://localhost:8000/api/v1";

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
}

// Keep access_token in memory (refresh_token is stored securely in HttpOnly cookie).
let accessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;

  refreshPromise = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        accessToken = null;
        return null;
      }
      const data: TokenResponse = await res.json();
      accessToken = data.access_token;
      return data.access_token;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

export async function apiFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(init.headers);
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  let response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (response.status === 401) {
    const newAccessToken = await refreshAccessToken();
    if (newAccessToken) {
      headers.set("Authorization", `Bearer ${newAccessToken}`);
      response = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers,
        credentials: "include",
      });
    }
  }

  return response;
}
```

