import email
from email.header import decode_header
import imaplib
import os
import re
from typing import Dict, List, Optional
from bs4 import BeautifulSoup


class SelfEmailScraper:

  def __init__(
      self,
      host: Optional[str] = None,
      user: Optional[str] = None,
      password: Optional[str] = None,
  ):
    self.host = host or os.getenv("EMAIL_HOST", "imap.gmail.com")
    self.user = user or os.getenv("EMAIL_USER", "")
    self.password = password or os.getenv("EMAIL_PASSWORD", "")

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

  def _extract_body(self, msg: email.message.Message) -> Dict[str, str]:
    text_content = ""
    html_content = ""

    if msg.is_multipart():
      for part in msg.walk():
        content_type = part.get_content_type()
        content_disposition = str(part.get("Content-Disposition"))

        if "attachment" in content_disposition:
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

    # If only HTML exists, strip tags using BeautifulSoup
    if not text_content and html_content:
      soup = BeautifulSoup(html_content, "html.parser")
      # Drop script and style elements
      for element in soup(["script", "style", "head", "title", "meta"]):
        element.decompose()
      text_content = soup.get_text(separator="\n").strip()

    # Extract any shared web URLs in the email text
    urls = re.findall(
        r"https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+[^\s]*",
        text_content or html_content,
    )

    return {
        "text": text_content.strip(),
        "html": html_content.strip(),
        "extracted_urls": list(set(urls)),
    }

  def fetch_self_emails(
      self,
      mark_as_read: bool = True,
      subject_tag: Optional[str] = None,
  ) -> List[Dict]:
    """Scrapes unseen emails sent by the user to themselves."""
    if not self.user or not self.password:
      raise ValueError("Email credentials not properly configured.")

    results = []
    mail = imaplib.IMAP4_SSL(self.host)
    mail.login(self.user, self.password)
    mail.select("INBOX")

    # Search criteria: UNSEEN + sent FROM the user email
    search_query = f'(UNSEEN FROM "{self.user}")'
    if subject_tag:
      search_query = f'(UNSEEN FROM "{self.user}" SUBJECT "{subject_tag}")'

    status, messages = mail.search(None, search_query)
    if status != "OK" or not messages[0]:
      mail.logout()
      return results

    email_ids = messages[0].split()

    for mail_id in email_ids:
      status, msg_data = mail.fetch(mail_id, "(RFC822)")
      if status != "OK":
        continue

      raw_email = msg_data[0][1]
      msg = email.message_from_bytes(raw_email)

      subject = self._clean_header(msg.get("Subject"))
      sender = self._clean_header(msg.get("From"))
      date_sent = self._clean_header(msg.get("Date"))

      body_data = self._extract_body(msg)

      parsed_record = {
          "id": mail_id.decode("utf-8"),
          "subject": subject,
          "sender": sender,
          "date": date_sent,
          "content": body_data["text"],
          "urls": body_data["extracted_urls"],
      }
      results.append(parsed_record)

      if not mark_as_read:
        # Revert to UNSEEN if we don't want to mark it as read immediately
        mail.store(mail_id, "-FLAGS", "\\Seen")

    mail.logout()
    return results