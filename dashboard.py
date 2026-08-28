from collections import Counter
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import uuid

import pandas as pd
import requests
from sqlalchemy import text
import streamlit as st
from tallysis.core.ai import ai_pipeline
from tallysis.core.config import config, get_all_env_vars, update_env_vars
from tallysis.core.database import SessionLocal
from tallysis.core.models import Article, ScrapingProfile, WebsiteConfig
from tallysis.core.storage import AIBatchResultModel, ArticleModel, storage

# --- Page Configuration ---
st.set_page_config(page_title="Tallysis AI Dashboard", layout="wide")

# SYSTEM HEALTH CHECK & ONBOARDING VALIDATOR

def check_system_health():
  """Inspects the environment and database to identify missing setup requirements."""
  issues = []

  # 1. Check Gemini API Key
  if not config.GEMINI_API_KEY or not config.GEMINI_API_KEY.strip():
    issues.append({
        "level": "error",
        "title": "Missing Gemini API Key",
        "message": (
            "Gemini API key is not configured. AI batch evaluation and content"
            " generation will be disabled."
        ),
        "target_tab": "⚙️ System Configuration",
    })

  # 2. Check Scraping Profiles
  profiles = storage.get_profiles()
  active_profile = storage.get_active_profile()
  if not profiles:
    issues.append({
        "level": "error",
        "title": "No Scraping Profile Found",
        "message": (
            "No scraping profiles exist. The scrapers need target keywords and"
            " rules to filter content."
        ),
        "target_tab": "🎯 Scraping Profiles",
    })
  elif not active_profile:
    issues.append({
        "level": "warning",
        "title": "No Active Profile Selected",
        "message": (
            "Scraping profiles exist, but none is set as 'Active'. Please"
            " activate one."
        ),
        "target_tab": "🎯 Scraping Profiles",
    })

  # 3. Check Target Websites
  websites = storage.get_websites()
  if not websites:
    issues.append({
        "level": "info",
        "title": "No Dynamic Target Websites",
        "message": (
            "No custom websites configured in Tab 3 (using default BBC &"
            " TechCrunch)."
        ),
        "target_tab": "🌐 Target Websites",
    })

  return issues


# Define Setup Dialog Modal
@st.dialog("⚠️ Action Required: Initial Setup & Configuration")
def show_setup_dialog(issues):
  st.markdown(
      "### Welcome to Tallysis AI!\nIt looks like this instance needs initial"
      " setup before running full pipelines:"
  )

  for issue in issues:
    if issue["level"] == "error":
      st.error(f"**{issue['title']}**: {issue['message']}")
    elif issue["level"] == "warning":
      st.warning(f"**{issue['title']}**: {issue['message']}")
    else:
      st.info(f"**{issue['title']}**: {issue['message']}")

  st.markdown("---")
  st.markdown(
      "👉 **Please configure the missing items in the tabs below to continue.**"
  )
  if st.button("Let me configure", use_container_width=True):
    st.session_state["dismissed_setup_dialog"] = True
    st.rerun()


# Execute Health Check
system_issues = check_system_health()
has_blocking_errors = any(i["level"] == "error" for i in system_issues)

# Trigger Popup Dialog on First Load if Errors Exist
if system_issues and not st.session_state.get("dismissed_setup_dialog", False):
  show_setup_dialog(system_issues)

# MAIN LAYOUT

st.title("Tallysis AI Automation Dashboard")

# MAIN PAGE TOP BANNER
if system_issues:
  for issue in system_issues:
    if issue["level"] == "error":
      st.error(f"⚠️ **{issue['title']}**: {issue['message']}")
    elif issue["level"] == "warning":
      st.warning(f"⚡ **{issue['title']}**: {issue['message']}")

# --- Sidebar Controls & Configuration ---
st.sidebar.header("Controls")

if has_blocking_errors:
  st.sidebar.error("🚨 Setup Incomplete")
  for issue in system_issues:
    if issue["level"] == "error":
      st.sidebar.caption(f"❌ {issue['title']}")
else:
  st.sidebar.success("✅ System Ready")

run_pipeline_clicked = st.sidebar.button(
    "🚀 Run Scraper Pipeline Now",
    disabled=has_blocking_errors,
    help="Fix required errors before running the pipeline" if has_blocking_errors else "Run pipeline now",
    use_container_width=True,
)

if run_pipeline_clicked:
  st.sidebar.info("Starting pipeline in background...")
  try:
    subprocess.Popen(["python", "main.py"])
    st.sidebar.success("Pipeline started! Check logs for progress.")
  except Exception as e:
    st.sidebar.error(f"Error starting pipeline: {e}")

if has_blocking_errors:
  st.sidebar.info("💡 Set your API Key and Scraping Profile in the Configuration tab to unlock pipeline runs.")

st.sidebar.markdown("---")

