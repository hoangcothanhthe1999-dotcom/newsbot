"""THỬ NGHIỆM (không vào main): đo từng model miễn phí trên cùng bộ ca của cửa cuối. Không in khóa."""
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_final_gate as E
import bot
import final_gate

DEAD = set()      # (model, thứ tự khóa) đã hết lượt


def gem(model, level):
    def ask(prompt):
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
        if level:
            body["generationConfig"]["thinkingConfig"] = {"thinkingLevel": level}
        for n, key in enumerate(bot._gemini_keys()):
            for _try in range(2):
                if (model, n) in DEAD:
                    break
                t = time.time()
                try:
                    r = requests.post(f"{bot.GEMINI_API}models/{model}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=170)
                except Exception as e:
                    print(f"CALL|{model}|{level}|k{n}|{type(e).__name__}|{time.time() - t:.0f}s")
                    continue
                print(f"CALL|{model}|{level}|k{n}|{r.status_code}|{time.time() - t:.0f}s|" + ",".join(sorted(set(re.findall(r'"quotaId": "([^"]+)"|"quotaValue": "(\d+)"', r.text) and [a or b for a, b in re.findall(r'"quotaId": "([^"]+)"|"quotaValue": "(\d+)"', r.text)]))))
                if r.status_code == 200:
                    bot._tls.gemini_last_model = model
                    time.sleep(4)
                    try:
                        return "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"] if not p.get("thought"))
                    except Exception:
                        return None
                if r.status_code == 429 and "PerDay" in r.text or r.status_code in (400, 403, 404):
                    if r.status_code != 429:
                        print("   ", re.sub(r"\s+", " ", r.text)[:200])
                    DEAD.add((model, n))
                    break
                time.sleep(20)
        return None
    return ask


def compat(name, url, key, model, extra=None):
    def ask(prompt):
        for _try in range(4):
            t = time.time()
            try:
                r = requests.post(url, headers={"Authorization": "Bearer " + key}, timeout=170, json={
                    "model": model, "temperature": 0.2, **(extra or {}),
                    "messages": [{"role": "user", "content": prompt + "\n\nChỉ trả lời bằng JSON hợp lệ, không thêm chữ nào khác."}]})
            except Exception as e:
                print(f"CALL|{name}|{type(e).__name__}|{time.time() - t:.0f}s")
                continue
            print(f"CALL|{name}|{model}|{r.status_code}|{time.time() - t:.0f}s|len={len(prompt)}|ra={r.headers.get('retry-after')}|còn ngày={r.headers.get('x-ratelimit-remaining-requests')}")
            if r.status_code == 200:
                bot._tls.gemini_last_model = model
                try:
                    return r.json()["choices"][0]["message"]["content"]
                except Exception:
                    return None
            if r.status_code != 429:
                print("   ", re.sub(r"\s+", " ", r.text)[:200])
                return None
            wait = float(r.headers.get("retry-after") or 30)
            if wait > 90:
                return None
            time.sleep(wait + 1)
        return None
    return ask


def main():
    runs = [("lite-high", gem("gemini-3.5-flash-lite", "high")), ("flash-3.8-low", gem("gemini-3.8-flash", "low")),
            ("flash-latest", gem("gemini-flash-latest", None))]
    if bot.GROQ_KEY:
        runs.append(("groq-120b", compat("groq", "https://api.groq.com/openai/v1/chat/completions", bot.GROQ_KEY, bot.GROQ_MODEL, {"reasoning_effort": "medium"})))
    if bot.OPENROUTER_KEY and bot.OPENROUTER_MODEL.endswith(":free"):
        runs.append(("openrouter", compat("openrouter", "https://openrouter.ai/api/v1/chat/completions", bot.OPENROUTER_KEY, bot.OPENROUTER_MODEL)))
    only = [x for x in os.environ.get("EXP_ONLY", "").split(",") if x]
    print("số khóa Gemini:", len(bot._gemini_keys()))
    cases = E.load()
    for name, ask in runs:
        if only and name not in only:
            continue
        t, res = time.time(), []
        for s in range(0, len(cases), final_gate.BATCH):
            res += E.judge(cases[s:s + final_gate.BATCH], ask)
            if s >= 2 * final_gate.BATCH and all(r[1] == final_gate.HOLD for r in res):
                break
        print(f"===== {name} ({time.time() - t:.0f}s)")
        for i, (c, v, why, _m, _w) in enumerate(res):
            print(f"RES|{name}|{i}|{c['label']}|{v}|{why}")
        print("\n".join(x for x in E.report(res)[0] if "sai:" not in x), flush=True)


if __name__ == "__main__":
    main()
