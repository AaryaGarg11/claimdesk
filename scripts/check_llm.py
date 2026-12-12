"""Optional: prove the model endpoint works before you rely on it.

Nothing in ClaimDesk Level 1 or 2 calls this. It exists so a Level 3 build (or
a demo) never discovers a bad key at the last minute.

    $env:LLM_API_KEY = "..."        # required, never commit it
    python scripts/check_llm.py

Set LLM_BASE_URL and LLM_MODEL to override the defaults.
"""

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.getenv("LLM_BASE_URL", "https://lpu-hack.ackodev.com/openai").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "vultr/deepseek-v4.1-flash-1017")
KEY = (
    os.getenv("LLM_API_KEY")
    or os.getenv("ACKO_API_KEY")
    or os.getenv("OPENAI_API_KEY")
)


def main():
    if not KEY:
        print("No key found. Set LLM_API_KEY (or ACKO_API_KEY) for this shell, then run again.")
        print("The app itself needs no key: Level 1 and Level 2 make no LLM calls.")
        return 1

    body = json.dumps(
        {
            "model": MODEL,
            "messages": [{"role": "user", "content": "hi"}],
            "max_tokens": 20,
        }
    ).encode()
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + KEY,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        text = data["choices"][0]["message"]["content"]
        print("OK  model=%s" % MODEL)
        print("reply: %s" % text.strip())
        return 0
    except urllib.error.HTTPError as e:
        print("HTTP %s: %s" % (e.code, e.read().decode()[:400]))
        return 1
    except Exception as e:
        print("Could not reach %s: %s" % (BASE, e))
        return 1


if __name__ == "__main__":
    sys.exit(main())
