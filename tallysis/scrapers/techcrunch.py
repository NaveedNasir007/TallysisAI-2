from datetime import datetime
from typing import List, Optional

from bs4 import BeautifulSoup
from playwright.async_api import Page

from tallysis.core.base import BaseScraper
from tallysis.core.models import Article, ScrapingProfile


class TechCrunchScraper(BaseScraper):

  def __init__(self, profiles: Optional[List[ScrapingProfile]] = None):
    super().__init__(profiles=profiles)
    self.base_url = "https://techcrunch.com"
    self.category_url = "https://techcrunch.com/category/artificial-intelligence/"  # TechCrunch AI category

  async def get_article_links(self, page: Page) -> List[str]:
    self.logger.info(f"{self.website_name}: Navigating to {self.category_url}")

    # TechCrunch sometimes has anti-bot measures, we rely on Camoufox to bypass
    await page.goto(
        self.category_url, timeout=60000, wait_until="domcontentloaded"
    )
    await page.wait_for_timeout(3000)

    content = await page.content()
    soup = BeautifulSoup(content, "html.parser")

    links = []
    
    for a in soup.find_all("a", href=True):
      href = a["href"]
      if "techcrunch.com/20" in href or "techcrunch.com/article" in href:
        if href not in links:
          links.append(href)

    return links[:15] #15 for testing purposes

  async def scrape_article(self, page: Page, url: str) -> Optional[Article]:
    self.logger.info(f"{self.website_name}: Scraping article {url}")
    await page.goto(url, timeout=60000, wait_until="domcontentloaded")

    try:
      await page.wait_for_selector("article", timeout=10000)
    except Exception:
      pass

    content = await page.content()
    soup = BeautifulSoup(content, "html.parser")

    title_elem = soup.find("h1")
    title = title_elem.text.strip() if title_elem else ""
    if not title:
      return None

    author_elem = soup.find(class_="article__byline")
    author = author_elem.text.strip() if author_elem else "TechCrunch"

    date_elem = soup.find("time")
    published_date = (
        date_elem.get("datetime", "")
        if date_elem
        else datetime.utcnow().isoformat()
    )

    
    content_div = soup.find(class_="entry-content")
    if not content_div:
      # Fallback
      paragraphs = [
          p.text.strip()
          for p in soup.find_all("p")
          if len(p.text.strip()) > 30
      ]
    else:
      paragraphs = [
          p.text.strip()
          for p in content_div.find_all("p")
          if len(p.text.strip()) > 30
      ]

    full_content = "\n\n".join(paragraphs)
    summary = paragraphs[0] if paragraphs else ""

    word_count = len(full_content.split())
    reading_time = f"{max(1, word_count // 200)} min read"

    tags = ["startup", "technology", "ai"]

    image_elem = soup.find("img", class_="article__featured-image")
    image = image_elem.get("src", "") if image_elem else ""

    return Article(
        website="TechCrunch",
        category="Startups/Tech",
        title=title,
        url=url,
        author=author,
        published_date=published_date,
        reading_time=reading_time,
        summary=summary,
        content=full_content,
        tags=tags,
        image=image,
    )