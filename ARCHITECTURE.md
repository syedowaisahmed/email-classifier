# shah-cli — Architecture Diagram

## Full System Data Flow

```mermaid
flowchart TD
    %% External Sources
    OUTLOOK[("Outlook / Microsoft 365")]

    %% CLI Entry Points
    subgraph CLI ["CLI Layer (Typer)"]
        CMD_SYNC["shah-cli sync --days N"]
        CMD_CLASSIFY["shah-cli classify"]
        CMD_REPORT["shah-cli report"]
        CMD_ACTIONABLE["shah-cli actionable"]
        CMD_INVITES["shah-cli invites"]
        CMD_FIND["shah-cli find &lt;query&gt;"]
        CMD_SUMMARY["shah-cli summary"]
    end

    %% Connectors
    subgraph CONNECTORS ["connectors/"]
        GRAPH_API["Graph API Fetcher\n(httpx + asyncio)\nauth via MSAL"]
    end

    %% Storage
    subgraph STORAGE ["storage/"]
        SQLITE[("SQLite DB\n(SQLModel)")]
        VECTORS[("Vector Store\n(embeddings blob)")]
    end

    %% Models
    subgraph MODELS ["models/"]
        EMAIL_MODEL["Email\n(id, sender, subject,\n body, received_at)"]
        CLASS_MODEL["EmailClassification\n(category, importance,\n summary, actions, urls)"]
    end

    %% Classifiers
    subgraph CLASSIFIERS ["classifiers/"]
        HTML_CLEAN["HTML Cleaner\n(BeautifulSoup)"]
        RULE_ENGINE["Rule Engine\n(keyword matching)"]
        OLLAMA_CLASSIFIER["Ollama Classifier\n(qwen3:8b / llama3.1:8b)\nlocalhost:11434"]
        PYDANTIC_VAL["Pydantic Validator\n(JSON → EmailClassification)"]
    end

    %% Extractors
    subgraph EXTRACTORS ["extractors/"]
        URL_EXTRACTOR["URL Extractor\n(regex)"]
        ACTION_EXTRACTOR["Action Extractor\n(regex + Ollama)\nTeams, Jira, Confluence,\nMeeting links, Tickets/PRs"]
        EMBED_GEN["Embedding Generator\n(nomic-embed-text\n/ mxbai-embed-large)"]
    end

    %% Workflows
    subgraph WORKFLOWS ["workflows/"]
        SYNC_FLOW["Sync Workflow\nFetch → Store"]
        CLASSIFY_FLOW["Classify Workflow\nClean → Extract → Rules\n→ Ollama → Persist"]
        SEARCH_FLOW["Semantic Search\n(cosine similarity)"]
    end

    %% Ranking
    subgraph RANKING ["Ranking Engine"]
        SCORER["Scorer\nAction +25 | Meeting +20\nManager +30 | Deadline +20\nTicket +15 | Newsletter -20"]
        RANK_LABEL["Rank Labels\n80+ urgent | 60+ high\n40+ medium | &lt;40 low"]
    end

    %% Reports
    subgraph REPORTS ["reports/"]
        REPORT_GEN["Report Generator\n(Rich terminal UI)"]
    end

    %% Ollama (shared)
    OLLAMA[("Ollama\nlocalhost:11434")]

    %% ── Data Flow ──────────────────────────────────────

    %% sync pipeline
    CMD_SYNC --> SYNC_FLOW
    SYNC_FLOW --> GRAPH_API
    GRAPH_API -->|"OAuth2 / Graph API\nraw email JSON"| OUTLOOK
    OUTLOOK -->|"email payload"| GRAPH_API
    GRAPH_API -->|"Email model"| EMAIL_MODEL
    EMAIL_MODEL --> SQLITE

    %% classify pipeline
    CMD_CLASSIFY --> CLASSIFY_FLOW
    SQLITE -->|"unclassified emails"| CLASSIFY_FLOW
    CLASSIFY_FLOW --> HTML_CLEAN
    HTML_CLEAN -->|"clean text"| URL_EXTRACTOR
    HTML_CLEAN -->|"clean text"| RULE_ENGINE
    URL_EXTRACTOR -->|"extracted URLs"| ACTION_EXTRACTOR
    RULE_ENGINE -->|"rule-based category"| OLLAMA_CLASSIFIER
    ACTION_EXTRACTOR -->|"action items"| OLLAMA_CLASSIFIER
    OLLAMA_CLASSIFIER <-->|"prompt / JSON response"| OLLAMA
    OLLAMA_CLASSIFIER -->|"raw JSON"| PYDANTIC_VAL
    PYDANTIC_VAL -->|"EmailClassification"| CLASS_MODEL
    CLASS_MODEL --> SCORER
    SCORER --> RANK_LABEL
    RANK_LABEL -->|"ranked classification"| SQLITE

    %% embeddings (runs during classify)
    HTML_CLEAN -->|"clean text"| EMBED_GEN
    EMBED_GEN <-->|"embed request"| OLLAMA
    EMBED_GEN -->|"vector"| VECTORS

    %% report pipeline
    CMD_REPORT --> REPORT_GEN
    CMD_ACTIONABLE --> REPORT_GEN
    CMD_INVITES --> REPORT_GEN
    CMD_SUMMARY --> REPORT_GEN
    SQLITE -->|"classified + ranked emails"| REPORT_GEN
    REPORT_GEN -->|"Rich output"| TERMINAL["Terminal Output"]

    %% semantic search
    CMD_FIND --> SEARCH_FLOW
    SEARCH_FLOW --> EMBED_GEN
    VECTORS -->|"stored vectors"| SEARCH_FLOW
    SEARCH_FLOW -->|"top-k results"| REPORT_GEN
```

