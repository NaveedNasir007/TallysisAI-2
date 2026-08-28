from datetime import datetime
import email
from email.header import decode_header
from email.message import Message
import imaplib
import json
import os
import re
from typing import Any, Dict, List, Optional
from bs4 import BeautifulSoup
from tallysis.core.storage import ArticleModel, storage

import uuid

class SelfEmailScraper:

  def __init__(
      self,
      host: Optional[str] = None,
      user: Optional[str] = None,
      password: Optional[str] = None,
      history_file: str = "processed_emails.json",
  ):
    self.host = host or os.getenv("EMAIL_HOST", "imap.gmail.com")
    self.user = user or os.getenv("EMAIL_USER", "")
    self.password = password or os.getenv("EMAIL_PASSWORD", "")
    self.history_file = history_file
    self.processed_ids = self._load_processed_ids()

  def _load_processed_ids(self) -> set:
    if os.path.exists(self.history_file):
      try:
        with open(self.history_file, "r", encoding="utf-8") as f:
          return set(json.load(f))
      except Exception:
        return set()
    return set()

  def _save_processed_ids(self):
    with open(self.history_file, "w", encoding="utf-8") as f:
      json.dump(list(self.processed_ids), f, indent=2)

  def _clean_header(self, text: Optional[str]) -> str:
    if not text:
      return ""
    decoded_list = decode_header(text)
    header_parts = []
    for content, encoding in decoded_list:
      if isinstance(content, bytes):
        header_parts.append(
            content.decode(encoding or "utf-8", errors="ignore")
        )
      else:
        header_parts.append(str(content))
    return "".join(header_parts)

  def _extract_plain_text(self, msg: Message) -> str:
    text_content = ""
    html_content = ""

    if msg.is_multipart():
      for part in msg.walk():
        content_type = part.get_content_type()
        if "attachment" in str(part.get("Content-Disposition")):
          continue
        payload = part.get_payload(decode=True)
        if not payload:
          continue
        charset = part.get_content_charset() or "utf-8"
        decoded = payload.decode(charset, errors="ignore")
        if content_type == "text/plain":
          text_content += decoded
        elif content_type == "text/html":
          html_content += decoded
    else:
      payload = msg.get_payload(decode=True)
      if payload:
        charset = msg.get_content_charset() or "utf-8"
        decoded = payload.decode(charset, errors="ignore")
        if msg.get_content_type() == "text/html":
          html_content = decoded
        else:
          text_content = decoded

    if not text_content and html_content:
      soup = BeautifulSoup(html_content, "html.parser")
      for tag in soup(
          ["script", "style", "head", "title", "meta", "noscript"]
      ):
        tag.decompose()
      text_content = soup.get_text(separator="\n").strip()

    return text_content.strip()

  def _split_variants(self, text: str) -> List[Dict[str, str]]:
    """Splits raw email text by 'Variant X' or separator lines."""
    # Split by 'Variant 1', 'Variant 2', 'Variant 3'
    chunks = re.split(r"Variant\s+\d+", text, flags=re.IGNORECASE)
    variants = []

    for chunk in chunks:
      clean_chunk = chunk.replace("=", "").strip()
      if len(clean_chunk) > 40:  # Valid post variant length
        lines = [l.strip() for l in clean_chunk.split("\n") if l.strip()]
        hook = lines[0] if lines else "Email Variant"
        variants.append({"hook": hook, "post": clean_chunk})

    # Fallback if no explicit 'Variant X' keyword found
    if not variants and len(text.strip()) > 40:
      variants.append(
          {"hook": text.strip().split("\n")[0][:80], "post": text.strip()}
      )

    return variants

  def fetch_and_save_emails(self) -> int:
    if not self.user or not self.password:
      print("Email credentials missing in .env")
      return 0

    mail = imaplib.IMAP4_SSL(self.host)
    mail.login(self.user, self.password)
    mail.select("INBOX")

    status, messages = mail.search(None, f'(HEADER From "{self.user}")')
    if status != "OK" or not messages[0]:
      status, messages = mail.search(None, f'(FROM "{self.user}")')

    if status != "OK" or not messages[0]:
      mail.logout()
      return 0

    email_ids = messages[0].split()
    saved_count = 0
    session = storage.Session()

    try:
      for mail_id in email_ids:
        unique_msg_id = ""
        try:
          status, header_data = mail.fetch(
              mail_id, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT DATE FROM)])"
          )
          if status == "OK" and header_data and header_data[0]:
            raw_headers = header_data[0][1]
            if raw_headers:
              header_msg = email.message_from_bytes(raw_headers)
              unique_msg_id = header_msg.get("Message-ID", "").strip()
        except Exception:
          pass

        if not unique_msg_id:
          unique_msg_id = mail_id.decode("utf-8")

        if unique_msg_id in self.processed_ids:
          continue

        status, msg_data = mail.fetch(mail_id, "(RFC822)")
        if status != "OK":
          continue

        raw_email = msg_data[0][1]
        msg = email.message_from_bytes(raw_email)

        subject = self._clean_header(msg.get("Subject")) or "Email Ingest"
        date_sent = self._clean_header(msg.get("Date")) or datetime.utcnow().isoformat()
        body_text = self._extract_plain_text(msg)

        parsed_variants = self._split_variants(body_text)

        canonical_url = f"email://{unique_msg_id.replace('<', '').replace('>', '')[:60]}"

        db_article = ArticleModel(
            id=str(uuid.uuid4()),
            canonical_url=canonical_url,
            website="Email Ingestion",
            category="Email Ingest",
            title=subject,
            author=self.user,
            published_date=date_sent,
            reading_time="2 min",
            summary=body_text[:300] + "...",
            content=body_text,
            tags=["Email", "LinkedIn"],
            scraped_at=datetime.utcnow().isoformat(),
            ai_summary=body_text,
            ai_variants=parsed_variants,
        )

        session.merge(db_article)
        session.commit()

        self.processed_ids.add(unique_msg_id)
        saved_count += 1

      self._save_processed_ids()
    except Exception as e:
      session.rollback()
      print(f"Error during email processing: {e}")
      raise e
    finally:
      session.close()
      mail.logout()

    return saved_count