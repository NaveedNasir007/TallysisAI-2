# Tallysis AI Automation Framework

A production-grade AI content scraping and automation framework. 
It scrapes top tech news sites, rewrites content using gemini flash 3.6 based on brand personality, and stores it for review or publication.

## Setup

1. **Install Python 3.13**
2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
3. **Install Playwright Browsers:**
   ```bash
   playwright install
   ```
4. **Environment Setup:**
   - Add your Gemini API Key in `.env` for AI.
   
## Running the System

### CLI / Headless Automation
To run the standard daily scraping job from terminal:
```bash
python main.py
```

### Dashboard
To view scraped articles, manage plugins, and trigger runs via UI:
```bash
streamlit run dashboard.py
```
