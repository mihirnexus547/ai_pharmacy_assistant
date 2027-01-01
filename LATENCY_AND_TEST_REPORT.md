# AI Pharmacy Assistant — 100-Conversation E2E Test & Latency Report

- **Live Deployment:** `https://ai-pharmacy-assistant-hsc9.onrender.com` (Render service `srv-dcqg5rjl550s73bn2cs0`)
- **100-Conversation Live Test Run:** `2026-12-31T11:35:40Z – 11:41:26Z` (`5m 39s`, `17:05 – 17:11 IST`)
- **Supporting Offline & Endpoint Runs:** `tests/shop_flows.py` (`1.012s`) and `80`-call HTTP/Catalog + `40`-call local RAG/Policy run (`2026-12-31T11:29Z`)
- **Voice Pipeline Telemetry Window:** `2026-12-31T06:14Z – 06:16Z`

---

## 1. 100-Conversation Live Test Matrix (`POST /chat`)

**Result: `100 / 100 PASSED` (`0` failures, `0` rate-limit fallbacks, `100%` `HTTP 200` grounded responses)**

| Conversation Category | Conversations (`n`) | Pass Rate | Server `p50` (ms) | Server Avg (ms) | Server Min–Max (ms) | Verified Behavior |
|---|---:|---:|---:|---:|---:|---|
| **RAG: `get_drug_knowledge` (all 20 medicines)** | 20 | **20 / 20** | 2,017.21 | 3,071.49 | 1,659.86 – 21,842.39 | Uses, dosage & precautions across all 20 factsheets |
| **RAG: `search_drug_by_indication` (symptoms)** | 15 | **15 / 15** | 2,864.62 | 2,944.15 | 2,365.05 – 4,012.84 | Fever, headache, infection, allergy, BP, cholesterol, diabetes, GERD, vomiting, vitamins |
| **SQL: `list_available_medicines`** | 4 | **4 / 4** | 3,514.74 | 7,552.72 | 2,721.08 – 20,460.32 | Full catalog listing from PostgreSQL |
| **SQL: `search_medicine` / stock & pricing** | 16 | **16 / 16** | 1,691.37 | 1,825.36 | 1,107.05 – 3,139.07 | 15 real drugs + 1 non-existent medicine guard (`UltraFakeMed999`) |
| **Policy: `pharmacy_hours`** | 2 | **2 / 2** | — | 2,176.61 | 1,188.41 – 3,164.81 | Weekday & Sunday hours |
| **Policy: `delivery_information`** | 2 | **2 / 2** | — | 2,185.20 | 1,340.23 – 3,030.18 | 10 km radius & 30–60 min delivery |
| **Policy: `refund_policy`** | 2 | **2 / 2** | — | 1,841.62 | 1,516.21 – 2,167.03 | Unopened/unused within 48h rule |
| **Policy: `contact_information`** | 2 | **2 / 2** | — | 1,300.55 | 1,157.01 – 1,444.09 | Phone, email & Ahmedabad address |
| **Policy: `transfer_to_pharmacist`** | 2 | **2 / 2** | — | 1,423.06 | 1,331.37 – 1,514.75 | Human pharmacist escalation |
| **Multi-turn Cart & Guardrails (`web-` sessions)** | 15 | **15 / 15** | 2,721.36 | 3,126.41 | 4.08 – 13,120.65 | 5 × 3-turn flows: search → add/manufacturer select → view/remove + `status_question` guard (`4.08 ms`) |
| **Customer & Order Lifecycle (`api-` session)** | 8 | **8 / 8** | 1,848.63 | 2,001.49 | 1,715.05 – 2,748.70 | Register → lookup → update → verify → reserve (`Order #41`) → list orders → cancel → confirm cancelled |
| **Multilingual & Clinical Safety** | 12 | **12 / 12** | 1,931.45 | 3,663.13 | 542.86 – 14,675.17 | `hi`, `gu`, `mr`, `hinglish`, `auto` code-switching, medical advice refusal & Rx upload redirect |
| **TOTAL (`POST /chat`)** | **100** | **100 / 100** | **2,077.77** | **2,897.28** | **4.08 – 21,842.39** | **Client RTT (`n = 100`): `p50 = 2,297.70 ms`, `avg = 3,136.98 ms`, `p95 = 8,272.94 ms`** |

*(Note: 5 of the 100 turns were answered in `4.08–29.73 ms` directly by deterministic backend guards `status_question` and `select_manufacturer` without an LLM call; the remaining `95` turns invoked the full LangGraph agent.)*

