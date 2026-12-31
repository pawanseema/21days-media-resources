# Video & Resource Search System — Design Document

## Table of Contents

1. [System Overview](#system-overview)
2. [Repository Layout](#repository-layout)
3. [Architecture](#architecture)
4. [Major Components](#major-components)
5. [Data Flow](#data-flow)
6. [Storage Layer](#storage-layer)
7. [Search Pipeline](#search-pipeline)
8. [API Layer](#api-layer)
9. [Frontend](#frontend)
10. [Key Algorithms](#key-algorithms)
11. [Dependencies](#dependencies)
12. [Configuration](#configuration)
13. [Performance & Error Handling](#performance--error-handling)
14. [Future Enhancements](#future-enhancements)

---

## System Overview

This project is a **Sahaja Yoga–oriented discovery stack** that:

- **Ingests** YouTube playlist videos: cleans descriptions, extracts video-level and timestamp-level content, embeds with OpenAI, and stores vectors in **ChromaDB**.
- **Searches** those sections with **semantic retrieval + LLM reranking** (OpenAI), exposed via a **Flask** API and a 4-tab **HTML** UI.
- **Ingests and searches** separate **handout/resource** documents in a **second ChromaDB collection**, with REST endpoints and dedicated UI pages.

### Key Features

- Playlist-driven video ingestion with configurable batch size and sort order
- Livestream-aware eligibility (completed broadcasts only, with a post-end cooldown)
- Video-level and per-timestamp embeddings and metadata
- Resource (PDF/handout) ingestion with duplicate URL checks
- Hybrid-style search: dual-query embeddings + keyword overlap on results + LLM rerank
- CLI utilities to browse Chroma and delete all entries for a given `video_id`
- On-demand single video re-ingest by `video_id` (API + CLI)

---

## Repository Layout

```
21days-media-resources/
├── api/
│   ├── flask_api_server.py    # HTTP API + static UI routes
│   ├── live_sessions.py
│   ├── year_recordings.py
│   ├── wisdom_topics.py       # GET /api/wisdom/topics
│   ├── sycenters_client.py    # SY Centers HTTP client (secrets server-side)
│   ├── sycenters_backend.py   # SY Centers /cache snapshot (default catalog)
│   ├── sahaja_atlas_client.py # Sahaja Atlas HTTP client (secrets server-side)
│   ├── sahaja_atlas_backend.py# Atlas GeoJSON snapshot (opt-in catalog)
│   ├── centers_backend.py     # CENTERS_BACKEND switch (sycenters | sahaja_atlas)
│   ├── geocode.py             # Nominatim city → lat/lng (city search)
│   └── centers.py             # Nearby / city search over the active catalog
├── config/
│   ├── live_sessions.json
│   ├── year_playlists.json
│   └── wisdom_topics.json     # Shared Wisdom tab content

├── resources/
│   ├── video_processing.py    # YouTube → Chroma (videos)
│   ├── browse_videos.py       # CLI: browse / stats / delete-video
│   ├── resource_ingestion.py  # Chroma (handouts)
│   └── browse_resources.py    # CLI: browse resources collection
├── search/
│   ├── video_search.py        # Video semantic search + rerank
│   ├── resource_search.py     # Resource semantic search + rerank
│   ├── postprocess.py         # Fused scores, explanations, helpers
│   └── hybrid_search.py       # Optional / experimental
├── ui/
│   ├── app.html               # 4-tab app (Live, Explore, Recordings, Wisdom)
│   ├── css/ + js/             # Vanilla ES modules + shared styles
│   ├── search.html            # Redirects to /#/explore
│   ├── resource_form.html     # Add resource (admin)
│   ├── resource_update.html   # Update resource by ID (admin)
│   └── …                      # Static assets via /ui/…
├── config.py                  # Paths + API key loaders
├── requirements.txt
├── sahajyoga_recent5_audit.csv   # Written by video_processing (audit)
└── DESIGN.md
```

**Secrets (local only, not committed):** `api_key.txt`, `openai_api_key.txt` — see `.gitignore`.

---

## Architecture

```
┌─────────────────┐
│  YouTube API    │
└────────┬────────┘
         │
         ▼
┌─────────────────────────────────────┐
│  Video processing                    │
│  resources/video_processing.py       │
│  - Playlist resolve by title         │
│  - Livestream / publish gating       │
│  - clean_description, timestamps     │
│  - OpenAI embeddings                 │
└────────┬────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────┐
│  ChromaDB (PersistentClient)         │
│  resources/chroma_free_store/         │
│  • sahajayoga_21_days_videos         │
│  • sahajayoga_resources              │
└────────┬────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────┐
│  Search                              │
│  search/video_search.py              │
│  search/resource_search.py           │
│  - Query enrichment (OpenAI)         │
│  - Vector query                      │
│  - LLM rerank                        │
└────────┬────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────┐
│  Flask API                           │
│  api/flask_api_server.py (port 5005)│
└────────┬────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────┐
│  ui/app.html + css/ + js/            │
└─────────────────────────────────────┘
```

---

## Major Components

### 1. Video ingestion (`resources/video_processing.py`)

**Purpose:** Pull videos from configured playlists, enrich text, embed, write Chroma + CSV audit.

**Configuration (in file):**

- `CHANNEL_ID` — YouTube channel whose playlists are listed
- `TARGET_PLAYLIST_TITLES` — exact playlist titles matched case-insensitively
- `MAX_RECENT_VIDEOS` — max videos considered **per playlist** after filtering/sort
- `PROCESS_OLDEST_FIRST` — if `True`, oldest eligible videos first; if `False`, newest first
- `OUTPUT_CSV` — audit filename (default under project root)

**Playlist resolution:** `get_playlist_id_from_title(title)` lists channel playlists and matches title.

**Eligibility / gating (`list_videos_in_playlist`):**

- Skips playlist items without `videoPublishedAt`
- For each candidate, calls `videos().list(part="snippet,liveStreamingDetails,contentDetails")`:
  - Skip if `snippet.liveBroadcastContent` is `live` or `upcoming`
  - If `liveStreamingDetails` exists, require `actualEndTime` and that end time is **at least 12 hours** before “now”
- Logs per-video skip reasons and a summary count (debug)

**Processing (`process_playlist`):**

- Skips a video if Chroma already has id `{video_id}_video`
- Uses `videos().list` snippet for description and canonical `publishedAt`
- `clean_description` → `extract_video_level_enrichment` → `parse_timestamps`
- `build_embedding_text` + OpenAI `text-embedding-3-large` → `collection.add`
- IDs: `{video_id}_video`, `{video_id}_{i}_ts`

**Single-video processing (`process_video_by_id`):**

- Process one explicit YouTube `video_id`
- Optional overwrite mode deletes existing Chroma rows for that `video_id` before re-adding
- Used by both Flask API and CLI:
  - API: `POST /api/videos/ingest`
  - CLI: `python3 resources/video_processing.py --video-id <id> [--overwrite]`

**Collection dimension:** On startup, may delete and recreate the collection if stored embeddings are incompatible with **3072** dimensions (legacy 384-dim collections).

---

### 2. Resource ingestion (`resources/resource_ingestion.py`)

**Purpose:** Ingest handouts into collection `sahajayoga_resources` (same Chroma directory as videos).

- Validates fields; enforces unique `download_url`
- IDs like `resource_001`, …
- OpenAI embeddings for resource text; metadata excludes raw embedding fields from Chroma metadata rules

**Browse CLI:** `resources/browse_resources.py` (stats, list, topic, get, clear).

---

### 3. Video search (`search/video_search.py`)

**Purpose:** End-user video section search.

**Pipeline (`search_video_sections`):**

1. `enrich_user_query_llm` — OpenAI `gpt-4o-mini` (falls back to original query if no client)
2. `dual_vector_retrieval(user_query, enriched)`:
   - vector query on original query (`INITIAL_VECTOR_CANDIDATES=60`)
   - vector query on enriched query (`INITIAL_VECTOR_CANDIDATES=60`)
   - merge with enriched-first dedupe (`merge_chroma_enriched_first`)
3. `rerank_with_llm(original_query, raw)`:
   - reranks a capped head (`LLM_RERANK_POOL_MAX=45`)
   - repairs partial/messy ID lists via `_repair_llm_ranked_ids`
   - appends tail in merge order strategy
4. `keyword_score` + `compute_confidence(distance, keyword_boost)` on reranked list
5. Return top `top_k` (default 3 from API)

**Also:** `conversational_search`, `streaming_search`, `search(..., explanations=True)` using `postprocess.fused_rank_score` / `explain_ranking` where applicable.

---

### 4. Resource search (`search/resource_search.py`)

Same pattern as video search: enrichment → vector search → LLM rerank → confidence; collection `sahajayoga_resources`.

---

### 5. Post-processing (`search/postprocess.py`)

- `fused_rank_score` — combines distance, keyword overlap, LLM rank position (used in `search()` / `streaming_search`, not the simple `search_video_sections` path)
- `explain_ranking`, `merge_adjacent_sections`, `convert_ts`, `to_ui_card`

---

### 6. Video Chroma CLI (`resources/browse_videos.py`)

Commands include: `stats`, `all`, `video <id>`, `playlist`, `type`, `summaries`, `timestamps`, `get`, `search`, `clear`, **`delete-video <video_id> [--dry-run] [--yes]`** (removes Chroma rows for that `video_id` and matching rows from `sahajyoga_recent5_audit.csv` when confirmed).

---

### 7. Flask API (`api/flask_api_server.py`)

- Serves UI from `ui/`; static files under `/ui/<filename>`
- Default bind: **port 5005** (`debug=True` in `__main__`)

---

## Data Flow

### Ingestion (video)

```
TARGET_PLAYLIST_TITLES
  → playlist ID
  → list + filter playlist items (publish time present)
  → per video: videos().list (live / ended / actualEndTime rules)
  → sort + cap (MAX_RECENT_VIDEOS, PROCESS_OLDEST_FIRST)
  → skip if {video_id}_video exists
  → clean_description → enrich → timestamps → embed → Chroma add
  → append rows to OUTPUT_CSV
```

Manual single video path:

```
video_id
  → process_video_by_id(video_id, overwrite?)
  → fetch snippet/description
  → clean + enrich + parse timestamps
  → embed + Chroma add
```

### Ingestion (resource)

```
POST /api/resources/ingest (or UI form)
  → validate → embed → Chroma add (sahajayoga_resources)
```

### Search (video)

```
POST /search { query, top_k? }
  → enrich (OpenAI)
  → dual vector search (original + enriched, 60 each)
  → enriched-first merge + dedupe (cap 60)
  → LLM rerank
  → confidence + top_k JSON
```

---

## Storage Layer

### Paths

- **Chroma persist directory:** `resources/chroma_free_store/` (from `config.get_chroma_dir()`)
- SQLite and index files live under that directory

### Collection: `sahajayoga_21_days_videos`

| Aspect | Detail |
|--------|--------|
| Embeddings | OpenAI `text-embedding-3-large` (**3072** dimensions) |
| Space | Cosine (metadata `hnsw:space: cosine` on create) |
| Document | `embedding_text` built in `build_embedding_text` |
| Video-level ID | `{video_id}_video` |
| Timestamp ID | `{video_id}_{index}_ts` |

**Metadata (typical):** `video_id`, `video_title`, `playlist_id`, `type`, `chakra`, `quote`, `hashtags`, `timestamp`, `section_title`, `section_summary`, `video_url`, `published_at`

### Collection: `sahajayoga_resources`

Handouts: `resource_id`, title, description, topic, tags (as string in metadata), `download_url`, `file_type`, timestamps, etc.

---

## Search Pipeline

### Practical stages (video)

1. **Semantic retrieval** — dual embedding queries (original + enriched), up to 60 each
2. **Merge & dedupe** — enriched-first merge to preserve enriched relevance while still adding original-only recall
3. **LLM rerank** — rerank capped head (45), repair incomplete ID arrays if returned by model
3. **Lexical boost** — `keyword_score` on original query vs document text; folded into `compute_confidence`

### `search()` / streaming variant

Uses **fused** scoring from `postprocess.py` (embedding + keyword + rank position weights).

---

## API Layer

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/` | Main UI (`app.html`, hash routes `#/live` … `#/wisdom`) |
| GET | `/ui/<path>` | Static assets under `ui/` (`css/`, `js/`, images) |
| POST | `/search` | Video section search |
| GET | `/health` | Health check |
| GET | `/api/live/sessions` | Current or next live session |
| GET | `/api/live/recent` | Latest completed livestream per channel (~72h) |
| GET | `/api/recordings` | Year playlist sliced into sessions (`?year=` optional; default newest year with a playlist id). Payload includes `years` for Recordings sub-tabs. |
| GET | `/api/wisdom/topics` | Shared Wisdom tab topics |
| GET | `/api/notices` | Active in-app banners from `config/notices.json` (time-windowed) |
| GET | `/api/centers/nearby` | SY Centers near `lat`/`lng` within `radiusKm` (default 50) |
| GET | `/api/centers/search` | Geocode city `q`, then SY Centers within `radiusKm` of that point (optional `lat`/`lng` bias) |
| GET | `/api/centers/<id>` | One center detail (proxied from SY Centers) |
| GET | `/api/videos/<video_id>/chapters` | Chroma chapters for one video |
| POST | `/api/recommendations/daily-meditation` | Today's Meditation clip (music section + practice duration) |
| POST | `/api/videos/ingest` | Ingest one video by `video_id` (optional overwrite) |
| POST | `/api/resources/ingest` | Create resource |
| POST | `/api/resources/search` | Search resources |
| GET | `/api/resources/<id>` | Get resource |
| PUT | `/api/resources/<id>` | Update resource |
| GET | `/resource-form`, `/resource_form.html` | Add resource UI |
| GET | `/resource-update`, `/resource_update.html` | Update resource UI |
| GET | `/resources`, `/resource-search`, … | Redirect to `/#/explore` |

**Errors:** 400 for bad JSON / validation; 409 duplicate `download_url`; 404 missing resource; 500 with message on unexpected failures.

---

## Frontend

- **`ui/app.html`** — Open-access 4-tab app matching mobile: **Live**, **Explore**, **Recordings**, **Wisdom**. Hash routes (`#/live`, `#/explore`, `#/recordings`, `#/wisdom`). Yellow title bar (dynamic subtitle) + **About 21-Day Course** link; desktop top nav under the title; mobile bottom nav. No login, no theme picker, no live reminders.
- **Explore** — Videos / Handouts segmented control, example chips, semantic search, related clips, YouTube modal with chapters (`GET /api/videos/<id>/chapters`).
- **Live / Recordings** — Same public APIs as the mobile app; in-page player; Zoom opens in a new tab.
- **Wisdom** — `GET /api/wisdom/topics` from `config/wisdom_topics.json` (shared with mobile).
- **`resource_form.html`**, **`resource_update.html`** — Admin ingest/update (writes-gated).
- **`search.html`** — Redirects to `/#/explore`.

Relative API URLs require the Flask server (not `file://`). Vanilla ES modules; no bundler.

---

## Key Algorithms

### Chakra detection

Keyword scoring over `CHAKRA_MAP` in `video_processing.py` (word-boundary matches).

### Timestamp parsing

Regex `(\d{1,2}:\d{2}(?::\d{2})?)\s+(.+)`; summary = lightweight sentence join of following lines until next timestamp.

### Description cleaning

Removes boilerplate block and lines with URLs, session/day noise, ALL-CAPS lines, etc. (see `clean_description`).

### Query enrichment & reranking

Implemented with OpenAI chat models and structured prompts in `video_search.py` / `resource_search.py` (not Ollama).

---

## Dependencies

| Package | Role |
|---------|------|
| `chromadb` | Vector store |
| `openai` | Embeddings + chat (enrichment, rerank) |
| `tenacity` | Retries on OpenAI calls |
| `flask` | API + static hosting |
| `google-api-python-client` | YouTube Data API v3 |
| `numpy` | Used by optional `hybrid_search.py` (with `faiss-cpu`) |
| `faiss-cpu`, `requests` | Optional extras in `requirements.txt` (hybrid search experiments, ingest smoke test) |

---

## Configuration

| Item | Source |
|------|--------|
| YouTube API key | `api_key.txt` (project root), `config.load_yt_api_key()` |
| OpenAI API key | `openai_api_key.txt`, `config.load_openai_api_key()` |
| Chroma directory | `config.get_chroma_dir()` → `resources/chroma_free_store` |
| Playlists / channel / batch / order | `resources/video_processing.py` constants |
| Flask port | `api/flask_api_server.py` → `5005` |
| Live sessions | `config/live_sessions.json` |
| Year playlists | `config/year_playlists.json` |
| Wisdom topics | `config/wisdom_topics.json` |
| In-app notices | `config/notices.json` |
| SY Centers cache | In-memory from `sycenters.org/api/cache`; TTL `CENTERS_CACHE_TTL_HOURS` (default 24) |
| Centers catalog | `CENTERS_BACKEND=sycenters` (default) or `sahaja_atlas`; optional `?source=` |
| Sahaja Atlas key | `SAHAJA_ATLAS_API_KEY` or gitignored `sahaja_atlas_app_key.txt` |
| City geocode | Nominatim (`GEOCODE_URL`, `GEOCODE_USER_AGENT`); in-memory TTL `GEOCODE_CACHE_TTL_HOURS` |

---

## Performance & Error Handling

- **Ingestion:** Sequential per video; OpenAI embedding calls are network-bound; debug skip logs add console noise only
- **Search:** Typically dominated by OpenAI round-trips (enrichment + rerank) plus two embedding calls (original + enriched)
- **Fallbacks:** Missing OpenAI client → skip enrichment / rerank where coded; Chroma errors surface to API as 500

---

## Future Enhancements

- Larger candidate pool and/or dual-query retrieval to improve recall on paraphrases
- Optional BM25 or keyword pre-filter merged with vector hits
- HTTP DELETE for video-by-id (CLI already exists)
- Caching for repeated queries
- Stricter secret handling and env-based config
- **“More like this” related segments** — see [docs/RECOMMEND_RELATED.md](./docs/RECOMMEND_RELATED.md) (feature-flagged design)

---

## Conclusion

The codebase centers on **OpenAI-powered embeddings and reranking** over **ChromaDB** with a clear split between **video sections** and **handout resources**, a **Flask** façade, and **HTML** clients. Ingestion is playlist-driven with explicit **livestream completion** rules and configurable **batch ordering**. This document reflects the implementation as of the last update to `DESIGN.md`.