---

## Component Dependency Map

```mermaid
graph LR
    subgraph External
        MS365["Microsoft 365\n(Graph API)"]
        OLLAMA_SVC["Ollama Service\n:11434"]
    end

    subgraph Config ["config/"]
        SETTINGS["pydantic-settings\n.env / dotenv"]
    end

    subgraph Models ["models/"]
        M_EMAIL["Email"]
        M_CLASS["EmailClassification"]
    end

    subgraph Storage ["storage/"]
        DB["SQLite\n(SQLModel)"]
        VEC["Vector Store"]
    end

    subgraph Connectors ["connectors/"]
        GRAPH["GraphAPIFetcher"]
    end

    subgraph Classifiers ["classifiers/"]
        CLEANER["HTMLCleaner"]
        RULES["RuleEngine"]
        OLLAMA_C["OllamaClassifier"]
    end

    subgraph Extractors ["extractors/"]
        URLS["URLExtractor"]
        ACTIONS["ActionExtractor"]
        EMBEDS["EmbeddingGenerator"]
    end

    subgraph Workflows ["workflows/"]
        W_SYNC["SyncWorkflow"]
        W_CLASSIFY["ClassifyWorkflow"]
        W_SEARCH["SemanticSearch"]
    end

    subgraph Reports ["reports/"]
        REPORT["ReportGenerator"]
    end

    subgraph CLI ["cli/"]
        APP["Typer App"]
    end

    %% Config feeds everything
    SETTINGS --> GRAPH
    SETTINGS --> OLLAMA_C
    SETTINGS --> DB

    %% Models
    GRAPH --> M_EMAIL
    OLLAMA_C --> M_CLASS

    %% Storage
    M_EMAIL --> DB
    M_CLASS --> DB
    EMBEDS --> VEC

    %% External deps
    GRAPH <--> MS365
    OLLAMA_C <--> OLLAMA_SVC
    ACTIONS <--> OLLAMA_SVC
    EMBEDS <--> OLLAMA_SVC

    %% Workflow deps
    W_SYNC --> GRAPH
    W_SYNC --> DB
    W_CLASSIFY --> DB
    W_CLASSIFY --> CLEANER
    W_CLASSIFY --> RULES
    W_CLASSIFY --> URLS
    W_CLASSIFY --> ACTIONS
    W_CLASSIFY --> OLLAMA_C
    W_CLASSIFY --> EMBEDS
    W_SEARCH --> EMBEDS
    W_SEARCH --> VEC

    %% Report deps
    REPORT --> DB
    REPORT --> W_SEARCH

    %% CLI wires everything
    APP --> W_SYNC
    APP --> W_CLASSIFY
    APP --> REPORT
```

---

## CLI Commands → Pipeline Mapping

| Command | Workflow | Key Components |
|---|---|---|
| `sync --days N` | SyncWorkflow | GraphAPIFetcher → Email model → SQLite |
| `classify` | ClassifyWorkflow | HTMLCleaner → URLExtractor → RuleEngine → OllamaClassifier → RankingEngine → SQLite |
| `report` | ReportGenerator | SQLite → Rich output |
| `actionable` | ReportGenerator | SQLite (category=Actionable) → Rich output |
| `invites` | ReportGenerator | SQLite (category=Invitation) → Rich output |
| `find <query>` | SemanticSearch | EmbeddingGenerator → VectorStore (cosine sim) → ReportGenerator |
| `summary` | ReportGenerator | SQLite → aggregated Rich output |

---

## Technology Stack

| Layer | Library | Purpose |
|---|---|---|
| CLI | Typer | Command definitions, argument parsing |
| HTTP | httpx + asyncio | Async Graph API calls |
| Config | pydantic-settings + dotenv | Env vars, secrets |
| Models | Pydantic v2 | Email & classification schemas |
| DB | SQLite + SQLModel | Local persistent storage |
| HTML | BeautifulSoup4 | Strip HTML, signatures, tracking pixels |
| AI (LLM) | Ollama (qwen3:8b / llama3.1:8b) | Classification, summarization, action extraction |
| AI (Embed) | Ollama (nomic-embed-text) | Semantic embeddings |
| ML | scikit-learn | Cosine similarity for semantic search |
| Terminal UI | Rich | Styled tables, panels, progress bars |