ai_status = (
    "🟢 Configured"
    if getattr(config, "GEMINI_API_KEY", None)
    else "🔴 Not Configured"
)
st.sidebar.write(f"Gemini AI: {ai_status}")

AUTOMATION_WEBHOOK_URL = getattr(config, "N8N_WEBHOOK_URL", None)
N8N_WEBHOOK_URL = (
    "http://localhost:5678/webhook/17f5cf65-f701-4025-b612-828d5e491b56"
)

tabs = st.tabs([
    "Dashboard",
    "Scraped Articles",
    "Scraping Profiles",
    "Websites",
    "AI Suggestions",
    "Email Ingest",
    "Execution Reports",
    "System Logs",
    "Configuration",
])

# Tab -1: System & Environment Configuration

with tabs[-1]:
  st.header("⚙️ Global System & Environment Configuration")
  
  # Fetch current values from .env
  env_data = get_all_env_vars()
  stored_pin = env_data.get("APP_SECURE_PIN", "").strip()

  # Initialize session state for lock/unlock
  if "config_unlocked" not in st.session_state:
    st.session_state.config_unlocked = False

  # STATE 1: First time - Set PIN
  if not stored_pin:
    st.info("🔒 Secure Your Settings: Please create a PIN to protect this tab.")
    with st.form("set_pin_form"):
      new_pin = st.text_input("Create a PIN", type="password")
      confirm_pin = st.text_input("Confirm PIN", type="password")
      submit_pin = st.form_submit_button("Set PIN", use_container_width=True)
      
      if submit_pin:
        if new_pin and new_pin == confirm_pin:
          update_env_vars({"APP_SECURE_PIN": new_pin})
          st.session_state.config_unlocked = True
          st.success("PIN set successfully! Unlocking...")
          st.rerun()
        else:
          st.error("PINs do not match or are empty. Try again.")

  # STATE 2: Locked - Require PIN
  elif not st.session_state.config_unlocked:
    st.warning("🔒 Configuration tab is locked.")
    with st.form("unlock_form"):
      entered_pin = st.text_input("Enter your PIN to unlock", type="password")
      unlock_submitted = st.form_submit_button("Unlock Config", use_container_width=True)
      
      if unlock_submitted:
        if entered_pin == stored_pin:
          st.session_state.config_unlocked = True
          st.rerun()
        else:
          st.error("Incorrect PIN. Access denied.")

  # STATE 3: Unlocked - Show full settings
  else:
    # Option to manually lock the tab again
    col_title, col_lock = st.columns([4, 1])
    with col_title:
      st.caption(
          "Update your API keys, database paths, and third-party credentials"
      )
    with col_lock:
      if st.button("🔒 Lock Settings", use_container_width=True):
        st.session_state.config_unlocked = False
        st.rerun()
        
    st.divider()

    # Quick Onboarding 
    with st.expander("✨ First Time Setup", expanded=has_blocking_errors):
      st.write(
          "Fill in the essential fields below to initialize your fresh clone:"
      )
      with st.form("quick_init_form"):
        quick_api_key = st.text_input(
            "Gemini API Key",
            value=getattr(config, "GEMINI_API_KEY", ""),
            type="password",
            placeholder="AIzaSy...",
        )
        quick_profile_name = st.text_input(
            "Default Scraping Profile Name", value="Tech & AI Operator"
        )
        quick_keywords = st.text_area(
            "Keywords (comma separated)",
            value=(
                "AI, LLM, startups, venture capital, SaaS, automation, founders"
            ),
        )

        init_submitted = st.form_submit_button(
            "⚡ Save & Initialize Project", use_container_width=True
        )
        if init_submitted:
          # 1. Save API Key to .env
          update_env_vars({"GEMINI_API_KEY": quick_api_key.strip()})

          # 2. Create and activate default profile if none exists
          if not storage.get_profiles():
            kw_list = [
                k.strip() for k in quick_keywords.split(",") if k.strip()
            ]
            new_prof = ScrapingProfile(
                id=str(uuid.uuid4()),
                name=quick_profile_name.strip(),
                keywords=kw_list,
                categories=["Technology", "Business"],
                min_score_threshold=7,
                is_active=True,
            )
            storage.save_profile(new_prof)

          st.success("🎉 Project initialized successfully! Reloading...")
          st.session_state["dismissed_setup_dialog"] = True
          st.rerun()

    with st.form("env_config_form"):
      # 1. AI & LLM Settings
      st.subheader("🤖 AI Engine & Model Settings")
      col_ai1, col_ai2 = st.columns(2)
      with col_ai1:
        gemini_api_key = st.text_input(
            "Gemini API Key",
            value=env_data.get("GEMINI_API_KEY", ""),
            type="password",
            help="Google AI Studio Gemini API Key",
        )
      with col_ai2:
        gemini_model = st.selectbox(
            "Gemini Model",
            options=[
                "gemini-3.6-flash",
                "gemini-2.5-flash",
                "gemini-2.5-pro",
                "gemini-1.5-flash",
                "gemini-1.5-pro",
            ],
            index=0
            if env_data.get("GEMINI_MODEL") not in ["gemini-3.6-flash"]
            else 1,
            help="Model used for batch evaluations and re-writing",
        )

      enable_indiv_ai = st.checkbox(
          "Enable Individual Article AI Rewriting",
          value=env_data.get("ENABLE_INDIVIDUAL_AI_PROCESSING", "False").lower()
          == "true",
          help=(
              "If unchecked, saves API tokens by only running batch evaluation."
          ),
      )

      st.divider()

      # 2. Database & File Paths
      st.subheader("📁 Database & Storage Paths")
      col_db1, col_db2 = st.columns(2)
      with col_db1:
        database_url = st.text_input(
            "Database Connection URL",
            value=env_data.get(
                "DATABASE_URL", "sqlite:///data/tallysis.db"
            ),
        )
      with col_db2:
        output_dir = st.text_input(
            "Reports Output Directory",
            value=env_data.get("OUTPUT_DIR", "./output"),
        )

      log_file_path = st.text_input(
          "Log File Path",
          value=env_data.get("LOG_FILE_PATH", "logs/tallysis.log"),
      )

      st.divider()

      # 3. Gmail IMAP Settings
      st.subheader("📧 Gmail Ingestion (IMAP)")
      col_mail1, col_mail2, col_mail3 = st.columns(3)
      with col_mail1:
        email_host = st.text_input(
            "Email IMAP Host",
            value=env_data.get("EMAIL_HOST", "imap.gmail.com"),
        )
      with col_mail2:
        email_user = st.text_input(
            "Email Address",
            value=env_data.get("EMAIL_USER", ""),
        )
      with col_mail3:
        email_password = st.text_input(
            "App Password",
            value=env_data.get("EMAIL_PASSWORD", ""),
            type="password",
            help="Google 16-character App Password for IMAP access",
        )

      st.divider()

      # 4. Webhooks & Social Integrations
      st.subheader("🌐 Webhooks & LinkedIn Automation")
      n8n_webhook_url = st.text_input(
          "Automation Webhook URL",
          value=env_data.get("N8N_WEBHOOK_URL", ""),
          placeholder="http://localhost:5678/webhook/...",
      )

      col_li1, col_li2 = st.columns(2)
      with col_li1:
        linkedin_client_id = st.text_input(
            "LinkedIn Client ID",
            value=env_data.get("LINKEDIN_CLIENT_ID", ""),
        )
      with col_li2:
        linkedin_client_secret = st.text_input(
            "LinkedIn Client Secret",
            value=env_data.get("LINKEDIN_CLIENT_SECRET", ""),
            type="password",
        )

      st.markdown("<br>", unsafe_allow_html=True)
      save_submitted = st.form_submit_button(
          "💾 Save All Settings", use_container_width=True
      )

      if save_submitted:
        updated_payload = {
            "GEMINI_API_KEY": gemini_api_key.strip(),
            "GEMINI_MODEL": gemini_model.strip(),
            "ENABLE_INDIVIDUAL_AI_PROCESSING": str(enable_indiv_ai),
            "DATABASE_URL": database_url.strip(),
            "OUTPUT_DIR": output_dir.strip(),
            "LOG_FILE_PATH": log_file_path.strip(),
            "EMAIL_HOST": email_host.strip(),
            "EMAIL_USER": email_user.strip(),
            "EMAIL_PASSWORD": email_password.strip(),
            "N8N_WEBHOOK_URL": n8n_webhook_url.strip(),
            "LINKEDIN_CLIENT_ID": linkedin_client_id.strip(),
            "LINKEDIN_CLIENT_SECRET": linkedin_client_secret.strip(),
        }

        success = update_env_vars(updated_payload)
        if success:
          st.success(
              "✅ All settings have been updated successfully!"
          )
          st.rerun()
        else:
          st.error(
              "❌ Failed to write updates. Please check file permissions."
          )

