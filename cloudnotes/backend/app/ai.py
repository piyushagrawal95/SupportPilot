import json
import logging
import re
import httpx
from fastapi import HTTPException
from app.config import settings

log = logging.getLogger(__name__)

STYLE_INSTRUCTIONS = {
    "notes": (
        "Structure: start with one blockquote line '> **Summary:** ...'. Then one '## ' section per main topic; "
        "each section opens with a one-sentence explanation followed by bullet points. "
        "End with '## Key Takeaways' (3-5 bullets). Add '## Next Steps' only if the input contains actions."
    ),
    "summary": (
        "Structure: '## Overview' (2-3 sentences), '## Key Points' (5-7 bullets, each starting with a **bold key term**), "
        "'## Conclusion' (1-2 sentences). Keep it short and high-impact."
    ),
    "action_items": (
        "Structure: group tasks under '### ' theme headings inside '## Action Items'. Every task is a checklist line: "
        "'- [ ] **Topic/Owner:** task (deadline if given)'. Finish with '## Open Questions' only if something is unclear."
    ),
    "study_guide": (
        "Structure: '## Core Concepts' (each concept is a '### ' heading, one definition sentence, then bullets), "
        "'## Definitions' as a table (| Term | Meaning |), '## Examples' (bullets), '## Quick Revision' (5 short bullets)."
    ),
}

FORMAT_RULES = (
    "FORMATTING RULES for the body (follow strictly):\n"
    "1. Use '## ' for section headings and '### ' for sub-headings. Never use a single '#'. Do not repeat the title inside the body.\n"
    "2. Use bullet points ('- ') whenever you list 2+ parallel items, features, pros/cons or steps. "
    "Use a numbered list only for strictly sequential steps. Use short paragraphs (max 3 sentences) for explanations.\n"
    "3. Bold (**term**) only the key term at the start of a bullet or an important definition, never whole sentences.\n"
    "4. Use a table only when comparing 2+ items across 2+ attributes.\n"
    "5. Put a blank line between every block (heading, paragraph, list, table). No emojis, no intro or outro chatter, no repeated points.\n"
    "6. Stay faithful to the user's input and do not invent facts. If the input is only a topic, give an accurate general overview.\n"
    "7. Inside the JSON string use real line breaks (escaped as \\n). Never output HTML."
)
ACTION_INSTRUCTIONS = {
    "summarize": "Analyze the following note and generate a concise 3-5 bullet point Executive Summary using ONLY facts explicitly stated in the note. Never invent causes, outcomes, or remediation steps not present in the note.",
    "polish": "Polish the following note for clarity, readability, and clean Markdown structure without altering the original meaning or facts. Keep the user's language (if Hinglish or Hindi, polish naturally in that language without turning common words like 'kl'/'kal' (tomorrow) into proper nouns or inventing entities).",
    "action_items": "Extract all action items, tasks, and follow-ups from the following note into a structured markdown checklist (- [ ] task).",
    "expand": "Expand and clarify the existing concepts in this note concisely with clear explanations and clean Markdown structure. Strictly preserve all stated facts and owners; NEVER invent specific statistics, percentages, latency numbers, dollar amounts, budgets, multi-week schedules/timelines, software tools, or fictional code snippets unless requested or already in the note. Finish all Markdown sections cleanly.",
}

class _JsonValidateFailedError(Exception):
    def __init__(self, failed_generation: str = ""):
        self.failed_generation = failed_generation
        super().__init__("AI response violated JSON format validation")


def _looks_like_refusal(text: str) -> bool:
    low = (text or "").strip().lower()
    return any(
        phrase in low
        for phrase in (
            "i'm sorry",
            "i’m sorry",
            "i cannot",
            "i can't",
            "can't comply",
            "cannot comply",
            "can't assist",
            "cannot assist",
            "not able to help",
        )
    )


async def call_groq_with_meta(
    messages: list[dict],
    max_tokens: int = 1500,
    json_mode: bool = False,
    *,
    raise_on_json_validate_failed: bool = False,
) -> tuple[str, str | None]:
    if not settings.llm_api_key:
        raise HTTPException(status_code=503, detail="AI Note Copilot is not configured with an API key.")

    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    async with httpx.AsyncClient(timeout=45) as client:
        try:
            res = await client.post(
                f"{settings.llm_base_url}/chat/completions",
                json=payload,
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            )
        except httpx.HTTPError as e:
            log.warning("CloudNotes AI engine network error: %s", e)
            raise HTTPException(status_code=502, detail="Could not reach AI engine. Please try again.")

    if res.status_code != 200:
        log.warning("CloudNotes AI engine HTTP %s: %s", res.status_code, res.text[:300])
        if res.status_code == 400 and json_mode and raise_on_json_validate_failed:
            try:
                err_obj = res.json().get("error") or {}
                if err_obj.get("code") == "json_validate_failed":
                    raise _JsonValidateFailedError(str(err_obj.get("failed_generation") or ""))
            except _JsonValidateFailedError:
                raise
            except Exception:
                pass
        raise HTTPException(status_code=502, detail="AI engine returned an error. Please try again.")

    try:
        choice = res.json()["choices"][0]
        content = choice["message"]["content"]
        finish_reason = choice.get("finish_reason")
    except (KeyError, IndexError, TypeError, ValueError):
        raise HTTPException(status_code=502, detail="Unexpected response format from AI engine.")

    if not isinstance(content, str) or not content.strip():
        raise HTTPException(status_code=502, detail="AI engine returned an empty response. Please try again.")

    return content, finish_reason


async def call_groq(messages: list[dict], max_tokens: int = 1500, json_mode: bool = False) -> str:
    content, _ = await call_groq_with_meta(messages, max_tokens=max_tokens, json_mode=json_mode)
    return content

