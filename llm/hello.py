"""Stage 0 throwaway: prove a model answers from this machine.

Run from the repo root:  python llm/hello.py
Reads LLM_BASE_URL, LLM_API_KEY and LLM_MODEL from .env. Those three values are the only
difference between Groq, OpenRouter and a model running locally in Ollama.
"""

import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"], timeout=30.0, max_retries=0)
res = client.chat.completions.create(
    model=os.environ["LLM_MODEL"],
    messages=[{"role": "user", "content": "Reply with exactly the word: ready"}],
)
print(res.choices[0].message.content)