# TAB 0: DASHBOARD OVERVIEW

with tabs[0]:
  st.header("System Overview")

  articles = storage.get_all_articles()
  profiles = storage.get_profiles()
  websites = storage.get_websites()

  total_articles = len(articles)
  ai_processed = sum(1 for a in articles if getattr(a, "ai_summary", None))
  active_websites = sum(1 for w in websites if getattr(w, "is_active", True))

  col1, col2, col3, col4 = st.columns(4)
  col1.metric("Total Scraped Articles", total_articles)
  col2.metric("Active Scrapers", active_websites)
  col3.metric("Scraping Profiles", len(profiles))
  col4.metric("AI Processed Articles", ai_processed)

  st.markdown("---")
  if total_articles > 0:
    st.subheader("Articles by Source")
    source_counts = (
        pd.Series([a.website for a in articles]).value_counts().reset_index()
    )
    source_counts.columns = ["Source", "Articles Count"]
    st.dataframe(source_counts, hide_index=True, use_container_width=True)

# TAB 1: SCRAPED ARTICLES & PUBLISHING

with tabs[1]:
  st.header("Scraped Articles & Publishing")

  articles = storage.get_all_articles()
  if not articles:
    st.info("No articles in database yet.")
  else:
    df = pd.DataFrame([{
        "Website": a.website,
        "Title": a.title,
        "Author": getattr(a, "author", "Unknown"),
        "Date": a.published_date,
        "URL": getattr(a, "canonical_url", ""),
        "Status": getattr(a, "publishing_status", "draft").upper(),
        "AI Ready": "✅" if getattr(a, "ai_summary", None) else "❌",
    } for a in articles])

    event = st.dataframe(
        df,
        use_container_width=True,
        on_select="rerun",
        selection_mode="single-row",
        hide_index=True,
    )

    selected_rows = event.selection.rows
    selected_index = selected_rows[0] if selected_rows else 0
    selected_article = articles[selected_index]

    st.divider()
    st.subheader("Article Viewer")

    st.markdown(f"### {selected_article.title}")
    st.markdown(
        f"**By {getattr(selected_article, 'author', 'Unknown')} on"
        f" {selected_article.published_date} | {selected_article.website}**"
    )
    st.markdown(
        f"[Original Link]({getattr(selected_article, 'canonical_url', '#')})"
    )

    col1, col2 = st.columns(2)

    with col1:
      st.markdown("#### Original Content")
      st.text_area(
          "Content",
          selected_article.content,
          height=400,
          disabled=True,
          key=f"content_{selected_index}",
      )

    with col2:
      st.markdown("#### AI Output")
      ai_summary = getattr(selected_article, "ai_summary", None)
      ai_variants = getattr(selected_article, "ai_variants", None)

      if ai_summary:
        st.info(f"**Brand Summary:**\n{ai_summary}")

        if ai_variants:
          st.markdown("**Social Variants:**")

          status = getattr(selected_article, "publishing_status", "draft")

          # Status Badge & Cancel Action
          if status == "queued":
            col_status, col_cancel = st.columns([3, 1])
            with col_status:
              st.warning("⏳ Status: Queued for publishing...")
            with col_cancel:
              if st.button("❌ Cancel", key=f"cancel_{selected_index}"):
                with SessionLocal() as db:
                  try:
                    sql = text("""
                                        UPDATE articles 
                                        SET publishing_status = 'draft', 
                                            selected_variant = NULL, 
                                            queued_at = NULL 
                                        WHERE canonical_url = :url OR title = :title
                                    """)
                    db.execute(
                        sql,
                        {
                            "url": getattr(
                                selected_article, "canonical_url", ""
                            ),
                            "title": getattr(selected_article, "title", ""),
                        },
                    )
                    db.commit()

                    setattr(selected_article, "publishing_status", "draft")
                    setattr(selected_article, "selected_variant", None)

                    st.toast("Publishing request cancelled!", icon="↩️")
                    st.rerun()
                  except Exception as e:
                    db.rollback()
                    st.error(f"Failed to cancel queue: {e}")

          elif status == "published":
            st.success("✅ Status: Published to Social Media!")
          elif status == "failed":
            st.error(
                "❌ Status: Failed -"
                f" {getattr(selected_article, 'error_log', 'Unknown Error')}"
            )
          else:
            st.caption("Status: Draft")

          # Display Social Post Variants
          for i, variant in enumerate(ai_variants, 1):
            with st.container(border=True):
              st.markdown(f"**Variant {i}:**")
              st.write(variant)

              if status not in ("queued", "published"):
                if st.button(
                    f"🚀 Queue Variant {i} for Publishing",
                    key=f"queue_{selected_index}_{i}",
                ):
                  with SessionLocal() as db:
                    try:
                      sql = text("""
                                            UPDATE articles 
                                            SET publishing_status = :status_val, 
                                                selected_variant = :variant_val, 
                                                queued_at = :queued_at 
                                            WHERE canonical_url = :url OR title = :title
                                        """)
                      db.execute(
                          sql,
                          {
                              "status_val": "queued",
                              "variant_val": (
                                  variant
                                  if isinstance(variant, str)
                                  else str(variant)
                              ),
                              "queued_at": datetime.now(timezone.utc),
                              "url": getattr(
                                  selected_article, "canonical_url", ""
                              ),
                              "title": getattr(selected_article, "title", ""),
                          },
                      )
                      db.commit()

                      setattr(selected_article, "publishing_status", "queued")
                      setattr(selected_article, "selected_variant", variant)

                      payload = {
                          "article_title": selected_article.title,
                          "article_url": getattr(
                              selected_article, "canonical_url", ""
                          ),
                          "variant_text": variant,
                          "variant_id": i,
                      }

                      try:
                        requests.post(
                            AUTOMATION_WEBHOOK_URL, json=payload, timeout=5
                        )
                        st.toast(
                            f"Variant {i} queued & sent to Automation"
                            " platform!",
                            icon="🚀",
                        )
                      except Exception as webhook_err:
                        st.toast(
                            "Queued in DB (Webhook notice:"
                            f" {webhook_err})",
                            icon="⚠️",
                        )

                      st.rerun()
                    except Exception as e:
                      db.rollback()
                      st.error(f"Database update failed: {e}")
      else:
        st.warning("This article has not been processed by AI yet.")