def _extract_json(raw:str) -> dict | None:
    raw=raw.strip()
    if raw.startswith("```"):
        raw=raw.strip("`").removeprefix("json").strip()
    for candidate in (raw,raw[raw.find("{"):raw.rfind("}") +1] if "{" in raw else ""):
        try:
            data=json.loads(candidate)
            if isinstance(data,dict):
                return data
        except Exception:
            continue
    return None

def tidy_markdown(body: str) -> str:
    """Fixes minor LLM formatting quirks in code so notes always render cleanly."""
    t = body.replace("\r\n", "\n").strip()
    if "\\n" in t and "\n" not in t:            # model double-escaped \\n newlines
        t = t.replace("\\n", "\n")
    out: list[str] = []
    prev = "blank"
    for raw in t.split("\n"):
        line = raw.rstrip()
        if not line.strip():
            kind = "blank"
        else:
            line = re.sub(r"^#\s+", "## ", line)       # single '#' -> '##'
            line = re.sub(r"^\*\s+", "- ", line)       # '* ' bullets -> '- '
            if re.match(r"^#{2,6} ", line):
                kind = "heading"
            elif re.match(r"^\s*(-|\d+\.)\s", line):
                kind = "list"
            elif line.lstrip().startswith("|"):
                kind = "table"
            elif line.startswith(">"):
                kind = "quote"
            else:
                kind = "para"
        if kind == "blank":
            if out and out[-1] == "":
                continue
        elif prev != "blank" and (kind != prev or kind == "heading"):
            out.append("")                              # blank line between distinct blocks
        out.append(line if kind != "blank" else "")
        prev = kind
    return "\n".join(out).strip() + "\n"


def _derive_title_from_text(markdown_text: str, prompt: str) -> str:
    for line in (markdown_text or "").splitlines():
        clean = re.sub(r"^#{1,6}\s+", "", line).strip().strip("*# ")
        if clean:
            return clean[:60]
    fallback = " ".join((prompt or "").strip().split())
    return (fallback[:57] + "...") if len(fallback) > 60 else (fallback or "AI Generated Note")


async def generate_note_from_ai(prompt: str, style: str = "notes") -> dict:
    style_guide = STYLE_INSTRUCTIONS.get(style, STYLE_INSTRUCTIONS["notes"])
    system_prompt = (
        "You are an expert AI note-taking copilot for CloudNotes. "
        "Transform the user's input topic, rough text, or meeting transcript into a well-organised markdown note. "
        f"Style directive: {style_guide}\n\n"
        f"{FORMAT_RULES}\n\n"
        "Respond with a valid JSON object containing exactly these fields:\n"
        "- \"title\": A concise, professional title (string, max 60 chars)\n"
        "- \"body\": The markdown note (string) following the structure and formatting rules above\n"
        "- \"tags\": Array of 2 to 5 relevant lowercase tag strings without '#'\n"
        "Ensure valid json output."
    )

    user_prompt = f"Please generate a complete note in json format based on this input:\n\n{prompt}"
    data = None
    try:
        raw, finish_reason = await call_groq_with_meta(
            [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_tokens=3000,
            json_mode=True,
            raise_on_json_validate_failed=True,
        )
        data = _extract_json(raw) if finish_reason != "length" else None
    except _JsonValidateFailedError as exc:
        if _looks_like_refusal(exc.failed_generation):
            raise HTTPException(
                status_code=400,
                detail="Your request could not be processed as a note. Please enter a valid note topic or content.",
            )
        data = None
    if isinstance(data, dict) and str(data.get("body", "")).strip():
        raw_tags = data.get("tags")
        if not isinstance(raw_tags, list):
            raw_tags = []
        title = str(data.get("title") or "").strip()[:200] or _derive_title_from_text(str(data.get("body", "")), prompt)
        return {
            "title": title,
            "body": tidy_markdown(str(data.get("body", ""))),
            "tags": [str(t).strip().lower().replace("#", "")[:30] for t in raw_tags if str(t).strip()][:5],
        }

    # Fallback if JSON parsing failed or JSON was truncated
    fallback_raw, fb_finish = await call_groq_with_meta([
        {"role": "system", "content": "You are an expert note writer. Return ONLY clean markdown, no JSON.\n\n" + FORMAT_RULES + f"\n\nStyle directive: {style_guide}"},
        {"role": "user", "content": f"Write a complete note about:\n\n{prompt}"},
    ], max_tokens=3000, json_mode=False)
    if fb_finish == "length":
        raise HTTPException(status_code=502, detail="AI response was truncated before completion. Please try a shorter prompt.")
    cleaned_body = tidy_markdown(fallback_raw)
    if not cleaned_body.strip():
        raise HTTPException(status_code=502, detail="AI engine returned an empty note. Please try again.")
    return {
        "title": _derive_title_from_text(cleaned_body, prompt)[:200],
        "body": cleaned_body,
        "tags": [],
    }


async def assist_existing_note(content: str, action: str = "polish") -> str:
    instruction = ACTION_INSTRUCTIONS.get(action, ACTION_INSTRUCTIONS["polish"])
    system_prompt = (
        "You are an expert note editor for CloudNotes. "
        "Your task is to refine, summarize, or enhance the user's note according to the requested instruction. "
        "Return the refined note directly in clean Markdown format without unnecessary preamble or chat greetings."
    )
    user_prompt = f"Instruction: {instruction}\n\nNote Content:\n{content}"
    result, finish_reason = await call_groq_with_meta([
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ], max_tokens=4096, json_mode=False)
    if finish_reason == "length":
        raise HTTPException(
            status_code=502,
            detail="AI response was truncated due to length limit. Your original note was preserved — please split the note into smaller sections and try again.",
        )
    return result
