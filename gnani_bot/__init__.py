"""Gnani.ai knowledge chatbot.

Phases:
    1. ``scraper``  -- fetch gnani.ai pages (depth 0) into an LLM-ready
       knowledge base under ``data/``.
    2. ``chatbot``  -- answer questions about Gnani using that knowledge
       base embedded in a cache-friendly system prompt (OpenAI).
    3. ``prompts``  -- greeting-aware, guardrailed system prompt.
"""

__all__ = ["__version__"]
__version__ = "1.0.0"
