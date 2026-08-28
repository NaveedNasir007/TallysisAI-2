import asyncio
from datetime import datetime
import json
import re
from typing import List, Optional
import uuid

from google import genai
from google.genai import types
from pydantic import BaseModel

from .config import config
from .logger import logger
from .models import AIBatchResult, Article, ArticleData, ScrapingProfile
from .prompts import get_article_processing_prompt, get_batch_evaluation_prompt


class ArticleAIOutput(BaseModel):
  summary: str
  variants: List[str]


class AIPipeline:

  def __init__(self):
    self.api_key = getattr(config, "GEMINI_API_KEY", None)
    self.model = getattr(config, "GEMINI_MODEL", "gemini-2.5-flash")

    # Initialize Gemini client if API key is provided
    self.client = genai.Client(api_key=self.api_key) if self.api_key else None

  def is_configured(self) -> bool:
    """Check if the client is properly configured with an API key."""
    return self.api_key is not None and bool(self.api_key.strip())

  def _clean_json_response(self, response_text: str) -> str:
    """Extract clean JSON string from Markdown code blocks."""
    text_content = response_text.strip()
    if "```json" in text_content:
      text_content = text_content.split("```json")[1].split("```")[0]
    elif "```" in text_content:
      text_content = text_content.split("```")[1].split("```")[0]
    return text_content.strip()

  def _is_transient_error(self, err_str: str) -> bool:
    """Detect temporary server outages (503) or rate limits (429)."""
    err_lower = err_str.lower()
    return any(
        x in err_lower
        for x in [
            "503",
            "unavailable",
            "high demand",
            "429",
            "resource_exhausted",
            "rate limit",
            "overloaded",
        ]
    )

  async def process_article(self, article: Article) -> Article:
    """Process an individual article to generate a summary and social variants."""
    if not self.is_configured():
      logger.warning(
          "Gemini API Key not found. Skipping AI article processing."
      )
      return article

    logger.info(
        f"Processing AI transformations for article: {article.title}"
    )

    system_prompt = get_article_processing_prompt(
        brand_personality=config.BRAND_PERSONALITY,
        brand_statement=config.BRAND_STATEMENT,
    )
    user_prompt = f"Title: {article.title}\n\nContent:\n{article.content[:3000]}..."

    max_retries = 4
    backoff_seconds = 5.0

    for attempt in range(1, max_retries + 1):
      try:
        response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=f"{system_prompt}\n\n{user_prompt}",
            config=types.GenerateContentConfig(
                temperature=0.7,
                response_mime_type="application/json",
                response_schema=ArticleAIOutput,
            ),
        )

        raw_text = response.text
        cleaned_json = self._clean_json_response(raw_text)

        try:
          data = json.loads(cleaned_json)
          article.ai_summary = data.get("summary", "")
          article.ai_variants = data.get("variants", [])
          logger.info(f"Successfully processed AI for: {article.title}")
        except json.JSONDecodeError:
          logger.error(
              f"Failed to parse AI JSON response for {article.title}. Raw"
              f" response: {raw_text}"
          )

        await asyncio.sleep(2)
        break

      except Exception as e:
        err_str = str(e)
        if self._is_transient_error(err_str):
          if attempt < max_retries:
            logger.warning(
                f"Gemini API busy (503/429) for '{article.title}'. Retrying in"
                f" {backoff_seconds:.1f}s (Attempt {attempt}/{max_retries})..."
            )
            await asyncio.sleep(backoff_seconds)
            backoff_seconds *= 2.0
          else:
            logger.error(
                f"Exceeded max retries for '{article.title}' due to API"
                f" capacity: {err_str}"
            )
        else:
          logger.error(
              f"Non-transient Gemini API error for {article.title}: {err_str}"
          )
          break

    return article

  async def evaluate_batch(
      self,
      articles: List[ArticleData],
      profile: ScrapingProfile,
      attempt: int = 1,
      banned_topics: Optional[List[str]] = None,
  ) -> Optional[AIBatchResult]:
    """Evaluates scraped articles against profile keywords and picks fresh daily topics."""
    if not self.is_configured() or not articles:
      logger.warning(
          "Pipeline unconfigured or empty article list provided for batch"
          " evaluation."
      )
      return None

    logger.info(
        f"Evaluating {len(articles)} articles for profile '{profile.name}'"
        f" (Attempt {attempt})"
    )

    payload = []
    for i, a in enumerate(articles):
      url = getattr(a, "canonical_url", getattr(a, "url", ""))
      summary = getattr(a, "summary", "") or getattr(a, "content", "")[:300]
      category = getattr(a, "category", "General")
      date_str = getattr(a, "published_date", "") or getattr(
          a, "scraped_at", ""
      )
      payload.append(
          f"[{i+1}] Title: {a.title} | Category: {category} | Date:"
          f" {date_str}\nURL: {url}\nSummary: {summary}\n"
      )

    batch_text = "\n".join(payload)

    system_prompt = get_batch_evaluation_prompt(
        brand_personality=config.BRAND_PERSONALITY, keywords=profile.keywords
    )

    # Anti-Repetition Guardrail
    banned_clause = ""
    if banned_topics:
      formatted_banned = ", ".join([f'"{t}"' for t in banned_topics[:8]])
      banned_clause = (
          "\n\n🚨 CRITICAL DIVERSITY RULE: DO NOT select, repeat, or focus on"
          " these recently covered stories/topics:\n"
          f"[{formatted_banned}].\n"
          "You MUST choose completely different, trending, and distinct"
          " articles from today's pool."
      )

    user_content = f"{system_prompt}{banned_clause}\n\nHere is today's scraped data:\n\n{batch_text}"

    max_retries = 4
    backoff_seconds = 6.0

    for retry_attempt in range(1, max_retries + 1):
      try:
        response = await self.client.aio.models.generate_content(
            model=self.model,
            contents=user_content,
            config=types.GenerateContentConfig(
                temperature=0.7,
                response_mime_type="application/json",
            ),
        )

        raw_text = response.text
        cleaned_json = self._clean_json_response(raw_text)
        data = json.loads(cleaned_json)
        score = data.get("score", 0)

        min_threshold = getattr(profile, "min_score_threshold", 7)
        if score < min_threshold and attempt < 3:
          logger.warning(
              f"Batch score {score} below threshold {min_threshold}. Retrying"
              f" (Attempt {attempt+1})..."
          )
          return await self.evaluate_batch(
              articles, profile, attempt + 1, banned_topics
          )

        result = AIBatchResult(
            id=str(uuid.uuid4()),
            date=datetime.utcnow().isoformat(),
            profile_id=profile.id,
            recommended_articles=data.get("recommendations", []),
            reasoning=data.get("reasoning", ""),
            content_payload=cleaned_json,
            score=score,
        )

        logger.info(
            f"Successfully generated FRESH AI batch suggestions with score"
            f" {score}."
        )
        await asyncio.sleep(2)
        return result

      except Exception as e:
        err_str = str(e)
        if self._is_transient_error(err_str):
          if retry_attempt < max_retries:
            logger.warning(
                "Gemini busy (503/429). Retrying in"
                f" {backoff_seconds:.1f}s (Attempt"
                f" {retry_attempt}/{max_retries})..."
            )
            await asyncio.sleep(backoff_seconds)
            backoff_seconds *= 2.0
          else:
            logger.error(
                "Exceeded max retries for batch evaluation due to 503/429"
                f" outages: {err_str}"
            )
            return None
        else:
          logger.error(
              f"Non-transient Gemini API error during batch evaluation: {err_str}"
          )
          return None

    return None


ai_pipeline = AIPipeline()