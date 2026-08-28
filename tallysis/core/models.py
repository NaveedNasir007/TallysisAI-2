from dataclasses import dataclass, field
from datetime import datetime
import json
from typing import Any, Dict, List, Optional

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, Integer, String, Text

from tallysis.core.database import Base


@dataclass
class ScrapingProfile:
  id: str
  name: str
  keywords: List[str]
  categories: List[str]
  min_score_threshold: int = 8
  is_active: bool = False


@dataclass
class WebsiteConfig:
  id: str
  name: str
  base_url: str
  category_url: str
  link_selector: str
  title_selector: str
  content_selector: str
  is_active: bool = True


@dataclass
class ArticleData:
  website: str
  category: str
  title: str
  url: str
  author: str
  published_date: str
  reading_time: str
  summary: str
  content: str
  tags: List[str]
  image: str
  scraped_at: str = field(
      default_factory=lambda: datetime.utcnow().isoformat()
  )

  # Keyword matching & AI output fields
  matched_keywords: List[str] = field(default_factory=list)
  ai_summary: Optional[str] = None
  ai_variants: Optional[List[str]] = None
  publishing_status: str = "draft"

  def to_dict(self) -> dict:
    data = {
        "website": self.website,
        "category": self.category,
        "title": self.title,
        "url": self.url,
        "canonical_url": self.url,
        "author": self.author,
        "published_date": self.published_date,
        "reading_time": self.reading_time,
        "summary": self.summary,
        "content": self.content,
        "tags": self.tags,
        "image": self.image,
        "scraped_at": self.scraped_at,
        "matched_keywords": self.matched_keywords,
        "publishing_status": self.publishing_status,
    }
    if self.ai_summary:
      data["ai_summary"] = self.ai_summary
    if self.ai_variants:
      data["ai_variants"] = self.ai_variants
    return data

  def to_json(self) -> str:
    return json.dumps(self.to_dict(), indent=4)


@dataclass
class AIBatchResult:
  id: str
  date: str
  profile_id: str
  recommended_articles: List[Dict[str, Any]]
  reasoning: str
  content_payload: str
  score: int


class Article(Base):
  __tablename__ = "articles"

  id = Column(Integer, primary_key=True, index=True)
  website = Column(String, index=True)
  category = Column(String, nullable=True)
  title = Column(String)
  author = Column(String, nullable=True)
  published_date = Column(String, nullable=True)
  canonical_url = Column(String, unique=True, index=True)
  content = Column(Text)
  summary = Column(Text, nullable=True)
  reading_time = Column(String, nullable=True)
  tags = Column(JSON, nullable=True)
  image = Column(String, nullable=True)
  scraped_at = Column(String, nullable=True)
  matched_keywords = Column(JSON, nullable=True)

  # AI processing outputs
  ai_summary = Column(Text, nullable=True)
  ai_variants = Column(JSON, nullable=True)

  # Add these columns to track post-publication success
  linkedin_post_id = Column(String, nullable=True) # The ID returned by LinkedIn
  impressions = Column(Integer, default=0)
  likes = Column(Integer, default=0)
  comments = Column(Integer, default=0)
  engagement_score = Column(Float, default=0.0) # Calculated: (likes + comments) / impressions

  # Publishing Queue Tracking
  publishing_status = Column(
      String, default="draft"
  )  # 'draft', 'queued', 'published', 'failed'
  selected_variant = Column(Text, nullable=True)
  queued_at = Column(DateTime, nullable=True)
  published_at = Column(DateTime, nullable=True)
  error_log = Column(Text, nullable=True)

  # --- Backwards compatibility property & setter for `url` ---
  @property
  def url(self) -> str:
    return self.canonical_url

  @url.setter
  def url(self, value: str):
    self.canonical_url = value

  def to_dict(self) -> dict:
    return {
        "id": self.id,
        "website": self.website,
        "category": self.category,
        "title": self.title,
        "author": self.author,
        "published_date": self.published_date,
        "canonical_url": self.canonical_url,
        "url": self.canonical_url,
        "content": self.content,
        "summary": self.summary,
        "reading_time": self.reading_time,
        "tags": self.tags or [],
        "image": self.image,
        "scraped_at": self.scraped_at,
        "matched_keywords": self.matched_keywords or [],
        "ai_summary": self.ai_summary,
        "ai_variants": self.ai_variants or [],
        "publishing_status": self.publishing_status,
        "selected_variant": self.selected_variant,
        "queued_at": self.queued_at.isoformat() if self.queued_at else None,
        "published_at": (
            self.published_at.isoformat() if self.published_at else None
        ),
        "error_log": self.error_log,
    }


class ScrapingProfileModel(Base):
  __tablename__ = "scraping_profiles"

  id = Column(String, primary_key=True)
  name = Column(String)
  keywords = Column(JSON)
  categories = Column(JSON)
  min_score_threshold = Column(Integer, default=8)


class WebsiteConfigModel(Base):
  __tablename__ = "website_configs"

  id = Column(String, primary_key=True)
  name = Column(String)
  base_url = Column(String)
  category_url = Column(String)
  link_selector = Column(String)
  title_selector = Column(String)
  content_selector = Column(String)
  is_active = Column(Boolean, default=True)


class AIBatchResultModel(Base):
  __tablename__ = "ai_batch_results"

  id = Column(String, primary_key=True)
  date = Column(String)
  profile_id = Column(String)
  recommended_articles = Column(JSON)
  reasoning = Column(Text)
  content_payload = Column(Text)
  score = Column(Integer)