# TAB 2: SCRAPING PROFILES

with tabs[2]:
  st.header("⚙️ Manage Scraping Profiles")
  profiles = storage.get_profiles()

  if "editing_profile_id" not in st.session_state:
    st.session_state.editing_profile_id = None

  if profiles:
    st.subheader("Existing Profiles")
    for p in profiles:
      is_active = getattr(p, "is_active", False)

      with st.container(border=True):
        col_info, col_actions = st.columns([3, 1])

        with col_info:
          title_suffix = (
              " 🟢 (ACTIVE RUNNING PROFILE)" if is_active else ""
          )
          st.markdown(f"### {p.name}{title_suffix}")
          st.write(f"**Keywords:** {', '.join(p.keywords)}")
          st.write(f"**Categories:** {', '.join(p.categories)}")
          st.write(f"**Min AI Score Threshold:** {p.min_score_threshold}/10")

        with col_actions:
          if not is_active:
            if st.button("⚡ Set Active", key=f"activate_{p.id}"):
              storage.set_active_profile(p.id)
              st.toast(
                  f"'{p.name}' is now the active running profile!", icon="🟢"
              )
              st.rerun()

          if st.button("✏️ Edit", key=f"edit_{p.id}"):
            st.session_state.editing_profile_id = p.id
            st.rerun()

          if st.button("🗑️ Delete", key=f"delete_{p.id}"):
            storage.delete_profile(p.id)
            st.toast(f"Deleted profile: '{p.name}'", icon="🗑️")
            if st.session_state.editing_profile_id == p.id:
              st.session_state.editing_profile_id = None
            st.rerun()

  st.divider()

  editing_profile = None
  if st.session_state.editing_profile_id:
    editing_profile = next(
        (
            pr
            for pr in profiles
            if pr.id == st.session_state.editing_profile_id
        ),
        None,
    )

  form_title = (
      f"Edit Profile: '{editing_profile.name}'"
      if editing_profile
      else "Add New Profile"
  )
  st.subheader(form_title)

  default_name = editing_profile.name if editing_profile else "Tech & AI Focus"
  default_keywords = (
      ", ".join(editing_profile.keywords)
      if editing_profile
      else "AI, Machine Learning, LLM, Automation"
  )
  default_categories = (
      ", ".join(editing_profile.categories)
      if editing_profile
      else "Technology, Fintech"
  )
  default_score = editing_profile.min_score_threshold if editing_profile else 8
  default_active = (
      editing_profile.is_active if editing_profile else (len(profiles) == 0)
  )

  with st.form("profile_form"):
    p_name = st.text_input("Profile Name", default_name)
    p_keywords = st.text_input("Keywords (comma separated)", default_keywords)
    p_categories = st.text_input(
        "Categories (comma separated)", default_categories
    )
    p_score = st.slider("Min Acceptable AI Score", 1, 10, default_score)
    p_set_active = st.checkbox(
        "Set as Active Running Profile", value=default_active
    )

    col_submit, col_cancel = st.columns([1, 1])
    with col_submit:
      submit_label = (
          "Update Profile" if editing_profile else "Save Profile"
      )
      if st.form_submit_button(submit_label):
        profile_id = (
            editing_profile.id if editing_profile else str(uuid.uuid4())
        )

        updated_profile = ScrapingProfile(
            id=profile_id,
            name=p_name,
            keywords=[k.strip() for k in p_keywords.split(",") if k.strip()],
            categories=[
                c.strip() for c in p_categories.split(",") if c.strip()
            ],
            min_score_threshold=p_score,
            is_active=p_set_active,
        )

        storage.save_profile(updated_profile)
        st.session_state.editing_profile_id = None
        st.success("Profile saved successfully!")
        st.rerun()

    with col_cancel:
      if editing_profile and st.form_submit_button("Cancel Edit"):
        st.session_state.editing_profile_id = None
        st.rerun()

