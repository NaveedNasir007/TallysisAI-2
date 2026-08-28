from datetime import datetime
import json
import os
from typing import List, Optional
import uuid

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy import select, desc, text 
from tallysis.core.database import SessionLocal
from tallysis.core.models import Article

from .config import config
from .logger import logger
from .models import AIBatchResult, Article, ScrapingProfile, WebsiteConfig

Base = declarative_base()

# Database ORM Models

class ArticleModel(Base):
  __tablename__ = "articles"

  id = Column(String, primary_key=True)
  website = Column(String, nullable=False)
  canonical_url = Column(String, nullable=False, unique=True)
  category = Column(String, nullable=True)
  title = Column(String, nullable=True)
  author = Column(String, nullable=True)
  published_date = Column(String, nullable=True)
  reading_time = Column(String, nullable=True)
  summary = Column(Text, nullable=True)
  content = Column(Text, nullable=True)
  tags = Column(JSON, nullable=True)
  image = Column(String, nullable=True)
  scraped_at = Column(String, nullable=True)
  matched_keywords = Column(JSON, default=list)

  ai_summary = Column(Text, nullable=True)
  ai_variants = Column(JSON, nullable=True)
  publishing_status = Column(String, default="draft")
  selected_variant = Column(Text, nullable=True)
  queued_at = Column(DateTime, nullable=True)
  published_at = Column(DateTime, nullable=True)
  error_log = Column(Text, nullable=True)


class ProfileModel(Base):
  __tablename__ = "profiles"

  id = Column(String, primary_key=True)
  name = Column(String, nullable=False)
  keywords = Column(JSON, nullable=False)
  categories = Column(JSON, nullable=False)
  min_score_threshold = Column(Integer, default=8)
  is_active = Column(Boolean, default=False)

class Storage:
    # 1. Ensure all articles are sorted newest first
    def get_all_articles(self):
        with SessionLocal() as db:
            # If using SQLAlchemy ORM
            try:
                stmt = select(Article).order_by(desc(Article.published_date), desc(Article.id))
                return db.scalars(stmt).all()
            except Exception:
                # Fallback if Article is dataclass / Pydantic
                sql = text("SELECT * FROM articles ORDER BY published_date DESC, id DESC")
                result = db.execute(sql)
                return result.fetchall()

class WebsiteConfigModel(Base):
  __tablename__ = "websites"

  id = Column(String, primary_key=True)
  name = Column(String, nullable=False)
  base_url = Column(String, nullable=False)
  category_url = Column(String, nullable=False)
  link_selector = Column(String, nullable=False)
  title_selector = Column(String, nullable=False)
  content_selector = Column(String, nullable=False)
  is_active = Column(Boolean, default=True)


class AIBatchResultModel(Base):
  __tablename__ = "ai_batches"

  id = Column(String, primary_key=True)
  date = Column(String, nullable=False)
  profile_id = Column(String, nullable=False)
  recommended_articles = Column(JSON, nullable=False)
  reasoning = Column(Text, nullable=False)
  content_payload = Column(Text, nullable=False)
  score = Column(Integer, nullable=False)


# Storage Manager Implementation


