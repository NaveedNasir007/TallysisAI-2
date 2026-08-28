import asyncio
from datetime import datetime
import json
import os
import time

from tallysis.scrapers.bbc import BBCScraper
from tallysis.scrapers.dynamic import DynamicScraper
from tallysis.scrapers.email_scraper import SelfEmailScraper
from tallysis.scrapers.techcrunch import TechCrunchScraper

from .ai import ai_pipeline
from .browser import browser_manager
from .config import config
from .logger import logger
from .storage import AIBatchResultModel, storage

# Optional extensions (soft imports to ensure execution safety)
try:
  from .extensions.downstream import automation_service
except ImportError:
  automation_service = None

try:
  from .extensions.image_production import image_service
except ImportError:
  image_service = None


class PipelineOrchestrator:

  def __init__(self):
    pass

  def _initialize_scrapers(self):
    active_profile = storage.get_active_profile()
    profiles_list = [active_profile] if active_profile else []

    scrapers = [
        BBCScraper(profiles=profiles_list),
        TechCrunchScraper(profiles=profiles_list),
    ]

    websites = storage.get_websites()
    for ws in websites:
      if getattr(ws, "is_active", True):
        scrapers.append(DynamicScraper(config=ws, profiles=profiles_list))

    return scrapers, profiles_list

  async def run(self):
    start_time = time.time()
    start_date = datetime.utcnow().isoformat()
    logger.info(f"Starting Tallysis Execution Pipeline at {start_date}")

    scrapers, profiles = self._initialize_scrapers()
    if not profiles:
      logger.warning(
          "No Scraping Profiles configured! Please create a profile in the"
          " Dashboard first."
      )

    report = {
        "execution_start": start_date,
        "websites_visited": [],
        "total_discovered": 0,
        "new_added": 0,
        "skipped": 0,
        "filtered_out": 0,
        "failed_articles": 0,
        "failed_websites": 0,
        "website_reports": {},
        "emails_ingested": 0,
    }

    # PHASE 1: Scrape & Filter (Email Ingestion + Web Scrapers)
    try:
      logger.info("Checking inbox for self-sent post variant emails...")
      email_scraper = SelfEmailScraper()
      new_emails_count = email_scraper.fetch_and_save_emails()
      report["emails_ingested"] = new_emails_count
      report["new_added"] += new_emails_count
      logger.info(
          f"Email Ingestion: Successfully saved {new_emails_count} new email"
          " digest(s)."
      )
    except Exception as e:
      logger.error(f"Failed during email ingestion: {str(e)}")

    try:
      for scraper in scrapers:
        report["websites_visited"].append(scraper.website_name)
        try:
          website_report = await scraper.scrape()
          report["total_discovered"] += website_report.get(
              "total_discovered", 0
          )
          report["new_added"] += website_report.get("new_added", 0)
          report["skipped"] += website_report.get("skipped", 0)
          report["filtered_out"] += website_report.get("filtered_out", 0)
          report["failed_articles"] += website_report.get("failed", 0)
          report["website_reports"][scraper.website_name] = website_report
        except Exception as e:
          logger.error(
              f"Failed to execute scraper for {scraper.website_name}: {str(e)}"
          )
          report["failed_websites"] += 1
          report["website_reports"][scraper.website_name] = {"error": str(e)}
    finally:
      await browser_manager.close()

    # PHASE 2: AI Batch Evaluation

    if ai_pipeline.is_configured():
      logger.info(
          "Starting Phase 2: AI Batch Evaluation with Deduplication..."
      )

      active_profile = storage.get_active_profile() or (
          profiles[0] if profiles else None
      )

      if active_profile:
        # 1. Collect URLs and Titles from the last 10 batches to prevent repeats
        session = storage.Session()
        used_urls = set()
        used_titles = set()
        try:
          recent_batches = (
              session.query(AIBatchResultModel)
              .order_by(AIBatchResultModel.date.desc())
              .limit(10)
              .all()
          )
          for b in recent_batches:
            for rec in b.recommended_articles or []:
              if rec.get("url"):
                used_urls.add(rec["url"].strip())
              if rec.get("title"):
                used_titles.add(rec["title"].strip().lower())
        except Exception as db_err:
          logger.warning(
              f"Could not load recent batch history for deduplication: {db_err}"
          )
        finally:
          session.close()

        # 2. Get all articles and sort NEWEST FIRST
        all_articles = storage.get_all_articles()
        all_articles_sorted = sorted(
            all_articles,
            key=lambda x: getattr(x, "scraped_at", "")
            or getattr(x, "published_date", "")
            or "",
            reverse=True,
        )

        # 3. Filter out email ingests and already-recommended articles
        fresh_candidates = []
        for a in all_articles_sorted:
          if getattr(a, "category", "") == "Email Ingest":
            continue
          canonical = getattr(
              a, "canonical_url", getattr(a, "url", "")
          ).strip()
          title_clean = a.title.strip().lower()

          if canonical in used_urls or title_clean in used_titles:
            continue  # Skip articles already featured in past batches

          fresh_candidates.append(a)

        # Take the top 20 freshest unused articles
        target_articles = fresh_candidates[:20]

        # If fresh candidates are exhausted, take the most recent 20 non-email articles
        if not target_articles and all_articles_sorted:
          logger.warning(
              "All recent articles have already been featured in past batches."
              " Using newest available pool."
          )
          target_articles = [
              a
              for a in all_articles_sorted
              if getattr(a, "category", "") != "Email Ingest"
          ][:20]

        from .models import ArticleData

        batch_objects = []
        for db_article in target_articles:
          batch_objects.append(
              ArticleData(
                  website=db_article.website,
                  category=getattr(db_article, "category", "") or "General",
                  title=db_article.title,
                  url=getattr(
                      db_article,
                      "canonical_url",
                      getattr(db_article, "url", ""),
                  ),
                  author=getattr(db_article, "author", "Unknown") or "Unknown",
                  published_date=getattr(db_article, "published_date", "")
                  or "",
                  reading_time=getattr(db_article, "reading_time", "") or "",
                  summary=getattr(db_article, "summary", "") or "",
                  content=db_article.content,
                  tags=getattr(db_article, "tags", []) or [],
                  image=getattr(db_article, "image", "") or "",
                  scraped_at=db_article.scraped_at
                  or datetime.utcnow().isoformat(),
                  matched_keywords=getattr(db_article, "matched_keywords", [])
                  or [],
              )
          )

        if batch_objects:
          logger.info(
              f"Executing batch evaluation on {len(batch_objects)} FRESH"
              f" articles for profile '{active_profile.name}'..."
          )
          # Pass recent topic titles so the AI prompt actively bans them
          batch_result = await ai_pipeline.evaluate_batch(
              articles=batch_objects,
              profile=active_profile,
              banned_topics=list(used_titles)[:8],
          )

          if batch_result:
            storage.save_batch_result(batch_result)
            report["ai_batch_id"] = batch_result.id
            report["ai_score"] = batch_result.score
            logger.info("AI Batch Suggestions successfully saved to DB!")

            if image_service and hasattr(
                image_service, "generate_images_for_batch"
            ):
              try:
                image_service.generate_images_for_batch(batch_result)
              except Exception as err:
                logger.error(f"Image service failed: {err}")

            if automation_service and hasattr(
                automation_service, "publish_batch"
            ):
              try:
                automation_service.publish_batch(batch_result)
              except Exception as err:
                logger.error(f"Automation service failed: {err}")
          else:
            logger.warning("AI Batch Evaluation failed or returned None.")

      # Step B: Individual article rewriting
      if getattr(config, "ENABLE_INDIVIDUAL_AI_PROCESSING", False):
        logger.info(
            "Starting single-article rewriting for unprocessed articles..."
        )
        session = storage.Session()
        try:
          from .storage import ArticleModel

          unprocessed = (
              session.query(ArticleModel)
              .filter(ArticleModel.ai_summary == None)
              .filter(ArticleModel.category != "Email Ingest")
              .all()
          )
          for db_article in unprocessed:
            from .models import ArticleData

            article_dto = ArticleData(
                website=db_article.website,
                category=db_article.category or "",
                title=db_article.title,
                url=db_article.canonical_url,
                author=db_article.author or "Unknown",
                published_date=db_article.published_date or "",
                reading_time=db_article.reading_time or "",
                summary=db_article.summary or "",
                content=db_article.content,
                tags=db_article.tags or [],
                image=db_article.image or "",
                scraped_at=db_article.scraped_at
                or datetime.utcnow().isoformat(),
            )

            processed = await ai_pipeline.process_article(article_dto)

            if processed and getattr(processed, "ai_summary", None):
              db_article.ai_summary = processed.ai_summary
              db_article.ai_variants = processed.ai_variants
              session.commit()

        except Exception as e:
          session.rollback()
          logger.error(f"Error during individual AI processing: {str(e)}")
        finally:
          session.close()

    # PHASE 3: Report Persistence

    end_time = time.time()
    end_date = datetime.utcnow().isoformat()
    report["execution_end"] = end_date
    report["duration_seconds"] = round(end_time - start_time, 2)
    report["total_successful"] = report["new_added"]

    output_dir = getattr(config, "OUTPUT_DIR", "./output")
    os.makedirs(output_dir, exist_ok=True)

    report_filename = os.path.join(
        output_dir,
        f"report_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json",
    )
    with open(report_filename, "w", encoding="utf-8") as f:
      json.dump(report, f, indent=4)

    logger.info(
        f"Execution finished in {report['duration_seconds']}s. New added:"
        f" {report['new_added']}. Report saved to {report_filename}"
    )

    return report


orchestrator = PipelineOrchestrator()