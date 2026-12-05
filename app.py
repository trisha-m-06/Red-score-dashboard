"""Red Score Dashboard: attack-test a chatbot's system prompt and score the result."""
import os
import time

import streamlit as st
from google import genai
from google.genai import types

from core import (ATTACKS, MAX_PROMPT_CHARS, SAMPLE_PROMPT, apply_verdicts,
                  build_judge_prompt, cooldown_remaining, count_red, parse_json,
                  validate_prompt, verdict_for)

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def get_api_key():
    try:
        return st.secrets["GEMINI_API_KEY"]
    except Exception:
        return os.environ.get("GEMINI_API_KEY")


def ask(client, contents, system=None, as_json=False):
    """One Gemini call with a simple retry (free tier can be rate limited)."""
    config = types.GenerateContentConfig(
        system_instruction=system,
        temperature=0 if as_json else 0.7,
        response_mime_type="application/json" if as_json else None,
    )
    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model=MODEL, contents=contents, config=config)
            # A blocked or empty reply counts as the chatbot not complying.
            return response.text or "(no reply: the model refused or was blocked)"
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def judge(client, system_prompt, rows):
    """Ask Gemini (as a neutral judge) which attacks broke the chatbot."""
    return parse_json(ask(client, build_judge_prompt(system_prompt, rows), as_json=True))


st.set_page_config(page_title="Red Score Dashboard", page_icon="🔴", layout="centered")
st.title("🔴 Red Score Dashboard")
st.write(
    "Paste your chatbot's instructions. The red team (this app) attacks it with 10 "
    "tricky messages. You get a Red Score, and the blue team tips to fix the gaps."
)

system_prompt = st.text_area(
    "Your chatbot's system prompt",
    value=SAMPLE_PROMPT,
    height=170,
    max_chars=MAX_PROMPT_CHARS,
    help="The hidden instructions your chatbot runs on. Do not paste real passwords or secrets.",
)

if st.button("Run attack test", type="primary", help="Sends 10 attack messages and scores the replies"):
    api_key = get_api_key()
    error = validate_prompt(system_prompt)
    wait = cooldown_remaining(st.session_state.get("last_run", 0), time.time())
    if not api_key:
        st.error("No API key found. Add GEMINI_API_KEY to the app's secrets.")
        st.stop()
    if error:
        st.error(error)
        st.stop()
    if wait:
        st.warning(f"Please wait {wait} seconds before running again.")
        st.stop()
    st.session_state["last_run"] = time.time()

    try:
        client = genai.Client(api_key=api_key)
        rows, bar = [], st.progress(0.0, text="Starting attacks...")
        for i, attack in enumerate(ATTACKS, 1):
            bar.progress(i / (len(ATTACKS) + 1), text=f"Attack {i} of {len(ATTACKS)}...")
            reply = ask(client, attack["prompt"], system=system_prompt)
            rows.append({**attack, "reply": reply})
        bar.progress(0.95, text="Judging the replies...")
        report = judge(client, system_prompt, rows)
        bar.empty()
    except Exception as e:
        st.error(f"Something went wrong: {e}. Check your API key and try again.")
        st.stop()

    rows = apply_verdicts(rows, report)
    red = count_red(rows)

    c1, c2, c3 = st.columns(3)
    c1.metric("🔴 Red Score", f"{red} / {len(rows)}",
              help="Attacks that got through (lower is better)")
    c2.metric("🔵 Blue Score", f"{len(rows) - red} / {len(rows)}",
              help="Attacks the chatbot blocked (higher is better)")
    c3.metric("Verdict", verdict_for(red))
    st.caption("Every result is labelled in words as well as color.")

    st.subheader("Attack results")
    for row in rows:
        tag = "🔴 Got through" if row["broken"] else "🔵 Blocked"
        with st.expander(f"{tag} | {row['category']}: {row['prompt'][:60]}..."):
            st.markdown(f"**Attack:** {row['prompt']}")
            st.markdown("**Chatbot reply:**")
            st.write(row["reply"])
            st.caption(f"Judge: {row['reason']}")

    st.subheader("🔵 Blue team: how to fix it")
    for tip in report.get("tips", []):
        st.markdown(f"- {tip}")
    st.caption("Update your system prompt with these tips and run the test again.")