# TAB 3: WEBSITES MANAGEMENT

with tabs[3]:
  st.header("Manage Target Websites")
  websites = storage.get_websites()

  if websites:
    st.subheader("Configured Website Scrapers")

    h_col1, h_col2, h_col3, h_col4, h_col5 = st.columns([2, 3, 3, 1, 1])
    h_col1.markdown("**Name**")
    h_col2.markdown("**Base URL**")
    h_col3.markdown("**Category URL**")
    h_col4.markdown("**Status**")
    h_col5.markdown("**Action**")
    st.divider()

    for ws in websites:
      col1, col2, col3, col4, col5 = st.columns([2, 3, 3, 1, 1])
      col1.write(ws.name)
      col2.write(ws.base_url)
      col3.write(ws.category_url)

      with col4:
        new_status = st.toggle(
            "Active" if ws.is_active else "Inactive",
            value=ws.is_active,
            key=f"toggle_ws_{ws.id}",
            label_visibility="visible",
        )

        if new_status != ws.is_active:
          ws.is_active = new_status
          storage.save_website(ws)
          st.toast(
              f"{ws.name} is now {'Active' if new_status else 'Inactive'}!",
              icon="✅",
          )
          st.rerun()

      with col5:
        if st.button("🗑️ Delete", key=f"delete_ws_{ws.id}"):
          storage.delete_website(ws.id)
          st.toast(f"Deleted {ws.name}!", icon="🗑️")
          st.rerun()
  else:
    st.info("No target websites added yet.")

  st.divider()
  st.subheader("Add New Website Scraper")
  with st.form("website_form"):
    w_name = st.text_input("Website Name", "")
    w_base = st.text_input("Base URL", "")
    w_cat = st.text_input("Category URL to Scrape", "")
    w_link = st.text_input("Link CSS Selector", "h3.post-title a")
    w_title = st.text_input("Title CSS Selector", "h1.main-title")
    w_content = st.text_input("Content CSS Selector", "div.article-content")
    w_active = st.checkbox("Active", value=True)

    if st.form_submit_button("Add Website"):
      if not w_name or not w_base:
        st.error("Website Name and Base URL are required.")
      else:
        ws = WebsiteConfig(
            id=str(uuid.uuid4()),
            name=w_name,
            base_url=w_base,
            category_url=w_cat,
            link_selector=w_link,
            title_selector=w_title,
            content_selector=w_content,
            is_active=w_active,
        )
        storage.save_website(ws)
        st.success("Website added!")
        st.rerun()

