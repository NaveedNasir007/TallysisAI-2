import asyncio
from typing import Optional
from playwright.async_api import async_playwright, Browser, BrowserContext, Page
from camoufox.async_api import AsyncCamoufox

from .config import config
from .logger import logger

class BrowserManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(BrowserManager, cls).__new__(cls)
            cls._instance.browser = None
            cls._instance.camoufox = None
            cls._instance.playwright = None
            cls._instance._is_camoufox = False
        return cls._instance

    async def start(self):
        if self.browser is None:
            logger.info("Starting Browser Manager...")
            try:
                # Attempt to use Camoufox first
                self.camoufox = AsyncCamoufox(headless=config.HEADLESS_BROWSER)
                self.browser = await self.camoufox.start()
                self._is_camoufox = True
                logger.info("Camoufox started successfully.")
            except Exception as e:
                logger.warning(f"Failed to start Camoufox: {e}. Falling back to standard Playwright.")
                self.playwright = await async_playwright().start()
                self.browser = await self.playwright.chromium.launch(headless=config.HEADLESS_BROWSER)
                self._is_camoufox = False
                logger.info("Standard Playwright Chromium started.")

    async def get_context(self) -> BrowserContext:
        if self.browser is None:
            await self.start()
        
        if self._is_camoufox:
            return await self.browser.new_context()
        else:
            return await self.browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            )

    async def create_page(self, context: BrowserContext) -> Page:
        page = await context.new_page()
        # Add stealth scripts or interceptors here if needed for standard playwright
        return page

    async def close(self):
        if self.browser:
            logger.info("Closing Browser Manager...")
            await self.browser.close()
            self.browser = None
            self.camoufox = None

        if self.playwright:
            await self.playwright.stop()
            self.playwright = None

    def __init__(self):
      self._playwright = None
      self._browser = None

    async def close(self):
      if self._browser:
        await self._browser.close()
        self._browser = None
      if self._playwright:
        await self._playwright.stop()  # Critical to avoid Windows pipe errors!
        self._playwright = None
        
browser_manager = BrowserManager()