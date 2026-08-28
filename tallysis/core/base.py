from abc import ABC, abstractmethod
import asyncio
from typing import List, Optional

from playwright.async_api import Page

from .browser import browser_manager
from .logger import logger
from .models import Article, ScrapingProfile
from .storage import storage


class BaseScraper(ABC):

  def __init__(self, profiles: Optional[List[ScrapingProfile]] = None):
    self.website_name = self.__class__.__name__.replace("Scraper", "")
    self.logger = logger
    self.storage = storage
    self.profiles = profiles or []

  @abstractmethod
  async def get_article_links(self, page: Page) -> List[str]:
    """Navigate to category pages and extract all article URLs."""
    pass

  @abstractmethod
  async def scrape_article(self, page: Page, url: str) -> Optional[Article]:
    """Extract full information from a specific article URL."""
    pass

  def _check_keywords(self, content: str) -> List[str]:
    """Check content against all profile keywords."""
    content_lower = content.lower()
    matched = set()
    for profile in self.profiles:
      for kw in profile.keywords:
        if kw.lower() in content_lower:
          matched.add(kw)
    return list(matched)

  async def scrape(self) -> dict:
    """Main execution flow for the scraper."""
    report = {
        "website": self.website_name,
        "total_discovered": 0,
        "new_added": 0,
        "skipped": 0,
        "failed": 0,
        "filtered_out": 0,
        "errors": [],
    }

    self.logger.info(f"Starting scraper for {self.website_name}")

    context = await browser_manager.get_context()
    page = await browser_manager.create_page(context)

    try:
      links = await self.get_article_links(page)
      report["total_discovered"] = len(links)
      self.logger.info(
          f"{self.website_name}: Discovered {len(links)} links."
      )

      for url in links:
        if self.storage.article_exists(url):
          self.logger.info(
              f"{self.website_name}: Skipping already processed URL {url}"
          )
          report["skipped"] += 1
          continue

        try:
          article = await self.scrape_article(page, url)
          if article:
            # Keyword filtering check
            content_to_check = f"{article.title} {article.content}"
            matched = self._check_keywords(content_to_check)

            if not matched and self.profiles:
              self.logger.info(
                  f"{self.website_name}: Filtered out {url} (No matching"
                  " keywords)"
              )
              report["filtered_out"] += 1
              continue

            article.matched_keywords = matched

            success = self.storage.save_article(article)
            if success:
              report["new_added"] += 1
            else:
              report["failed"] += 1
          else:
            report["failed"] += 1
        except Exception as e:
          self.logger.error(
              f"{self.website_name}: Failed to scrape {url} - {str(e)}"
          )
          report["failed"] += 1
          report["errors"].append(str(e))

        # Small delay to prevent rate limiting
        await asyncio.sleep(2)

    except Exception as e:
      self.logger.error(
          f"{self.website_name}: Critical failure during scraping - {str(e)}"
      )
      report["errors"].append(f"Critical: {str(e)}")
    finally:
      # Browser lifecycle management: allow orchestrator to handle context
      if not getattr(browser_manager, "_is_camoufox", False):
        await page.close()

    self.logger.info(
        f"Finished scraper for {self.website_name}. Added:"
        f" {report['new_added']}"
    )
    return report