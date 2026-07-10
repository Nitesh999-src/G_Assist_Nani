"""Streamlit chat UI for Gnani Assist (Phases 2+3 over the Phase 1 data).

Run with:
    streamlit run app.py

Each browser session gets its own :class:`GnaniChatbot` (and therefore its
own conversation history); the heavy system prompt is identical across
sessions, so every request shares the provider-side prompt cache.
"""

import streamlit as st

from gnani_bot.chatbot import ChatbotError, GnaniChatbot
from gnani_bot.config import ConfigError, Settings
from gnani_bot.prompts import KnowledgeBaseMissingError

st.set_page_config(page_title="Gnani Assist", page_icon="🎙️", layout="centered")


def _get_bot() -> GnaniChatbot:
    """Create (once per browser session) and return the chatbot."""
    if "bot" not in st.session_state:
        st.session_state.bot = GnaniChatbot(Settings.from_env())
        st.session_state.messages = []
    return st.session_state.bot


def main() -> None:
    st.title("🎙️ Gnani Assist")
    st.caption(
        "Ask me anything about **Gnani.ai** — products, models, languages, "
        "leadership, security, and more."
    )

    try:
        bot = _get_bot()
    except (ConfigError, KnowledgeBaseMissingError) as exc:
        st.error(f"Configuration problem: {exc}")
        st.stop()

    with st.sidebar:
        st.subheader("Session")
        if st.button("🔄 Reset conversation", use_container_width=True):
            bot.reset()
            st.session_state.messages = []
            st.rerun()
        st.divider()
        st.markdown(
            "**Grounding:** answers come only from a depth-0 capture of "
            "[gnani.ai](https://www.gnani.ai/) and its About Us page. "
            "Off-topic questions are politely declined."
        )

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if stats := message.get("stats"):
                st.caption(stats)

    if user_input := st.chat_input("Ask about Gnani.ai…"):
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            try:
                with st.spinner("Thinking…"):
                    reply = bot.ask(user_input)
            except (ChatbotError, ValueError) as exc:
                st.error(f"Sorry, that didn't work: {exc}")
                return
            st.markdown(reply.text)
            stats = (
                f"{reply.latency_seconds:.2f}s · prompt {reply.prompt_tokens} tok "
                f"({reply.cached_tokens} cached) · reply {reply.completion_tokens} tok"
            )
            st.caption(stats)

        st.session_state.messages.append(
            {"role": "assistant", "content": reply.text, "stats": stats}
        )


main()