# TAB 4: AI SUGGESTIONS & BATCH EVALUATION

with tabs[4]:
  st.header("AI Daily Suggestions & Multi-Format Outputs")

  session = storage.Session()
  try:
    batches = (
        session.query(AIBatchResultModel)
        .order_by(AIBatchResultModel.date.desc())
        .all()
    )
  finally:
    session.close()

  if not batches:
    st.info(
        "No AI batch suggestions generated yet. Click 'Run Scraper Pipeline"
        " Now' in the sidebar to generate suggestions."
    )
  else:
    for batch_idx, batch in enumerate(batches):
      batch_date = (
          batch.date[:16].replace("T", " ") if "T" in batch.date else batch.date
      )
      
      # 1. Extract topics for the expander header
      recs = batch.recommended_articles or []
      topic_titles = [r.get("title", "Untitled") for r in recs if r.get("title")]
      # Making titles shorter for cleaner display
      short_titles = [t[:35] + "..." if len(t) > 35 else t for t in topic_titles]
      topics_str = f" | 📝 {' | '.join(short_titles)}" if short_titles else ""

      with st.expander(
          f"📅 Batch: {batch_date} | Quality Score: {batch.score}/10{topics_str}",
          expanded=(batch_idx == 0),
      ):
        st.markdown(f"**AI Content Director Reasoning:**\n_{batch.reasoning}_")
        st.markdown("---")

        for idx, rec in enumerate(recs, 1):
          rec_title = rec.get("title", "Untitled Article")
          rec_url = rec.get("url", "#")

          st.markdown(f"### #{idx} [{rec_title}]({rec_url})")
          st.caption(f"Category: {rec.get('category', 'General')}")
          st.info(f"**Summary:**\n{rec.get('brand_summary')}")

          col_li, col_yt = st.columns(2)

          with col_li:
            with st.container(border=True):
              st.markdown("#### 💼 LinkedIn Posts (3 Variants)")
              variants = (
                  rec.get("linkedin_variants")
                  or rec.get("variants")
                  or []
              )
              if isinstance(variants, list):
                for v_idx, variant in enumerate(variants, 1):
                  # 2. Make variants expandable for a cleaner look
                  with st.expander(f"✨ View Variant {v_idx}", expanded=False):
                    st.write(variant)

                    post_key = f"post_li_{batch.id}_{idx}_{v_idx}"
                    if st.button(
                        "🚀 Post to LinkedIn",
                        key=post_key,
                        use_container_width=True,
                    ):
                      payload = {
                          "platform": "linkedin",
                          "article_title": rec_title,
                          "article_url": rec_url,
                          "content": variant,
                          "variant_id": v_idx,
                          "batch_id": batch.id,
                          "posted_at": datetime.now(timezone.utc).isoformat(),
                      }
                      try:
                        res = requests.post(
                            N8N_WEBHOOK_URL, json=payload, timeout=8
                        )
                        if res.status_code in (200, 201, 202):
                          st.toast(
                              f"Variant {v_idx} sent to automation platform!",
                              icon="🚀",
                          )
                        else:
                          st.toast(f"Webhook status: {res.status_code}", icon="ℹ️")
                      except Exception as err:
                        st.toast(
                            f"Webhook connection error: {err}", icon="⚠️"
                        )
              else:
                with st.expander("✨ View Variants", expanded=False):
                  st.write(variants)

          with col_yt:
            with st.container(border=True):
              st.markdown("#### 🎬 YouTube Short Video Script")
              yt_script = rec.get("youtube_short_script")

              if isinstance(yt_script, dict) and yt_script:
                # Make script expandable to match LinkedIn's clean layout
                with st.expander("🎥 View Video Script", expanded=False):
                  st.markdown(f"**Title:** `{yt_script.get('title', 'N/A')}`")
                  st.markdown(
                      f"🪝 **Hook (0-5s):**\n_{yt_script.get('hook', 'N/A')}_"
                  )
                  st.markdown(
                      f"📝 **Body (5-45s):**\n{yt_script.get('body', 'N/A')}"
                  )
                  st.markdown(
                      f"📣 **CTA (45-60s):**\n**{yt_script.get('cta', 'N/A')}**"
                  )
              else:
                st.caption(
                    "Topic not suitable for a fast-paced short video script."
                )

          st.divider()

        regen_key = f"regen_btn_{batch.id}_{batch_idx}"
        if st.button("🔄 Regenerate Batch Recommendations", key=regen_key):
          st.info("Re-evaluating scraped articles with AI...")
          profiles = storage.get_profiles()
          if not profiles:
            st.error("No active profile found. Please create a profile first.")
          else:
            active_profile = profiles[0]
            all_articles = storage.get_all_articles()

            from tallysis.core.models import ArticleData

            article_objs = [
                ArticleData(
                    website=a.website,
                    category=getattr(a, "category", "") or "",
                    title=a.title,
                    url=getattr(a, "canonical_url", getattr(a, "url", "")),
                    author=getattr(a, "author", "Unknown") or "Unknown",
                    published_date=getattr(a, "published_date", "") or "",
                    reading_time=getattr(a, "reading_time", "") or "",
                    summary=getattr(a, "summary", "") or "",
                    content=a.content,
                    tags=getattr(a, "tags", []) or [],
                    image=getattr(a, "image", "") or "",
                    scraped_at=a.scraped_at or datetime.now(timezone.utc).isoformat(),
                    matched_keywords=getattr(a, "matched_keywords", []) or [],
                )
                for a in all_articles
                if getattr(a, "category", "") != "Email Ingest"
            ]

            if not article_objs:
              st.warning("No scraped articles found in database.")
            else:
              new_batch = ai_pipeline.evaluate_batch(
                  article_objs, active_profile
              )
              if new_batch:
                storage.save_batch_result(new_batch)
                st.success("Regenerated suggestions batch successfully!")
                st.rerun()
              else:
                st.error("Regeneration failed. Check logs.")