class StorageManager:

  def __init__(self):
    self.engine = create_engine(config.DATABASE_URL, echo=False)
    Base.metadata.create_all(self.engine)
    self.Session = sessionmaker(bind=self.engine)

  # Article Methods 

  def article_exists(self, url: str) -> bool:
    session = self.Session()
    try:
      return (
          session.query(ArticleModel).filter_by(canonical_url=url).first()
          is not None
      )
    finally:
      session.close()

  def save_article(self, article: Article) -> bool:
    session = self.Session()
    try:
      target_url = getattr(
          article, "canonical_url", getattr(article, "url", "")
      )
      unique_id = f"{article.website}_{target_url}"

      db_article = ArticleModel(
          id=unique_id,
          website=article.website,
          canonical_url=target_url,
          category=getattr(article, "category", ""),
          title=getattr(article, "title", ""),
          author=getattr(article, "author", "Unknown"),
          published_date=getattr(article, "published_date", ""),
          reading_time=getattr(article, "reading_time", ""),
          summary=getattr(article, "summary", ""),
          content=getattr(article, "content", ""),
          tags=getattr(article, "tags", []),
          image=getattr(article, "image", ""),
          scraped_at=getattr(
              article, "scraped_at", datetime.utcnow().isoformat()
          ),
          matched_keywords=getattr(article, "matched_keywords", []),
          ai_summary=getattr(article, "ai_summary", None),
          ai_variants=getattr(article, "ai_variants", None),
          publishing_status=getattr(article, "publishing_status", "draft"),
      )
      session.add(db_article)
      session.commit()

      if hasattr(config, "OUTPUT_DIR") and os.path.exists(config.OUTPUT_DIR):
        safe_website = "".join([
            c
            for c in article.website
            if c.isalpha() or c.isdigit() or c in (" ", ".", "_", "-")
        ]).rstrip()
        article_slug = (
            target_url.split("/")[-1]
            if not target_url.endswith("/")
            else target_url.split("/")[-2]
        )
        safe_slug = "".join([
            c
            for c in article_slug
            if c.isalpha() or c.isdigit() or c in (" ", ".", "_", "-")
        ]).rstrip()

        file_path = os.path.join(
            config.OUTPUT_DIR, f"{safe_website}_{safe_slug}.json"
        )
        with open(file_path, "w", encoding="utf-8") as f:
          if hasattr(article, "to_json"):
            f.write(article.to_json())
          else:
            f.write(json.dumps(vars(article), default=str, indent=4))

      return True
    except IntegrityError:
      session.rollback()
      logger.info(
          f"Duplicate article skipped: {getattr(article, 'url', target_url)}"
      )
      return False
    except Exception as e:
      session.rollback()
      logger.error(f"Error saving article: {str(e)}")
      return False
    finally:
      session.close()

  def update_article_ai(
      self, url: str, ai_summary: str, ai_variants: List[str]
  ) -> bool:
    session = self.Session()
    try:
      db_article = (
          session.query(ArticleModel).filter_by(canonical_url=url).first()
      )
      if db_article:
        db_article.ai_summary = ai_summary
        db_article.ai_variants = ai_variants
        session.commit()
        return True
      return False
    except Exception as e:
      session.rollback()
      logger.error(f"Failed to update AI content: {e}")
      return False
    finally:
      session.close()

  def get_all_articles(self):
    session = self.Session()
    try:
      return (
          session.query(ArticleModel)
          .order_by(ArticleModel.scraped_at.desc())
          .all()
      )
    finally:
      session.close()

  # --- Profile Methods ---

  def get_profiles(self) -> List[ScrapingProfile]:
    session = self.Session()
    try:
      records = session.query(ProfileModel).all()
      return [
          ScrapingProfile(
              id=r.id,
              name=r.name,
              keywords=r.keywords or [],
              categories=r.categories or [],
              min_score_threshold=r.min_score_threshold,
              is_active=getattr(r, "is_active", False),
          )
          for r in records
      ]
    finally:
      session.close()

  def get_active_profile(self) -> Optional[ScrapingProfile]:
    session = self.Session()
    try:
      record = session.query(ProfileModel).filter_by(is_active=True).first()
      if record:
        return ScrapingProfile(
            id=record.id,
            name=record.name,
            keywords=record.keywords or [],
            categories=record.categories or [],
            min_score_threshold=record.min_score_threshold,
            is_active=True,
        )
      return None
    finally:
      session.close()

  def save_profile(self, profile: ScrapingProfile):
    session = self.Session()
    try:
      if profile.is_active:
        session.query(ProfileModel).update({ProfileModel.is_active: False})

      record = session.query(ProfileModel).filter_by(id=profile.id).first()
      if not record:
        record = ProfileModel(id=profile.id)
        session.add(record)

      record.name = profile.name
      record.keywords = profile.keywords
      record.categories = profile.categories
      record.min_score_threshold = profile.min_score_threshold
      record.is_active = profile.is_active

      session.commit()
    finally:
      session.close()

  def set_active_profile(self, profile_id: str):
    session = self.Session()
    try:
      session.query(ProfileModel).update({ProfileModel.is_active: False})
      record = session.query(ProfileModel).filter_by(id=profile_id).first()
      if record:
        record.is_active = True
      session.commit()
    finally:
      session.close()

  def delete_profile(self, profile_id: str) -> bool:
    """Deletes a profile from the database."""
    session = self.Session()
    try:
      record = session.query(ProfileModel).filter_by(id=profile_id).first()
      if record:
        session.delete(record)
        session.commit()
        logger.info(f"Deleted profile ID: {profile_id}")
        return True
      return False
    except Exception as e:
      session.rollback()
      logger.error(f"Error deleting profile {profile_id}: {e}")
      return False
    finally:
      session.close()

  # --- Website Methods ---

  def get_websites(self) -> List[WebsiteConfig]:
    session = self.Session()
    try:
      records = session.query(WebsiteConfigModel).all()
      return [
          WebsiteConfig(
              id=r.id,
              name=r.name,
              base_url=r.base_url,
              category_url=r.category_url,
              link_selector=r.link_selector,
              title_selector=r.title_selector,
              content_selector=r.content_selector,
              is_active=r.is_active,
          )
          for r in records
      ]
    finally:
      session.close()

  def save_website(self, ws: WebsiteConfig):
    session = self.Session()
    try:
      record = session.query(WebsiteConfigModel).filter_by(id=ws.id).first()
      if not record:
        record = WebsiteConfigModel(id=ws.id)
        session.add(record)
      record.name = ws.name
      record.base_url = ws.base_url
      record.category_url = ws.category_url
      record.link_selector = ws.link_selector
      record.title_selector = ws.title_selector
      record.content_selector = ws.content_selector
      record.is_active = ws.is_active
      session.commit()
    finally:
      session.close()

  def delete_website(self, website_id: str) -> bool:
    """Deletes a website config from the database by ID."""
    session = self.Session()
    try:
      record = (
          session.query(WebsiteConfigModel).filter_by(id=website_id).first()
      )
      if record:
        session.delete(record)
        session.commit()
        logger.info(f"Deleted website config ID: {website_id}")
        return True
      return False
    except Exception as e:
      session.rollback()
      logger.error(f"Error deleting website config {website_id}: {e}")
      return False
    finally:
      session.close()

  # --- AI Batch Results ---

  def save_batch_result(self, result: AIBatchResult):
    session = self.Session()
    try:
      db_result = AIBatchResultModel(
          id=result.id,
          date=result.date,
          profile_id=result.profile_id,
          recommended_articles=result.recommended_articles,
          reasoning=result.reasoning,
          content_payload=result.content_payload,
          score=result.score,
      )
      session.add(db_result)
      session.commit()
    finally:
      session.close()

def get_unprocessed_articles(self, limit=10):
        with SessionLocal() as db:
            sql = text("""
                SELECT * FROM articles 
                WHERE (ai_summary IS NULL OR ai_summary = '') 
                ORDER BY published_date DESC, id DESC 
                LIMIT :limit_val
            """)
            return db.execute(sql, {"limit_val": limit}).fetchall()




storage = StorageManager()