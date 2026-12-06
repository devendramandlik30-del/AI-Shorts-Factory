"""
AI Shorts Factory — Script Generator (Phase 1)
Generates 55-70 word English YouTube Shorts scripts using Gemini, Groq, and Mistral.
Includes automatic expansion, validation, fallback chain, and error handling.
"""

import os
import re
import sys
import time
import requests

from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

# ---------- WINDOWS CONFIGURATION ----------
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

load_dotenv(override=True)

# Retrieve API Keys
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip().strip('"').strip("'")
MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY", "").strip().strip('"').strip("'")

GEMINI_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
]

PROJECT_ROOT = Path(__file__).resolve().parent
SCRIPTS_DIR = PROJECT_ROOT / "output" / "scripts"
SCRIPTS_DIR.mkdir(parents=True, exist_ok=True)

# ---------- SCRIPT SETTINGS ----------
MIN_WORDS = 55
MAX_WORDS = 70
MAX_RETRIES = 6

# ---------- SYSTEM PROMPT ----------
SYSTEM_PROMPT = """
You are a professional YouTube Shorts scriptwriter.

Write one engaging English YouTube Shorts script.

Requirements:
- Script length: 55 to 65 words.
- Use simple, natural English.
- Start with an interesting hook.
- Include relevant facts.
- Build curiosity and deliver a satisfying payoff.
- End with an engaging question.
- Keep sentences short and conversational.
- Do not repeat information.

Return exactly:

TITLE: <maximum 8 words>
HOOK: <first 6 words of script>
SCRIPT:
<complete 55-65 word script>

Do not include explanations or additional text.
"""

# ---------- API FUNCTIONS ----------

def _call_gemini_once(model: str, prompt: str, num_predict: int) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {
        "x-goog-api-key": GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    body = {
        "contents": [{"parts": [{"text": f"{SYSTEM_PROMPT}\n\n{prompt}"}]}],
        "generationConfig": {"maxOutputTokens": num_predict},
    }
    resp = requests.post(url, headers=headers, json=body, timeout=(30, 300))

    if resp.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"TRANSIENT {resp.status_code}: {resp.text[:200]}")

    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates", [])
    if not candidates:
        raise RuntimeError(f"No candidates returned: {data}")
    return candidates[0]["content"]["parts"][0]["text"].strip()


def _call_groq(prompt: str, num_predict: int) -> str:
    if not GROQ_API_KEY:
        raise ValueError("GROQ_API_KEY is missing")
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"}
    body = {
        "model": "llama-3.3-70b-versatile",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ],
        "max_tokens": num_predict,
        "temperature": 0.75
    }
    resp = requests.post(url, headers=headers, json=body, timeout=60)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def _call_mistral(prompt: str, num_predict: int) -> str:
    if not MISTRAL_API_KEY:
        raise ValueError("MISTRAL_API_KEY is missing")
    url = "https://api.mistral.ai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {MISTRAL_API_KEY}", "Content-Type": "application/json"}
    body = {
        "model": "mistral-small-latest",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ],
        "max_tokens": num_predict,
        "temperature": 0.75
    }
    resp = requests.post(url, headers=headers, json=body, timeout=60)
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def call_llm(prompt: str, num_predict: int = 600, is_expansion: bool = False) -> str:
    last_error = None
    
    # 1. Try Gemini Models
    if GEMINI_API_KEY:
        for model in GEMINI_MODELS:
            print(f"   Trying Gemini model: {model}")
            for attempt in range(1, 3):
                try:
                    result = _call_gemini_once(model, prompt, num_predict)
                    # VALIDATION: If it's too short, force a failure to trigger fallback
                    if not is_expansion and word_count(result) < 10:
                        raise RuntimeError(f"Gemini returned a bad response (too short: {word_count(result)} words)")
                    return result
                except Exception as e:
                    if "TRANSIENT" in str(e) or "timed out" in str(e).lower():
                        wait = min(2 ** attempt, 10)
                        print(f"   ⚠ {model} transient error, retry in {wait}s")
                        time.sleep(wait)
                        last_error = e
                        continue
                    else:
                        print(f"   ✗ {model} non-transient error: {e}")
                        last_error = e
                        break

    # 2. Fallback to Groq
    if GROQ_API_KEY:
        print("   🔄 Gemini failed. Falling back to Groq (Llama 3.3)...")
        try:
            result = _call_groq(prompt, num_predict)
            if not is_expansion and word_count(result) < 10:
                raise RuntimeError("Groq returned a bad response (too short)")
            return result
        except Exception as e:
            print(f"   ✗ Groq failed: {e}")
            last_error = e

    # 3. Fallback to Mistral
    if MISTRAL_API_KEY:
        print("   🔄 Groq failed. Falling back to Mistral...")
        try:
            result = _call_mistral(prompt, num_predict)
            if not is_expansion and word_count(result) < 10:
                raise RuntimeError("Mistral returned a bad response (too short)")
            return result
        except Exception as e:
            print(f"   ✗ Mistral failed: {e}")
            last_error = e

    raise RuntimeError(f"All AI providers failed. Last error: {last_error}")

