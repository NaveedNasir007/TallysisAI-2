import asyncio
import logging
import os
import sys
from datetime import datetime
from sqlalchemy import text

from tallysis.core.config import config
from tallysis.core.database import Base, engine
from tallysis.core.orchestrator import orchestrator


def setup_logging():
    log_dir = os.path.dirname(config.LOG_FILE_PATH)
    if log_dir and not os.path.exists(log_dir):
        os.makedirs(log_dir, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(config.LOG_FILE_PATH, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def ensure_database_schema():
    logging.info("Checking database schema and tables...")

    # Create tables if they don't exist
    Base.metadata.create_all(bind=engine)

    columns_to_check = [
        ("publishing_status", "TEXT DEFAULT 'draft'"),
        ("selected_variant", "TEXT"),
        ("queued_at", "TIMESTAMP"),
        ("published_at", "TIMESTAMP"),
        ("error_log", "TEXT"),

        ("linkedin_post_id", "TEXT"),
        ("impressions", "INTEGER DEFAULT 0"),  
        ("likes", "INTEGER DEFAULT 0"),
        ("comments", "INTEGER DEFAULT 0"),
        ("engagement_score", "FLOAT DEFAULT 0.0"),
    ]

    with engine.connect() as conn:
        for col_name, col_type in columns_to_check:
            try:
                conn.execute(
                    text(f"ALTER TABLE articles ADD COLUMN {col_name} {col_type};")
                )
                conn.commit()
                logging.info(f"Added missing column: {col_name}")
            except Exception:
                pass


# 3. Main Async Execution Function
async def run_pipeline():
    logging.info(
        f"=== Starting Tallysis AI Scraper Pipeline [{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] ==="
    )

    # Execute orchestrator pipeline
    result = await orchestrator.run()

    logging.info("=== Pipeline Run Finished Successfully ===")
    return result


def main():
    setup_logging()

    try:
        ensure_database_schema()

        if sys.platform == "win32":
            asyncio.set_event_loop_policy(
                asyncio.WindowsProactorEventLoopPolicy()
            )

        asyncio.run(run_pipeline())

    except KeyboardInterrupt:
        logging.warning("Execution interrupted by user.")
        print("\nExecution interrupted by user.")
    except Exception as e:
        logging.exception("Pipeline execution failed with error:")
        print(f"Execution failed: {str(e)}")


if __name__ == "__main__":
    main()