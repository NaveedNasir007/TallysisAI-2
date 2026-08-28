from datetime import datetime
import re
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.async_api import Page

from tallysis.core.base import BaseScraper
from tallysis.core.models import Article, ScrapingProfile, WebsiteConfig


class DynamicScraper(BaseScraper):

  def __init__(
      self,
      config: WebsiteConfig,
      profiles: Optional[List[ScrapingProfile]] = None,
  ):
    super().__init__(profiles=profiles)
    self.config = config
    self.website_name = config.name or "DynamicScraper"

  def _is_valid_article_url(self, url: str, target_url: str) -> bool:
    """Enforces same-domain constraint and filters out non-article utility routes."""
    parsed_url = urlparse(url)
    parsed_base = urlparse(self.config.base_url)

    # 1. STRICT DOMAIN LOCK: Reject external domains & external subdomains
    base_netloc = parsed_base.netloc.replace("www.", "")
    url_netloc = parsed_url.netloc.replace("www.", "")

    if url_netloc != base_netloc:
      return False

    # 2. Reject root and exact category hubs
    clean_target = target_url.split("?")[0].rstrip("/")
    clean_url = url.split("?")[0].rstrip("/")
    if clean_url == clean_target or clean_url == self.config.base_url.rstrip(
        "/"
    ):
      return False

    # 3. Path validation
    path_segments = [
        seg for seg in parsed_url.path.strip("/").split("/") if seg
    ]
    if len(path_segments) < 2:
      return False

    # 4. Reject corporate/utility routes
    ignored_patterns = [
        "/events",
        "/sitemap",
        "/advertise",
        "/careers",
        "/info-pages",
        "/graphics",
        "/commercial-disclosure",
        "/subscribe",
        "/privacy",
        "/terms",
        "/cookie",
        "/login",
        "/signup",
        "/search",
        "/newsletter",
        "/video",
        "/pictures",
        "/audio",
        "/author",
        "/tag",
        "/category",
        "/podcasts",
        "/live-coverage",
        "/differentiator",
    ]
    if any(p in parsed_url.path.lower() for p in ignored_patterns):
      return False

    return True

  async def get_article_links(self, page: Page) -> List[str]:
    target_url = self.config.category_url or self.config.base_url
    self.logger.info(f"{self.website_name}: Navigating to {target_url}")

    try:
      await page.goto(
          target_url, timeout=60000, wait_until="domcontentloaded"
      )
    except Exception as e:
      self.logger.warning(f"{self.website_name}: Navigation warning: {e}")

    selector = (
        self.config.link_selector.strip() if self.config.link_selector else ""
    )

    await page.wait_for_timeout(2500)
    try:
      await page.evaluate("window.scrollBy(0, 1000)")
      await page.wait_for_timeout(1500)
    except Exception:
      pass

    content = await page.content()
    soup = BeautifulSoup(content, "html.parser")

    raw_elements = []
    if selector:
      try:
        raw_elements = soup.select(selector)
      except Exception as err:
        self.logger.warning(
            f"{self.website_name}: Selector '{selector}' failed: {err}"
        )

    # Scoped fallback inside primary content blocks
    if not raw_elements:
      container = (
          soup.find("main")
          or soup.find("div", {"id": "main-content"})
          or soup.find("article")
          or soup
      )
      raw_elements = container.find_all("a", href=True)

    links = []
    for el in raw_elements:
      href = (
          el.get("href")
          if el.name == "a"
          else (el.find("a").get("href") if el.find("a") else None)
      )

      if not href or href.startswith("#") or href.startswith("javascript:"):
        continue

      full_url = urljoin(self.config.base_url, href).split("?")[0].rstrip("/")

      if full_url not in links and self._is_valid_article_url(
          full_url, target_url
      ):
        links.append(full_url)

    self.logger.info(
        f"{self.website_name}: Discovered {len(links)} valid editorial article"
        " links."
    )
    return links[:15]

  async def scrape_article(self, page: Page, url: str) -> Optional[Article]:
    self.logger.info(f"{self.website_name}: Scraping article {url}")

    try:
      await page.goto(url, timeout=60000, wait_until="domcontentloaded")
      await page.wait_for_timeout(1000)
    except Exception as e:
      self.logger.error(
          f"{self.website_name}: Failed to load article {url}: {e}"
      )
      return None

    content = await page.content()
    soup = BeautifulSoup(content, "html.parser")

    for tag in soup(
        ["script", "style", "nav", "footer", "header", "aside", "form"]
    ):
      tag.decompose()

    # 1. Title Extraction
    title = ""
    if self.config.title_selector:
      t_elem = soup.select_one(self.config.title_selector)
      if t_elem:
        title = t_elem.get_text(strip=True)

    if not title:
      t_elem = soup.find("h1") or soup.find("title")
      title = t_elem.get_text(strip=True) if t_elem else ""

    if "|" in title:
      title = title.split("|")[0].strip()
    elif " - " in title:
      title = title.rsplit(" - ", 1)[0].strip()

    if not title or len(title) < 10:
      return None

    # 2. Content Extraction
    paragraphs = []
    if self.config.content_selector:
      c_elem = soup.select_one(self.config.content_selector)
      if c_elem:
        paragraphs = [
            p.get_text(strip=True)
            for p in c_elem.find_all("p")
            if len(p.get_text(strip=True)) > 25
        ]

    if not paragraphs:
      body_container = soup.find("article") or soup.find("main") or soup
      paragraphs = [
          p.get_text(strip=True)
          for p in body_container.find_all("p")
          if len(p.get_text(strip=True)) > 25
      ]

    full_content = "\n\n".join(paragraphs)
    if not full_content or len(full_content) < 100:
      return None

    # 3. Metadata
    pub_date = datetime.utcnow().isoformat()
    time_tag = soup.find("time")
    if time_tag and time_tag.get("datetime"):
      pub_date = time_tag["datetime"]

    img_url = ""
    og_img = soup.find("meta", property="og:image")
    if og_img and og_img.get("content"):
      img_url = og_img["content"]

    summary = paragraphs[0] if paragraphs else title
    word_count = len(full_content.split())
    reading_time = f"{max(1, word_count // 200)} min read"

    return Article(
        website=self.config.name,
        category="Technology",
        title=title,
        url=url,
        author=self.config.name,
        published_date=pub_date,
        reading_time=reading_time,
        summary=summary,
        content=full_content,
        tags=["dynamic", "scraped"],
        image=img_url,
    )