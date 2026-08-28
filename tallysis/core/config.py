import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv, set_key

# Root project directory and .env path definition
BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_FILE_PATH = os.path.join(BASE_DIR, ".env")

# Initial environment load
load_dotenv(ENV_FILE_PATH)


class Config:
  """Central configuration loader for Tallysis pipeline with dynamic reload support."""

  def __init__(self):
    self.reload()

  def reload(self):
    """Reloads variables from .env and updates class attributes dynamically."""
    load_dotenv(ENV_FILE_PATH, override=True)

    # AI Settings
    self.GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    self.GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    self.ENABLE_INDIVIDUAL_AI_PROCESSING: bool = (
        os.getenv("ENABLE_INDIVIDUAL_AI_PROCESSING", "False").lower() == "true"
    )

    # Scraper & Browser Settings
    self.HEADLESS_BROWSER: bool = os.getenv(
        "HEADLESS_BROWSER", "True"
    ).lower() in ("true", "1", "yes")
    self.CONCURRENT_REQUESTS: int = int(os.getenv("CONCURRENT_REQUESTS", 2))

    # Paths & Database
    self.DATABASE_URL: str = os.getenv(
        "DATABASE_URL", f"sqlite:///{BASE_DIR}/data/tallysis.db"
    )
    self.LOG_FILE_PATH: str = os.getenv(
        "LOG_FILE_PATH", os.path.join(BASE_DIR, "logs", "tallysis.log")
    )
    self.OUTPUT_DIR: str = os.getenv(
        "OUTPUT_DIR", os.path.join(BASE_DIR, "output")
    )

    # Ensure required directories exist
    os.makedirs(os.path.dirname(self.LOG_FILE_PATH), exist_ok=True)
    os.makedirs(self.OUTPUT_DIR, exist_ok=True)
    os.makedirs(os.path.join(BASE_DIR, "data"), exist_ok=True)

    # Gmail IMAP Settings
    self.EMAIL_HOST: str = os.getenv("EMAIL_HOST", "imap.gmail.com")
    self.EMAIL_USER: str = os.getenv("EMAIL_USER", "")
    self.EMAIL_PASSWORD: str = os.getenv("EMAIL_PASSWORD", "")

    # Webhooks & Integrations
    self.N8N_WEBHOOK_URL: str = os.getenv(
        "N8N_WEBHOOK_URL",
        "http://localhost:5678/webhook/17f5cf65-f701-4025-b612-828d5e491b56",
    )
    self.LINKEDIN_CLIENT_ID: str = os.getenv("LINKEDIN_CLIENT_ID", "")
    self.LINKEDIN_CLIENT_SECRET: str = os.getenv("LINKEDIN_CLIENT_SECRET", "")

    # Brand Vision & Personality
    self.BRAND_VISION: str = (
        "To be the global benchmark for the decentralized economy, empowering enterprises to dominate the future through the synergy of intelligent innovation and strategic narrative that accelerates capital acquisition and sustainable market scale."
    )
    self.BRAND_MISSION: str = (
        "To empower startups and enterprises with intelligent technology growth strategies, and fundraising support that drive scalable success."
    )
    self.BRAND_STATEMENT: str = (
        "We serve as the definitive institutional benchmark for the decentralized economy, guiding enterprises toward market leadership through a precise alignment of intelligent technology and sophisticated narrative strategy. Driven by an unwavering market confidence and calculated foresight, we equip startups and corporations with the frameworks necessary to accelerate capital acquisition and command sustainable scale. Our communication reflects the absolute gravitas of an industry authority, transforming forward-looking vision into structured commercial dominance."
    )
    self.BRAND_PERSONALITY: str = (
        "Sophisticated + Confident + Visionary + Creative (Strategic)"
    )


def get_all_env_vars() -> dict:
  """Reads all raw key-value pairs from .env file."""
  if not os.path.exists(ENV_FILE_PATH):
    return {}
  return dotenv_values(ENV_FILE_PATH)


def update_env_vars(updates: dict) -> bool:
  """Updates specified key-value pairs in .env file, updates os.environ, and reloads config."""
  try:
    if not os.path.exists(ENV_FILE_PATH):
      with open(ENV_FILE_PATH, "w", encoding="utf-8") as f:
        pass

    for key, val in updates.items():
      set_key(ENV_FILE_PATH, key, str(val))
      os.environ[key] = str(val)

    # Dynamically hot-reload global config instance with the new variables
    config.reload()
    return True
  except Exception as e:
    print(f"Error updating .env: {e}")
    return False


# Singleton config instance
config = Config()