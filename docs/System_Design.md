# Tallysis AI Automation Framework - System Design Document

## 1. Overview
The **Tallysis AI Automation Framework** is a production-grade content scraping and AI-processing engine. It is designed to extract intelligence from top technology, startup, and cryptocurrency publications, structure the raw text, process it via an AI pipeline (using Gemini) to align with a specific authoritative brand narrative, and store the output for subsequent multi-channel publishing.

## 2. Architecture & Tech Stack

### 2.1 Technology Stack
- **Language**: Python 3.13
- **Browser Automation / Scraping**: Camoufox (primary, stealth), Playwright (fallback), BeautifulSoup (DOM parsing)
- **Database**: SQLite (via SQLAlchemy ORM)
- **AI Integration**: Google gen-ai connected
- **UI / Dashboard**: Streamlit
- **Environment**: python-dotenv

### 2.2 Core Modules (`tallysis/core/`)
- **`config.py`**: Centralized environment variable loading and brand guidelines.
- **`models.py`**: Defines the strict `Article` Dataclass to enforce structural uniformity across diverse websites.
- **`logger.py`**: Implements standardized logging targeting both console and rotating file logs.
- **`storage.py`**: Manages SQLite connections and provides duplicate-detection capabilities based on canonical URLs. Additionally creates JSON backups of successful entries.
- **`browser.py`**: Implements the `BrowserManager` using a Singleton pattern. It dynamically handles the asynchronous context manager for Camoufox to bypass bot-detection algorithms on sites like TechCrunch.
- **`ai.py`**: Connects to the Google Gemini, utilizing the `gemini flash 3.6` model to transform raw content into sophisticated summaries and social media variants.
- **`orchestrator.py`**: Ties together the discovery, scraping, database deduplication, AI processing, and reporting layers into a cohesive execution flow.

## 3. Scraper Plugin System (`tallysis/scrapers/`)
The system avoids monolithic scripts by utilizing an Object-Oriented Plugin architecture.

### 3.1 `BaseScraper` Abstract Class
All website integrations inherit from `BaseScraper`, which mandates the implementation of:
- `get_article_links(page: Page) -> List[str]`: Navigates to a specific category portal (e.g., /technology) and extracts newly published article URLs.
- `scrape_article(page: Page, url: str) -> Article`: Given a single URL, isolates the title, author, publish date, and full narrative content from the DOM.

### 3.2 Execution Flow
1. Navigates to Category Page.
2. Extracts up to N recent URLs.
3. Performs a deduplication check against the local SQLite database.
4. Navigates to new articles sequentially.
5. Emits a populated `Article` Dataclass.

## 4. AI Pipeline & Brand Alignment
The AI module operates asynchronously after new articles are stored. 
It queries the DB for articles missing the `ai_summary` field.

**Prompting Strategy**:
The system injects the predefined Tallysis *Brand Statement* and *Brand Personality* parameters into the AI's System Prompt. The LLM is instructed to return a strictly formatted JSON object containing:
1. A sophisticated 1-paragraph summary.
2. Two distinct social media post variants (LinkedIn/X style) reflecting an authoritative, institutional gravitas.

## 5. Storage & Deduplication
To prevent data contamination, duplication is handled via a composite identity check:
- **Identifier**: `canonical_url`
- **Fallback**: The combination of Website Name + Time/Date heuristics.
- **Implementation**: Handled at the SQLAlchemy ORM layer. A secondary JSON artifact is created for every database insert to provide local disk redundancy.

## 6. Automation & Scheduling
The framework exposes a `main.py` entry point designed for execution via Task Schedulers (e.g., Windows Task Scheduler or Cron). Execution reports mapping total discovered links, skips, and new AI-processed additions are automatically dumped to the `/output` folder following every automated run.
