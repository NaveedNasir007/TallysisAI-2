from datetime import datetime
from typing import List, Optional

from bs4 import BeautifulSoup
from playwright.async_api import Page

from tallysis.core.base import BaseScraper
from tallysis.core.models import Article, ScrapingProfile


class BBCScraper(BaseScraper):

  def __init__(self, profiles: Optional[List[ScrapingProfile]] = None):
    super().__init__(profiles=profiles)
    self.base_url = "https://www.bbc.com"
    self.category_url = (
        "https://www.bbc.com/technology"  # BBC Tech/Innovation page
    )

  async def get_article_links(self, page: Page) -> List[str]:
    self.logger.info(f"{self.website_name}: Navigating to {self.category_url}")
    await page.goto(
        self.category_url, timeout=60000, wait_until="domcontentloaded"
    )

    # Wait a bit for dynamic content
    await page.wait_for_timeout(3000)

    content = await page.content()
    soup = BeautifulSoup(content, "html.parser")

    links = []
    for a in soup.find_all("a", href=True):
      href = a["href"]

      if "/article" in href or "/news/articles" in href:
        full_url = (
            href if href.startswith("http") else f"{self.base_url}{href}"
        )
        if full_url not in links:
          links.append(full_url)

    return links[:15]  # 15 for testing purposes

  async def scrape_article(self, page: Page, url: str) -> Optional[Article]:
    self.logger.info(f"{self.website_name}: Scraping article {url}")
    await page.goto(url, timeout=60000, wait_until="domcontentloaded")

    # Wait for article body
    try:
      await page.wait_for_selector("main", timeout=10000)
    except Exception:
      pass  # Try to extract anyway

    content = await page.content()
    soup = BeautifulSoup(content, "html.parser")

    # Title
    title_elem = soup.find("h1")
    title = title_elem.text.strip() if title_elem else ""

    if not title:
      return None

    # Author (BBC often hides this or uses generic 'BBC News')
    author_elem = soup.find(attrs={"data-testid": "byline-name"})
    author = author_elem.text.strip() if author_elem else "BBC News"

    # Date
    date_elem = soup.find("time")
    published_date = date_elem.get("datetime", "") if date_elem else ""
    if not published_date:
      published_date = datetime.utcnow().isoformat()

    # Content
    paragraphs = []
    # BBC uses various data components for text blocks
    for p in soup.find_all("p"):
      text = p.text.strip()
      if text and len(text) > 30:  # Filter out short UI text
        paragraphs.append(text)

    full_content = "\n\n".join(paragraphs)

    # Summary (first paragraph usually)
    summary = paragraphs[0] if paragraphs else ""

    # Reading time (approx: 200 words per minute)
    word_count = len(full_content.split())
    reading_time = f"{max(1, word_count // 200)} min read"

    # Image
    image_elem = soup.find("img")
    image = image_elem.get("src", "") if image_elem else ""

    return Article(
        website="BBC",
        category="Technology",
        title=title,
        url=url,
        author=author,
        published_date=published_date,
        reading_time=reading_time,
        summary=summary,
        content=full_content,
        tags=["technology", "innovation"],
        image=image,
    )