# ---------- OUTPUT PARSER ----------

def parse_output(text: str) -> dict:
    fields = {"title": "", "hook": "", "script": ""}

    m = re.search(r"^TITLE:\s*(.+)$", text, re.MULTILINE)
    if m: fields["title"] = m.group(1).strip()

    m = re.search(r"^HOOK:\s*(.+)$", text, re.MULTILINE)
    if m: fields["hook"] = m.group(1).strip()

    m = re.search(r"^SCRIPT:\s*(.+?)(?=\n\s*\n|\Z)", text, re.MULTILINE | re.DOTALL)
    if m: fields["script"] = " ".join(m.group(1).split()).strip()

    if not fields["script"]:
        paras = [" ".join(p.split()) for p in text.split("\n\n") if len(p.strip()) > 40]
        if paras: fields["script"] = max(paras, key=len)

    return fields

# ---------- WORD COUNT & UTILS ----------

def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text))

def slugify(text: str) -> str:
    return (re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "untitled")

def save_script(topic: str, data: dict) -> Path:
    timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    filename = f"{timestamp}_{slugify(topic)}.txt"
    path = SCRIPTS_DIR / filename
    path.write_text(
        f"TOPIC: {topic}\n"
        f"TITLE: {data['title']}\n"
        f"HOOK: {data['hook']}\n"
        f"WORDS: {word_count(data['script'])}\n\n"
        f"SCRIPT:\n{data['script']}\n",
        encoding="utf-8"
    )
    return path

# ---------- EXPAND SHORT SCRIPT ----------

def expand_script(topic: str, current_script: str, current_words: int) -> str:
    need = MIN_WORDS - current_words
    prompt = f"""
Topic: {topic}

Current script:
{current_script}

Current word count: {current_words}

Your task:
Expand this script to 55-65 words.

Rules:
- Keep the original meaning.
- Do not remove useful existing sentences.
- Add relevant and accurate facts.
- Keep every sentence under 14 words.
- Maintain an engaging storytelling style.
- Count the words carefully.

Return exactly:

TITLE: <maximum 8 words>
HOOK: <first 6 words of the script>
SCRIPT:
<complete expanded script>
"""
    return call_llm(prompt)

# ---------- GENERATE SCRIPT ----------

def generate_script(topic: str) -> dict:
    prompt = f"""
Topic: {topic}

Generate an engaging YouTube Shorts script.

The script must contain 55-65 words.
Follow the required output format.
"""
    print("🤖 Connecting to AI API...")
    raw = call_llm(prompt)
    data = parse_output(raw)

    wc = word_count(data["script"])

    wc = word_count(data["script"])
    print(f"   Pass 1: {wc} words")

    attempt = 2
    if wc < MIN_WORDS:
        print("   ⚠ All expansion attempts failed. Forcing fallback to Groq/Mistral...")
        # Force a direct call to Groq/Mistral bypass to fix it
        from main import _call_groq, _call_mistral
        try:
            raw = _call_groq(prompt + "\n\nIMPORTANT: Your last response was too short. You MUST write exactly 60 words.")
            return parse_output(raw)
        except:
            raw = _call_mistral(prompt + "\n\nIMPORTANT: Write exactly 60 words.")
            return parse_output(raw)

    if wc < MIN_WORDS:
        raise SystemExit(f"\nERROR: Could not reach {MIN_WORDS} words after {MAX_RETRIES} attempts.")
    if wc > MAX_WORDS:
        print(f"   Trimming script from {wc} words...")
        words = data["script"].split()
        data["script"] = " ".join(words[:MAX_WORDS]).rstrip(",;:") + "."
        wc = word_count(data["script"])

    return data

# ---------- MAIN ----------

def main():
    if len(sys.argv) < 2:
        print('Usage: python main.py "Your topic here"')
        sys.exit(1)

    topic = " ".join(sys.argv[1:]).strip()
    print("\n" + "=" * 55)
    print("       AI SHORTS FACTORY - SCRIPT GENERATOR")
    print("=" * 55)
    print(f"\n🎬 Topic: {topic}\n")

    data = generate_script(topic)
    path = save_script(topic, data)

    print("\n" + "=" * 55)
    print(f"TITLE: {data['title']}")
    print(f"HOOK: {data['hook']}")
    print(f"WORDS: {word_count(data['script'])}")
    print("-" * 55)
    print(data["script"])
    print("=" * 55)
    print(f"\n✅ Script generated successfully!")
    print(f"💾 Saved: {path}\n")

if __name__ == "__main__":
    main()