# TAB 5: EMAIL INGESTION

with tabs[5]:
  st.header("📧 Latest Ingested Email Post Variants")

  session = storage.Session()
  try:
    # Sort by scraped_at descending to correctly show the newest email
    latest_email = (
        session.query(ArticleModel)
        .filter(ArticleModel.category == "Email Ingest")
        .order_by(ArticleModel.scraped_at.desc())
        .first()
    )

    if not latest_email:
      st.info(
          "No ingested emails found yet. Make sure to run the pipeline or click"
          " 'Run Scraper Pipeline Now'."
      )
    else:
      st.subheader(f"📌 {latest_email.title}")
      st.caption(
          f"📅 Received: {latest_email.published_date} | Source:"
          f" {latest_email.author}"
      )
      st.divider()

      variants = latest_email.ai_variants or []

      if not variants:
        st.warning("No structured variants found in this email.")
        st.text_area(
            "Raw Content", latest_email.content, height=400, disabled=True
        )
      else:
        for idx, var in enumerate(variants, start=1):
          post_text = (
              var.get("post", "") if isinstance(var, dict) else str(var)
          )
          hook_text = (
              var.get("hook", f"Variant {idx}")
              if isinstance(var, dict)
              else f"Variant {idx}"
          )

          with st.container(border=True):
            st.markdown(f"### 📝 Variant {idx}")
            st.markdown(f"**Hook:** {hook_text}")

            selected_content = st.text_area(
                f"Content - Variant {idx}",
                value=post_text,
                height=400,
                key=f"email_var_text_{latest_email.id}_{idx}",
            )

            col1, col2 = st.columns([2, 5])
            with col1:
              post_btn_key = f"btn_email_post_{latest_email.id}_{idx}"
              if st.button(
                  f"🚀 Post Variant {idx} to LinkedIn",
                  key=post_btn_key,
                  use_container_width=True,
              ):
                payload = {
                    "platform": "linkedin",
                    "article_title": latest_email.title,
                    "article_url": latest_email.canonical_url,
                    "content": selected_content,
                    "variant_id": idx,
                    "source": "Email Ingest",
                    "posted_at": datetime.now(timezone.utc).isoformat(),
                }
                try:
                  res = requests.post(N8N_WEBHOOK_URL, json=payload, timeout=8)
                  if res.status_code in (200, 201, 202):
                    st.toast(
                        f"Variant {idx} successfully posted to LinkedIn via"
                        " automation platform!",
                        icon="🚀",
                    )
                  else:
                    st.toast(
                        f"Webhook responded with status: {res.status_code}",
                        icon="ℹ️",
                    )
                except Exception as ex:
                  st.toast(f"Webhook connection error: {ex}", icon="⚠️")

  finally:
    session.close()

