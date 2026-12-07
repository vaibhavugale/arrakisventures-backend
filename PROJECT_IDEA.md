**Full-Stack Take-Home: Catalogue + Bidding Marketplace with AI**



**Overview**



Build a working catalogue-style e-commerce web app where some items sell at a fixed price and others sell by auction, with at least two real AI features. You have 48 hours; expected effort is 14–16 hours.



We want a working, well-reasoned slice, not a long feature list. A smaller app that runs first time and handles bids correctly beats a bigger one that breaks.



What we are assessing:

- Full-stack fundamentals: data model, API, frontend, auth
- Correctness under concurrency: two people bidding at the same moment
- Practical AI integration that actually helps a buyer or seller
- Code quality, trade-off judgment, and how clearly you explain your choices

**Core features**



Everything in this section is required unless marked optional.



**Catalogue**

- Product grid with keyword search, category filter, and sort (price, newest, ending soon)
- Product page: images, description, specs, and either the price or the current highest bid
- Each product has a listing type: Fixed price, Auction, or Auction with a Buy-Now price
- Seed at least 30 products across 4 or more categories

**Users and roles**

- Sign up and log in (email + password or magic link)
- Two roles: Buyer and Admin/Seller
- Admin can create and edit products and set: listing type, start and end time, starting price, reserve price, minimum bid increment

**Bidding**

- A new bid must be at least current highest bid + minimum increment; reject anything else with a clear message
- Other users viewing the item see a new highest bid within 2 seconds, without refreshing
- Countdown timer on the item; the server closes the auction at end time, not the browser
- Anti-sniping: a bid in the last 2 minutes extends the end time by 2 minutes
- Bid history on the item page, with bidder names masked (e.g. "R\*\*\*h")
- On close: highest bid wins if the reserve is met; otherwise no sale. The winner sees the item under "My wins" with a Pay Now button
- Two bids of the same amount arriving at the same moment must not both be accepted. Show how you prevent it
- Optional: proxy bidding (buyer sets a maximum; the system bids for them in increments)

**Cart and checkout**

- Cart for fixed-price items and Buy-Now purchases
- Checkout with a mocked payment step (no real gateway)
- Order history for buyers
- Stock decreases on purchase; the app must not oversell

**AI features**



Build at least two of the features below, or propose your own of similar weight. Each must be visible in the UI and work live in your demo.

1. **Natural-language search.** "Red leather sofa under 50k" becomes structured filters plus a semantic match using embeddings.
2. **Seller listing assistant.** A product photo or a few bullet points produce a title, description, category and tags the seller can edit.
3. **Price and bid guidance.** Suggest a starting price to sellers, or tell a bidder whether the current bid looks low, fair or high against similar items. Must show its reasoning.
4. **Similar items.** Recommendations on the product page using embeddings.
5. **Shopping assistant chat.** Answers grounded in the catalogue (RAG). Must reference real product IDs and never invent items.
6. **Product Q&A or summary.** Answer buyer questions from the description and specs, or summarise long listings.

Rules for all AI features:

- Put the model behind a provider interface so it can be swapped by config, not code changes
- If the model is down or slow, the app still works (e.g. fall back to keyword search)
- Use structured output (JSON) where the result drives the UI, and validate it
- Never commit API keys; use an .env.example

**Bonus: local LLM**



Extra credit for running inference locally instead of a hosted API, using Ollama, llama.cpp, LM Studio, vLLM or similar. Any open model is fine (Llama, Qwen, Mistral, Gemma, Phi), plus a local embedding model.



More credit if you also:

- Ship it in Docker Compose so the model starts with the app
- Make the whole app run with no internet connection
- Report latency and quality for your local model against a hosted one, even briefly
- Get reliable structured output from a small model and explain how

**Tech requirements**



Choose your own stack. A typical fit is React/Next.js on the front, Node (Express/NestJS) or Python (FastAPI) on the back, and Postgres for data.

- Runs locally with one command (docker compose up or one documented script)
- A real database (Postgres, MySQL or SQLite), not in-memory arrays
- Real-time bid updates via WebSockets, SSE or polling; say why you chose it
- Clean, usable UI that works at mobile width; it does not need to be pretty
- Automated tests for the bidding rules at minimum: increment, closed auction, concurrent bids, anti-sniping
- AI coding tools are allowed, but you must be able to explain every part of your code in the review call

Out of scope: real payments, shipping, sending real emails (log them to the console), and production deployment (optional bonus).



**Deliverables**

1. **Git repo** (GitHub or GitLab) with real commit history, not one squashed commit.
2. **README** covering: setup steps, architecture in brief, data model, how you handle concurrent bids, which AI features and models you used, trade-offs, and what you would build with one more week.
3. **Seed script** creating the products, 3 test users (1 admin, 2 buyers), and at least 3 auctions ending within 10 minutes of seeding so we can test live.
4. **Screen recording, 5–8 minutes**: browse and search, two browser windows bidding against each other, an auction closing, a checkout, and each AI feature.
5. **Optional:** a hosted demo link.

**Evaluation**



**Bonus:** local LLM

| &#x20; |
| ------ |

up to 10

| &#x20; |
| ------ |

Local inference used for the AI features; more for offline, Docker, benchmarks

| &#x20; |
| ------ |

**Bonus:** proxy bidding

| &#x20; |
| ------ |

3

| &#x20; |
| ------ |

Works correctly against manual bids

| &#x20; |
| ------ |

**Bonus:** hosted demo

| &#x20; |
| ------ |

2

| &#x20; |
| ------ |

Live link that works

Automatic fail, regardless of score:

- The app does not run by following the README
- The same bid can be accepted twice, or a closed auction accepts bids
- API keys or secrets committed to the repo
- An "AI feature" that returns hard-coded output

**Timeline and submission**

- **Deadline:** 48 hours from when you receive this brief





Explain this assifnment with feature and real world example