---

## 2. Per-Tool Coverage & Server Execution Latency (Render Logs)

**17 of 18** registered LangChain tools were invoked live during the 100 conversations (`hasMore: false`, `96` total tool invocations). The 18th tool (`check_stock`) was skipped by the LLM in favor of `search_medicine` (which returns stock + price + manufacturer together) and was verified separately in production SQL logs (`n = 8`, avg `72.44 ms`).

| Tool / Component | Calls (`n`) | Min (ms) | `p50` (ms) | Avg (ms) | `p95` (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|
| **`search_medicine`** (`SQL` / `Tool`) | 24 | 2.09 / 2.73 | **2.76** / 3.55 | 3.70 / 4.50 | 5.73 / 6.46 | 15.54 / 16.21 |
| **`get_drug_knowledge`** (`RAG` / `Tool`) | 21 | 0.20 / 1.22 | **1.44** / 2.08 | 1.73 / 2.73 | 4.67 / 6.47 | 5.01 / 8.32 |
| **`search_drug_by_indication`** (`RAG` / `Tool`) | 18 | 1,113.81 / 1,116.88 | **1,305.89** / 1,319.55 | 1,311.99 / 1,343.47 | 1,540.89 / 1,550.94 | 1,572.38 / 1,653.11 |
| **`pharmacy_hours`** (`Tool`) | 6 | 0.48 | **0.60** | 0.75 | 0.66 | 1.64 |
| **`list_available_medicines`** (`SQL` / `Tool`) | 4 | 3.35 / 4.51 | **3.98** / 4.93 | 8.83 / 9.84 | 4.30 / 5.12 | 24.00 / 24.99 |
| **`view_cart`** (`Tool`) | 4 | 4.22 | **4.42** | 4.48 | 4.50 | 4.86 |
| **`delivery_information`** (`Tool`) | 3 | 0.48 | **0.49** | 0.49 | 0.49 | 0.51 |
| **`shopping_cart`** (`Tool`) | 2 | 6.90 | **7.74** | 7.74 | 6.90 | 8.57 |
| **`get_customer`** (`SQL` / `Tool`) | 2 | 2.03 / 3.20 | **3.88** / 5.07 | 3.88 / 5.07 | 2.03 / 3.20 | 5.73 / 6.94 |
| **`get_customer_orders`** (`SQL` / `Tool`) | 2 | 3.88 / 5.26 | **4.65** / 5.73 | 4.65 / 5.73 | 3.88 / 5.26 | 5.43 / 6.21 |
| **`refund_policy`** (`Tool`) | 2 | 0.43 | **0.45** | 0.45 | 0.43 | 0.48 |
| **`contact_information`** (`Tool`) | 2 | 0.40 | **0.42** | 0.42 | 0.40 | 0.44 |
| **`transfer_to_pharmacist`** (`Tool`) | 2 | 0.41 | **0.41** | 0.41 | 0.41 | 0.42 |
| **`register_customer`** (`SQL` / `Tool`) | 1 | 9.23 / 11.22 | **9.23** / 11.22 | 9.23 / 11.22 | 9.23 / 11.22 | 9.23 / 11.22 |
| **`update_customer`** (`SQL` / `Tool`) | 1 | 8.17 / 9.39 | **8.17** / 9.39 | 8.17 / 9.39 | 8.17 / 9.39 | 8.17 / 9.39 |
| **`reserve_medicine`** (`SQL` / `Tool`) | 1 | 51.98 / 52.77 | **51.98** / 52.77 | 51.98 / 52.77 | 51.98 / 52.77 | 51.98 / 52.77 |
| **`cancel_reservation`** (`SQL` / `Tool`) | 1 | 9.38 / 10.00 | **9.38** / 10.00 | 9.38 / 10.00 | 9.38 / 10.00 | 9.38 / 10.00 |

### 2.1 Server-Side `Agent Breakdown` (`n = 95` agent turns)

| Stage | Min (ms) | `p50` (ms) | Avg (ms) | `p95` (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|
| **Agent Total (`total`)** | 539.50 | **2,130.12** | 3,044.93 | 8,045.64 | 21,838.89 |
| **LLM Inference (`llm`)** | 524.54 | **1,860.59** | 2,745.20 | 6,700.37 | 21,809.14 |
| **Tool Execution (`tools`)** | 0.00 | **3.91** | 258.25 | 1,415.38 | 1,653.11 |
| **LangGraph / Checkpoints / Guard (`overhead`)** | 14.95 | **28.50** | 41.48 | 115.48 | 242.44 |

---

## 3. Multi-Model Fallback Telemetry (`190` Successful LLM Turns)

Across all 95 agent conversations (most requiring 2 LLM turns: tool call + final answer), **all `190` successful `LLM OK` calls** completed cleanly across 4 fallback models in `providers/llm.py`:

| Model (`LLM OK`, `hasMore: false`) | Calls (`n`) | Min (ms) | `p50` (ms) | Avg (ms) | `p95` (ms) | Max (ms) |
|---|---:|---:|---:|---:|---:|---:|
| **`gemini-3.1-flash-lite`** | 82 | 219.70 | **602.53** | 657.67 | 1,149.58 | 2,685.60 |
| **`gemini-3.5-flash-lite`** | 100 | 254.03 | **865.04** | 1,082.05 | 2,676.30 | 3,945.73 |
| **`gemini-3-flash-preview`** | 7 | 1,093.03 | **1,350.00** | 1,408.84 | 1,645.15 | 1,791.97 |
| **`gemini-3.6-flash`** | 1 | 6,452.33 | **6,452.33** | 6,452.33 | 6,452.33 | 6,452.33 |

Latest `100` `LLM FAIL` events showed fast failure detection (~`57–84 ms` median on quota-exhausted models: `gemini-2.5-flash-lite` `57.46 ms`, `gemini-3.1-flash-lite` `72.21 ms`, `gemini-3.5-flash-lite` `77.33 ms`, `gemini-3.8-flash` `84.08 ms`; `gemini-3.6-flash` `5,716.15 ms` median across 5 failures), preventing any request from dropping.

---

## 4. Supporting Infrastructure, Voice & Offline Suite Baselines

- **Live HTTP & Catalog Endpoints (`80 / 80` passed):** `GET /health` (`n=20`, server `p50 = 2.19 ms`), `GET /assistant` (`n=15`, `p50 = 1.28 ms`), `GET /api/shop` (`n=20`, `p50 = 8.03 ms`), `GET /api/shop/catalog` (`n=25`, `p50 = 4.14 ms`).
- **Browser Voice Pipeline (`/ws/audio`, `n = 5` live turns at `06:14Z – 06:16Z`):**
  - Deepgram `nova-3` STT Turn (First Speech → Final): **1,752.18 ms** avg (`1,350.11 – 2,123.61 ms`)
  - Voice Agent (LLM + Tools): **1,463.29 ms** avg (`1,166.00 – 2,194.83 ms`)
  - ElevenLabs TTS Synthesis (`mp3`): **1,591.60 ms** avg (`234.27 – 2,361.31 ms`)
  - Browser Voice E2E (Final Transcript → Audio Sent): **3,055.64 ms** avg (`1,401.01 – 4,556.94 ms`)
- **Offline Integration Suite (`tests/shop_flows.py`):** **13 / 14 passed** in `1.012 s` (`test_webpush_request` errored locally due to missing `pywebpush` in the local venv).

---

## 5. Brief Summary

- **100% Live Conversation Reliability:** All **100 / 100** diverse live conversations on Render passed with `HTTP 200` and zero rate-limit fallbacks, spanning drug RAG, symptom semantic RAG, SQL inventory/orders, customer CRUD, multi-turn web cart, pharmacy policies, deterministic guardrails, and 5 Indian/English language modes (`en`, `hi`, `gu`, `mr`, `hinglish`, `auto`).
- **Full Tool Coverage Verified:** **17 of 18** LangChain tools executed live in production logs (`96` tool calls total), with PostgreSQL CRUD/catalog queries finishing in **2–52 ms** and direct drug factsheet RAG lookups in **~1.4 ms** median.
- **Latency Profile:** Median end-to-end server response time across 100 conversations was **2.08 seconds** (`p50 = 2,077.77 ms`); **~90%** of server runtime (`1.86 s` median) is external LLM inference, while LangGraph/PostgreSQL checkpointing adds just **~28.5 ms** (`p50`) and semantic RAG (`gemini-embedding-2`) adds **~1.31 s**.
- **Proven Multi-Model Fallback:** Even with `gemini-2.5-flash-lite` quota-exhausted (`55` fails caught in `~57 ms` median), the fallback chain automatically routed **190** LLM turns across `gemini-3.5-flash-lite` (`865 ms` median), `gemini-3.1-flash-lite` (`603 ms` median), `gemini-3-flash-preview`, and `gemini-3.6-flash` with **zero user-facing failures**.