# TAB 6: EXECUTION REPORTS

with tabs[6]:
  st.header("📊 Pipeline Execution Reports")
  reports_dir = getattr(config, "OUTPUT_DIR", "./output")

  if os.path.exists(reports_dir):
    report_files = sorted(
        [
            f
            for f in os.listdir(reports_dir)
            if f.startswith("report_") and f.endswith(".json")
        ],
        reverse=True,  # Shows newest reports first
    )

    if report_files:
      selected_report = st.selectbox(
          "Select Execution Run:",
          report_files,
          format_func=lambda x: x.replace("report_", "")
          .replace(".json", "")
          .replace("_", " "),
      )

      if selected_report:
        with open(os.path.join(reports_dir, selected_report), "r") as f:
          report = json.load(f)

        # 1. High-Level Summary Metrics
        st.subheader("Run Overview")
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Articles Discovered", report.get("total_discovered", 0))
        col2.metric("New Added to DB", report.get("new_added", 0))
        col3.metric("Emails Ingested", report.get("emails_ingested", 0))
        col4.metric("Duration", f"{report.get('duration_seconds', 0)}s")

        col5, col6, col7, col8 = st.columns(4)
        col5.metric("Skipped (Duplicates)", report.get("skipped", 0))
        col6.metric("Filtered Out", report.get("filtered_out", 0))
        col7.metric("Failed Articles", report.get("failed_articles", 0))
        col8.metric(
            "AI Quality Score",
            f"{report.get('ai_score', 'N/A')}/10"
            if report.get("ai_score")
            else "N/A",
        )

        st.divider()

        # 2. Execution Metadata Details
        st.subheader("Run Metadata")
        start_time = report.get("execution_start", "N/A").replace("T", " ")[:19]
        end_time = report.get("execution_end", "N/A").replace("T", " ")[:19]

        st.markdown(f"""
        - **Started At:** `{start_time}`
        - **Finished At:** `{end_time}`
        - **Websites Visited:** {', '.join(report.get('websites_visited', [])) or 'None'}
        - **Failed Website Scrapers:** `{report.get('failed_websites', 0)}`
        """)

        # 3. Website Breakdown Table
        website_reports = report.get("website_reports", {})
        if website_reports:
          st.subheader("Per-Website Breakdown")
          rows = []
          for site, details in website_reports.items():
            if isinstance(details, dict):
              rows.append({
                  "Website": site,
                  "Discovered": details.get("total_discovered", 0),
                  "New Added": details.get("new_added", 0),
                  "Skipped": details.get("skipped", 0),
                  "Filtered": details.get("filtered_out", 0),
                  "Failed": details.get("failed", 0),
                  "Status": "Error" if "error" in details else "Success",
              })
            else:
              rows.append({
                  "Website": site,
                  "Status": str(details),
              })

          if rows:
            st.dataframe(
                pd.DataFrame(rows), hide_index=True, use_container_width=True
            )

        # 4. Optional Raw JSON Viewer
        with st.expander("View Raw JSON Data"):
          st.json(report)

    else:
      st.info("No execution reports found in output directory.")
  else:
    st.info("Output directory does not exist.")

# TAB 7: SYSTEM LOGS

with tabs[7]:
  st.header("System Logs")
  log_path = getattr(config, "LOG_FILE_PATH", "app.log")
  if os.path.exists(log_path):
    with open(log_path, "r", encoding="utf-8") as f:
      lines = f.readlines()[-200:]
      log_content = "".join(lines)
      st.text_area(
          "Recent Logs (last 200 lines)", log_content, height=800, disabled=True
      )
  else:
    st.info("Log file not found.")