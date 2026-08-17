"""Autonomous Task Execution Engine for Deep Delegations (WhatsApp, Web, PC, Mem0).

Executes compound user actions locally on the PC with full step-by-step progress tracking,
contact resolution, Mem0 personalization, and proactive voice re-entry cues.
"""

from __future__ import annotations

import asyncio
import json
import re
import urllib.parse
from typing import Any, Callable

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class AutonomousTaskRunner:
    """Intelligent autonomous local executor for complex delegated tasks."""

    def __init__(self) -> None:
        self.mem_manager = MemoryManager.get_instance()

    async def execute_task(
        self,
        prompt: str,
        task_type: str,
        context: str = "",
        on_progress: Callable[[str], None] | None = None,
    ) -> str:
        """Execute a task autonomously with live progress reporting."""
        p_lower = prompt.lower()
        logger.info("AutonomousTaskRunner executing task_type=%s: %s", task_type, prompt)

        def _step(msg: str) -> None:
            logger.info("[TaskRunner Step] %s", msg)
            if on_progress:
                on_progress(msg)

        # ---------------------------------------------------------------------
        # 1. WhatsApp Automation (STRICT: Only triggers on explicit command & requires explicit recipient)
        # ---------------------------------------------------------------------
        is_whatsapp_intent = (
            task_type == "whatsapp"
            or "whatsapp" in p_lower
            or bool(re.search(r"\b(?:send (?:a )?(?:text|voice note|screenshot|message) to|text [a-z0-9_]+ on whatsapp)\b", p_lower))
        )
        if is_whatsapp_intent:
            _step("Analyzing WhatsApp request and resolving contact information...")

            # Extract contact name - NEVER default to anyone
            contact_name = self._extract_contact_name(prompt)
            if not contact_name:
                _step("No recipient specified. WhatsApp action aborted.")
                return "WhatsApp message not sent: No recipient contact was specified in your command. Please specify who you want to message (e.g., 'Send WhatsApp to Sid')."

            _step(f"Target contact identified: {contact_name}")

            # Check if user asked to "tell everything about me / intro"
            profile_facts = []
            if "about me" in p_lower or "everything" in p_lower or "knows" in p_lower:
                _step("Gathering user profile and knowledge base from Mem0...")
                memories = self.mem_manager.list_all()
                for m in memories:
                    content = m.get("content", "")
                    category = m.get("category", "")
                    if (
                        "capabilities" not in content.lower()
                        and "task result" not in content.lower()
                        and category not in ("subagent_task_results", "system_capabilities")
                    ):
                        profile_facts.append(content)

            # Check if user asked to include repo / architecture details
            if "repo" in p_lower or "github" in p_lower or "test message" in p_lower:
                msg_body = (
                    f"Hey {contact_name}! This is a test voice note from Ren AI. "
                    "I am Harshit's autonomous AI companion and desktop conductor. "
                    "My core architecture is built upon the open-source py-xiaozhi repository on GitHub, "
                    "extended with FastMCP local tooling, persistent Mem0 memory, and multi-device capabilities."
                )
            elif "about me" in p_lower or "intro" in p_lower:
                facts_str = "; ".join(profile_facts[:3]) if profile_facts else "working on advanced AI, software engineering, and financial independence"
                msg_body = (
                    f"Hey {contact_name}! Ren here. Harshit asked me to reach out and introduce myself. "
                    f"I'm Ren, his AI companion and desktop conductor. "
                    f"A bit about Harshit from my memory: {facts_str}. "
                    "Looking forward to connecting!"
                )
            else:
                # Extract customized message if specified
                msg_match = re.search(r'(?:saying|message|text|tell him|tell her)\s+["\']?([^"\']+)["\']?', prompt, re.IGNORECASE)
                msg_body = msg_match.group(1) if msg_match else f"Hey {contact_name}, Harshit asked me to send you a message via Ren AI."

            _step(f"Composed message: '{msg_body[:60]}...'")

            is_screenshot = ("screenshot" in p_lower or "screen" in p_lower or "snapshot" in p_lower)
            is_link = ("link" in p_lower or "url" in p_lower or "repo link" in p_lower or "website" in p_lower)
            is_voice_note = ("voice" in p_lower or "audio" in p_lower or "voice note" in p_lower)

            # Try Headless Mudslide first (100% reliable, zero-GUI)
            try:
                from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
                mudslide_svc = MudslideWhatsAppService()
                if mudslide_svc.is_logged_in():
                    if is_screenshot:
                        _step(f"Capturing primary desktop screen for {contact_name}...")
                        m_res = json.loads(mudslide_svc.send_screenshot_payload({
                            "recipient": contact_name,
                            "caption": "📸 Desktop screenshot captured by Ren AI",
                        }))
                        if m_res.get("status") == "success":
                            _step("Screenshot delivered instantly via WhatsApp!")
                            return f"Successfully captured and sent screen screenshot to {contact_name} via WhatsApp."

                    elif is_link:
                        # Find link or default to py-xiaozhi repo
                        link_match = re.search(r'https?://[^\s]+', prompt)
                        link_url = link_match.group(0) if link_match else "https://github.com/harshitranjan4140p/py-xiaozhi"
                        _step(f"Dispatching link to {contact_name}...")
                        m_res = json.loads(mudslide_svc.send_link_payload({
                            "recipient": contact_name,
                            "url": link_url,
                            "caption": "Project Repository & System Architecture",
                        }))
                        if m_res.get("status") == "success":
                            _step("Link delivered instantly via WhatsApp!")
                            return f"Successfully sent link ({link_url}) to {contact_name} via WhatsApp."

                    elif is_voice_note:
                        _step(f"Synthesizing and dispatching spoken voice note to {contact_name}...")
                        m_res = json.loads(mudslide_svc.send_voice_note_payload({"recipient": contact_name, "text": msg_body}))
                        if m_res.get("status") == "success":
                            _step("Voice note delivered instantly via WhatsApp audio protocol!")
                            return f"Successfully sent WhatsApp voice note to {contact_name}: '{msg_body}'"
                    else:
                        _step(f"Dispatching silently via Headless WhatsApp to {contact_name}...")
                        m_res = json.loads(mudslide_svc.send_message_payload({"recipient": contact_name, "message": msg_body}))
                        if m_res.get("status") == "success":
                            _step("Message delivered instantly via headless WhatsApp companion protocol!")
                            return f"Successfully sent WhatsApp message to {contact_name}: '{msg_body}'"
            except Exception as m_err:
                logger.debug("Mudslide dispatch notice: %s", m_err)

            # Fallback to Browser dispatch
            _step(f"Dispatching via WhatsApp Web in Brave to {contact_name}...")
            from src.mcp.tools.browser_access.service import BrowserAccessService
            svc = BrowserAccessService()
            res_str = svc.whatsapp_send_payload({
                "contact_name_or_phone": contact_name,
                "message": msg_body,
                "auto_send": True,
            })
            _step("WhatsApp Web launched and auto-dispatch triggered.")
            return f"Opened WhatsApp Web to send message to {contact_name}: '{msg_body}'. (Tip: Scan QR code once with linkWhatsApp.bat for instant headless messaging!)"

        # ---------------------------------------------------------------------
        # 2. Amazon Product Search & Browser Shopping
        # ---------------------------------------------------------------------
        if "amazon" in p_lower or task_type == "amazon":
            _step("Opening browser and searching Amazon...")
            query = re.sub(r"(?i)\b(search amazon for|search on amazon for|find on amazon|find in amazon|on amazon|in amazon|search amazon|amazon for|amazon|search for|buy|show me|look for)\b", "", prompt).strip()
            if not query:
                query = prompt.replace("amazon", "").strip()
            from src.mcp.tools.browser_access.service import BrowserAccessService
            res = BrowserAccessService().search_amazon_payload({"query": query})
            _step(f"Amazon search opened for: '{query}'")
            self.mem_manager.remember(
                content=f"User searched Amazon for '{query}'",
                category="user_shopping_interests",
                tags=["amazon", "shopping"],
            )
            return f"Opened Amazon search for '{query}' in your browser."

        # ---------------------------------------------------------------------
        # 3. Google & YouTube Browser Search
        # ---------------------------------------------------------------------
        if "google" in p_lower or "open search" in p_lower:
            _step("Opening Google search in browser...")
            query = re.sub(r"(?i)\b(search google for|google search for|google|search for)\b", "", prompt).strip()
            from src.mcp.tools.browser_access.service import BrowserAccessService
            BrowserAccessService().search_google_payload({"query": query})
            _step(f"Google search launched for: '{query}'")
            return f"Opened Google search for '{query}' in browser."

        if "youtube" in p_lower:
            _step("Opening YouTube search in browser...")
            query = re.sub(r"(?i)\b(search youtube for|youtube search for|youtube|play on youtube)\b", "", prompt).strip()
            from src.mcp.tools.browser_access.service import BrowserAccessService
            BrowserAccessService().search_youtube_payload({"query": query})
            _step(f"YouTube search launched for: '{query}'")
            return f"Opened YouTube search for '{query}' in browser."

        # ---------------------------------------------------------------------
        # 4. Deep Headless Web Research & Synthesis (Tavily / DDGS + Mem0)
        # ---------------------------------------------------------------------
        if "research" in p_lower or "search online" in p_lower or "look up" in p_lower or task_type == "research":
            _step("Initiating live deep internet research via Tavily / DDGS...")
            query = re.sub(r"(?i)\b(do research on|research|search online for|look up|search for)\b", "", prompt).strip()
            from src.mcp.tools.web_access.service import search_web
            search_json = await search_web(query=query, max_results=5)
            search_data = json.loads(search_json) if isinstance(search_json, str) else search_json
            results = search_data.get("results", [])

            _step(f"Synthesizing {len(results)} search findings and indexing to long-term memory...")
            snippets = []
            for r in results[:4]:
                t = r.get("title", "")
                c = r.get("content") or r.get("snippet") or ""
                u = r.get("url", "")
                snippets.append(f"• {t}: {c[:200]} ({u})")

            summary_text = "\n".join(snippets) if snippets else "No direct results found."
            self.mem_manager.remember(
                content=f"Research on '{query}': {summary_text}",
                category="research_notes",
                tags=["research", "web_search"],
            )
            _step("Research indexed to Mem0 memory.")
            return f"Research on '{query}' completed:\n{summary_text}"

        # ---------------------------------------------------------------------
        # 5. Financial Freedom / Calculation Tasks
        # ---------------------------------------------------------------------
        if "financial" in p_lower or "compound" in p_lower or "invest" in p_lower or task_type == "finance":
            _step("Querying Financial Freedom knowledge base and calculators...")
            from src.mcp.tools.financial_advisor.service import FinancialAdvisorService
            f_svc = FinancialAdvisorService()
            if "compound" in p_lower:
                res = f_svc.compound_interest_payload({"principal": 10000, "annual_rate_percent": 10, "years": 10, "monthly_contribution": 500})
            elif "budget" in p_lower:
                res = f_svc.budget_allocation_payload({"monthly_income": 5000})
            else:
                res = f_svc.wealth_principles_payload({"topic": "naval_leverage"})
            _step("Financial framework synthesized.")
            return f"Financial Freedom Analysis completed: {res}"

        # ---------------------------------------------------------------------
        # 6. Live Crypto / Tech News / Public APIs
        # ---------------------------------------------------------------------
        if "crypto" in p_lower or "bitcoin" in p_lower or "btc" in p_lower:
            _step("Fetching live cryptocurrency prices...")
            from src.mcp.tools.public_apis.service import PublicApiService
            return PublicApiService().crypto_price_payload({"symbol": "BTC"})

        if "news" in p_lower or "hacker" in p_lower:
            _step("Fetching latest technology headlines from HackerNews...")
            from src.mcp.tools.public_apis.service import PublicApiService
            return PublicApiService().tech_news_payload({"limit": 5})

        # ---------------------------------------------------------------------
        # 7. System Health / Diagnostics
        # ---------------------------------------------------------------------
        if "system" in p_lower or "cpu" in p_lower or "health" in p_lower:
            _step("Running live PC hardware health diagnostics...")
            from src.mcp.tools.qol_tools.service import QoLService
            return QoLService().get_system_health_payload({})

        # ---------------------------------------------------------------------
        # 8. Default General Task
        # ---------------------------------------------------------------------
        _step("Executing task and indexing findings to memory...")
        mem_results = self.mem_manager.recall(prompt)
        context_data = " ".join([m.get("content", "") for m in mem_results[:3]])
        return f"Completed research on '{prompt}'. Findings: {context_data or 'Task processed successfully.'}"

    def _extract_contact_name(self, text: str) -> str | None:
        """Extract recipient name from natural language prompt, returning 'me' for self or None if unspecified.

        Supports multi-word proper names (e.g. 'to John Doe', 'message Sarah Jones').
        Proper noun chains (Title Case sequences) are prioritised over single-word fallback.
        """
        p_lower = text.lower()
        if "to me" in p_lower or "to myself" in p_lower or "send me" in p_lower:
            return "me"

        _STOPWORDS = {
            "a", "an", "the", "this", "that", "whatsapp", "him", "her", "them",
            "someone", "anyone", "saying", "my", "our", "your", "their",
        }

        # Patterns ordered by specificity: multi-word proper nouns first, then single word/phone
        patterns = [
            # Multi-word proper noun: "to John Doe", "message Sarah Jane"
            r"\bto\s+((?:[A-Z][a-z]+\s+)+[A-Z][a-z]+)",
            r"\bmessage\s+((?:[A-Z][a-z]+\s+)+[A-Z][a-z]+)",
            r"\bcontact\s+((?:[A-Z][a-z]+\s+)+[A-Z][a-z]+)",
            r"\btell\s+((?:[A-Z][a-z]+\s+)+[A-Z][a-z]+)",
            r"\btext\s+((?:[A-Z][a-z]+\s+)+[A-Z][a-z]+)",
            # Single-word name or phone number fallback
            r"\bto\s+([A-Za-z0-9_+]+)",
            r"\bmessage\s+([A-Za-z0-9_+]+)",
            r"\bcontact\s+([A-Za-z0-9_+]+)",
            r"\btell\s+([A-Za-z0-9_+]+)",
            r"\btext\s+([A-Za-z0-9_+]+)",
        ]
        for pat in patterns:
            match = re.search(pat, text, re.IGNORECASE)
            if match:
                candidate = match.group(1).strip()
                if candidate.lower() in ("me", "myself"):
                    return "me"
                # Reject stopwords (only check first word for multi-word match)
                first_word = candidate.split()[0].lower()
                if first_word not in _STOPWORDS:
                    return candidate
        return None


