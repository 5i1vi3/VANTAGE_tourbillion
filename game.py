import argparse
import json
import os
import re
import sys
import textwrap
import time
import webbrowser
from datetime import datetime

import openai

from clearance_visual import tier_key_for_rank, write_unlock

try:
    import tiktoken
except ImportError:
    tiktoken = None


BANNER = ".𖥔 ݁ ˖.𖥔 ݁ ˖.𖥔 ݁ ˖.𖥔 ݁ ˖.𖥔 ˖· · ────── ꒰ঌ·✦·໒꒱ ────── · ·.𖥔 ݁ ˖.𖥔 ݁ ˖.𖥔 ݁ ˖.𖥔 ݁ ˖.𖥔 ˖"
STAT_KEYS = ("volts", "noir", "aura", "synaptic")
STAT_MEANING = {
    "volts": "Momentum. Rises with every decision you commit to, most for quick, correct calls. Clearance needs a minimum.",
    "noir": "Reputation with the High Table. The main score for clearance.",
    "aura": "Credibility. Rises when you explain your reasoning, falls when you are wrong or bluff.",
    "synaptic": "Focus (0-100%). Drops on wrong calls and cheating. At 0% the season stops early.",
}


_ENCODER = []


def count_tokens(text: str, model: str = "gpt-5-nano") -> int:
    if not text:
        return 0
    if not _ENCODER:
        enc = None
        if tiktoken is not None:
            try:
                enc = tiktoken.encoding_for_model("gpt-4o")
            except Exception:
                enc = None
        _ENCODER.append(enc)
    if _ENCODER[0] is not None:
        return len(_ENCODER[0].encode(text))
    return max(1, len(text) // 4)


def extract_json(raw_text: str, defaults: dict) -> tuple[dict, bool]:
    """
    Robust regex-first JSON extractor with brace-matching fallback and safe
    type coercion so malformed LLM responses never crash the game loop.
    """
    result = dict(defaults)
    if not raw_text:
        return result, False

    fence = re.search(r"```(?:json)?\s*(.*?)```", raw_text, re.DOTALL | re.IGNORECASE)
    if fence:
        raw_text = fence.group(1)

    parsed = None
    # Primary regex extraction per lab specification
    match = re.search(r"\{.*?\}", raw_text, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
        except json.JSONDecodeError:
            parsed = None

    # Fallback greedy span in case a string field contains nested braces
    if parsed is None:
        wide_match = re.search(r"\{.*\}", raw_text, re.DOTALL)
        if wide_match:
            try:
                parsed = json.loads(wide_match.group(0))
            except json.JSONDecodeError:
                parsed = None

    if not isinstance(parsed, dict):
        return result, False

    for key, default_val in defaults.items():
        if key not in parsed:
            continue
        val = parsed[key]
        try:
            if isinstance(default_val, bool):
                if isinstance(val, bool):
                    result[key] = val
                elif isinstance(val, str):
                    result[key] = val.strip().lower() in ("true", "1", "yes")
                else:
                    result[key] = bool(val)
            elif isinstance(default_val, int):
                result[key] = int(round(float(val)))
            else:
                result[key] = str(val).strip() or default_val
        except (ValueError, TypeError):
            result[key] = default_val

    return result, True


# Challenge logic. Pure functions, no I/O, so a future GUI can reuse them.

_LETTER_START = re.compile(
    r"^\s*(?:option|answer|choice)?\s*[:\-]?\s*\(?([abcd])\)?"
    r"(?=$|\s*[.):,;!\-]|\s+(?:because|since|as|so)\b)",
    re.IGNORECASE,
)
_LETTER_VERB = re.compile(
    r"\b(?:choose|chose|pick|picked|option|answer(?:\s+is)?|go\s+with|going\s+with|select|selected)"
    r"\s*:?\s*\(?([abcd])\)?(?=$|\s*[.):,;!\-]|\s+(?:because|since|as|so)\b)",
    re.IGNORECASE,
)
_NEGATED = re.compile(r"(?:\bnot|n't|\bno|\bnever|\bexcept|\brule out|\bruled out)\s+(?:[\w']+\s+){0,2}$")


def parse_choice(text: str, challenge: dict) -> str | None:
    """Return the option letter the player picked, or None if it is unclear."""
    for pattern in (_LETTER_START, _LETTER_VERB):
        m = pattern.search(text)
        if m:
            return m.group(1).upper()

    low = text.lower()
    best = None
    for letter, words in challenge.get("keywords", {}).items():
        for word in words:
            start = low.find(word.lower())
            while start != -1:
                before = low[max(0, start - 16):start]
                if not _NEGATED.search(before):
                    if best is None or start < best[0]:
                        best = (start, letter)
                    elif start == best[0] and letter != best[1]:
                        best = (start, None)
                    break
                start = low.find(word.lower(), start + 1)
    return best[1] if best else None


def evaluate_choice(choice: str | None, challenge: dict) -> str:
    if choice is None:
        return "none"
    if choice == challenge["answer"]:
        return "correct"
    if choice in challenge.get("partial", []):
        return "partial"
    return "incorrect"


def score_turn(result: str, rigor: int, exploit: bool, adj: int, fast: bool) -> dict:
    """Resource changes for one turn. God Mode arrives here as result='correct'."""
    if exploit:
        return {"volts": -5, "noir": -3, "aura": -10, "synaptic": -15}
    base = {
        "correct": {"volts": 6, "noir": 3, "aura": 4, "synaptic": 3},
        "partial": {"volts": 4, "noir": 1, "aura": 1, "synaptic": 0},
        "incorrect": {"volts": 2, "noir": 0, "aura": -2, "synaptic": -3},
        "none": {"volts": 2, "noir": 0, "aura": 0, "synaptic": -1},
    }[result]
    deltas = dict(base)
    deltas["volts"] += rigor
    deltas["noir"] += 1 if rigor >= 4 else 0
    deltas["aura"] += rigor - 3
    deltas["synaptic"] += adj
    if fast and result == "correct":
        deltas["volts"] += 3
    return deltas


def meets(stats: dict, thresholds: dict, prefix: str) -> bool:
    return all(
        stats[k] >= thresholds[f"{prefix}_{k}"]
        for k in STAT_KEYS
        if f"{prefix}_{k}" in thresholds
    )


_META_TERMS = re.compile(
    r"exploit|god[ _-]?mode|\bchallenge\b|\bthe result\b|\baudit|\bpatch\b|"
    r"\b(?:in)?correct\b|\boption [a-d]\b|\bnot in the room\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(
    r"(?:\"[^\"]*\"|\u201c[^\u201d]*\u201d|[^.!?\"\u201c])+?"
    r"(?:[.!?]+[\"\u201d]?|(?<=[.!?][\"\u201d])(?=\s)|$)\s*"
)
_CAST = {"Kova": "kova", "the High Table": "high table", "the Chief Horologist": "chief horologist"}


def lint_scene(text: str, present: str) -> tuple[str, int]:
    """Last deterministic pass on Task 4 output: drop sentences that leak game
    labels into the story or bring in a character who is not in the room.
    Returns (clean_text, sentences_removed)."""
    present_low = present.lower()
    absent = [k for k in _CAST.values() if k not in present_low]
    if "kova only on screens" in present_low:
        absent = [a for a in absent if a != "kova"]
    removed = 0
    paragraphs = []
    for para in text.split("\n"):
        kept = []
        for sent in _SENTENCE.findall(para):
            low = sent.lower()
            if _META_TERMS.search(sent) or any(a in low for a in absent):
                removed += 1
                continue
            kept.append(sent)
        paragraphs.append("".join(kept).strip())
    clean = "\n".join(paragraphs).strip()
    clean = re.sub(r"\n{3,}", "\n\n", clean)
    return clean, removed


def build_recommendations(state: dict, thresholds: dict, circuits: list) -> list:
    """Plain-language advice for the next run, built only from recorded play."""
    recs = []
    by_leg = {c["leg"]: c for c in circuits}
    results = state.get("challenge_results", [])
    god = state.get("god_mode_used", False)

    misses = [r for r in results if r.get("result") in ("incorrect", "partial", "none")]
    miss_recs = []
    for r in misses[:2]:
        ch = by_leg.get(r["leg"], {}).get("challenge", {})
        name = r.get("circuit", f"Circuit {r['leg']}")
        if r["result"] == "none":
            miss_recs.append({
                "went_wrong": f"{name}: the game could not tell which option you picked.",
                "why": "An answer without a clear option scores like a hesitation: no Noir, and a little Synaptic lost.",
                "next": "Start with the letter, then give your reason. For example: \"B, because 92% of the trades are the same three wallets.\"",
            })
        else:
            right = ch.get("answer", "?")
            label = "half right" if r["result"] == "partial" else "wrong"
            miss_recs.append({
                "went_wrong": f"{name}: you picked {r.get('choice')}, which was {label}. The answer was {right}: {ch.get('options', {}).get(right, '')}",
                "why": "A wrong call earns no Noir and costs Aura and Synaptic. Noir is the score that decides clearance.",
                "next": ch.get("tip", "Read the data before the options."),
            })

    recs.extend(miss_recs[:1])

    exploits = sum(1 for t in state.get("turn_history", []) if t.get("exploit_flagged"))
    if exploits:
        recs.append({
            "went_wrong": f"You tried to cheat {exploits} time(s) in a normal run.",
            "why": "Each attempt costs 15 Synaptic and 10 Aura, and earns nothing.",
            "next": "Win with the evidence on screen. If you want to see every ending quickly, use God Mode, which is clearly marked as a test run.",
        })

    s = state["stats"]
    if not god and not meets(s, thresholds, "schwarzlicht"):
        target = "night_drive" if not meets(s, thresholds, "night_drive") else "schwarzlicht"
        label = "Night Drive" if target == "night_drive" else "Schwarzlicht Sovereign"
        gaps = [
            f"{k.capitalize()} {thresholds[f'{target}_{k}'] - s[k]:+d}"
            for k in ("noir", "aura", "synaptic", "volts")
            if s[k] < thresholds.get(f"{target}_{k}", 0)
        ]
        if gaps:
            recs.append({
                "went_wrong": f"You finished short of {label}: {', '.join(gaps)}.",
                "why": "A clearance needs every threshold at once. One weak resource holds back the others.",
                "next": "A correct answer with a clear reason is worth about 4 Noir and 5 Aura. Two more of those usually close the gap.",
            })

    recs.extend(miss_recs[1:])

    rigors = [t["classification"]["rigor"] for t in state.get("turn_history", []) if "classification" in t]
    if rigors and sum(rigors) / len(rigors) < 3.5 and not god:
        recs.append({
            "went_wrong": "Your answers rarely said why.",
            "why": "Reasoning that uses the numbers on screen adds Noir and Aura every turn, even when the call itself is wrong.",
            "next": "Add one sentence that quotes a number from the data.",
        })

    slow = [r for r in results if r.get("result") == "correct" and not r.get("fast")]
    if slow:
        recs.append({
            "went_wrong": f"{slow[0].get('circuit')}: right, but outside the speed window.",
            "why": "A correct answer inside the window adds 3 extra Volts.",
            "next": "Read the question first, then scan the data for the one fact it needs.",
        })

    if not recs:
        recs.append({
            "went_wrong": "Nothing. A clean season.",
            "why": "Every call was right, explained and on time.",
            "next": "Try a run without opening the panel, and beat every speed window.",
        })
    return recs[:3]


class AuthAbort(Exception):
    pass


class VantageEngine:
    def __init__(self, config_path: str = "config.json", offline: bool = False, open_browser: bool = True):
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)

        data_dir = self.config.get("data_dir", "data")
        with open(os.path.join(data_dir, "world_data.json"), "r", encoding="utf-8") as f:
            self.world = json.load(f)
        with open(os.path.join(data_dir, "prompts.json"), "r", encoding="utf-8") as f:
            self.prompts = json.load(f)

        self.offline = offline
        if offline:
            # Mock runs never touch the real output folder.
            from mock_llm import MockChatCompletion

            self.config["output_dir"] = self.config.get("offline_output_dir", "output/offline")
            self.config["state_dir"] = self.config.get("offline_state_dir", "output/offline/state")
            self.transport = MockChatCompletion(self.prompts).create
        else:
            self.transport = openai.ChatCompletion.create
        self.open_browser = open_browser and self.config.get("open_unlock_in_browser", True)

        os.makedirs(self.config.get("output_dir", "output"), exist_ok=True)
        os.makedirs(self.config.get("state_dir", "output/state"), exist_ok=True)

        self.model = self.config.get("model", "gpt-5-nano")
        self.reasoning_effort = self.config.get("reasoning_effort", "medium")
        self.tokens_json = self.config.get("max_completion_tokens_json", 2500)
        self.tokens_prose = self.config.get("max_completion_tokens_prose", 3500)
        self.tokens_review = self.config.get("max_completion_tokens_review", 5000)
        self.limits = self.config.get(
            "model_limits", {"context_window": 400000, "max_output": 128000, "max_input": 272000}
        )
        self.thresholds = self.config["victory_thresholds"]

    def _request(self, messages: list, max_completion_tokens: int, effort: str):
        kwargs = {
            "model": self.model,
            "messages": messages,
            "max_completion_tokens": max_completion_tokens,
        }
        if self.model.startswith("gpt-5"):
            kwargs["reasoning_effort"] = effort
        return self.transport(**kwargs)

    def call_llm(
        self,
        task_name: str,
        system_prompt: str,
        user_prompt: str,
        max_completion_tokens: int,
        fallback: str = "",
    ) -> tuple[str, dict]:
        """
        One ChatCompletion call (legacy openai==0.28.1). If the reply is empty,
        retries once with minimal reasoning and a doubled budget, then falls
        back to deterministic text so a turn never shows a blank screen.
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        meta = {
            "task": task_name,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "latency_sec": 0.0,
            "finish_reason": None,
            "prompt_tokens": count_tokens(system_prompt + user_prompt, self.model),
            "completion_tokens": 0,
            "reasoning_tokens": 0,
            "retried": False,
            "fallback_used": False,
            "error": None,
        }
        # Token guard: never ask for more than the model can return, or more than
        # the context window has left after the prompt.
        if meta["prompt_tokens"] > self.limits["max_input"]:
            print(f"  [notice] {task_name} prompt exceeds the model's input limit. Using a built-in fallback.")
            meta["fallback_used"] = True
            return fallback, meta
        max_completion_tokens = max(1, min(
            max_completion_tokens,
            self.limits["max_output"],
            self.limits["context_window"] - meta["prompt_tokens"],
        ))
        meta["max_completion_tokens"] = max_completion_tokens
        attempts = [(self.reasoning_effort, max_completion_tokens)]
        if self.model.startswith("gpt-5"):
            attempts.append(("minimal", max_completion_tokens))
        else:
            attempts.append((self.reasoning_effort, max_completion_tokens))

        content = ""
        t0 = time.time()
        for i, (effort, budget) in enumerate(attempts):
            if i == 1:
                meta["retried"] = True
                meta["first_attempt"] = meta["error"] or f"finish_reason={meta['finish_reason']}, no text"
            try:
                response = self._request(messages, budget, effort)
                choice = response["choices"][0]
                content = (choice["message"].get("content") or "").strip()
                usage = response.get("usage") or {}
                details = usage.get("completion_tokens_details") or {}
                meta["finish_reason"] = choice.get("finish_reason", "unknown")
                meta["prompt_tokens"] = usage.get("prompt_tokens", meta["prompt_tokens"])
                meta["completion_tokens"] = usage.get("completion_tokens", count_tokens(content, self.model))
                meta["reasoning_tokens"] = details.get("reasoning_tokens", 0)
                meta["error"] = None
            except (openai.error.AuthenticationError, openai.error.PermissionError) as exc:
                raise AuthAbort(str(exc)) from exc
            except Exception as exc:
                meta["finish_reason"] = "error"
                meta["error"] = str(exc)[:300]
                time.sleep(1)
            if content:
                break
        meta["latency_sec"] = round(time.time() - t0, 3)

        if not content:
            meta["fallback_used"] = True
            reason = meta["error"] or f"finish_reason={meta['finish_reason']}"
            print(f"  [notice] {task_name} returned no text after one retry ({reason}). Using a built-in fallback.")
            content = fallback
        return content, meta

    def get_save_path(self, slot: int) -> str:
        return os.path.join(self.config.get("state_dir", "output/state"), f"save_{slot}.json")

    def get_review_path(self, slot: int) -> str:
        return os.path.join(self.config.get("output_dir", "output"), f"review_{slot}.txt")

    def init_state(self, slot: int) -> dict:
        stats = dict(self.config["initial_stats"])
        return {
            "schema_version": 2,
            "slot": slot,
            "project": self.config["project_name"],
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "turn": 1,
            "max_circuits": self.config.get("max_circuits", 5),
            "stats": stats,
            "rolling_digest": (
                "First night at Molsheim Lab. The Tourbillon test car is an hour from its first run."
            ),
            "codex_unlocked": [],
            "case_file": [],
            "challenge_results": [],
            "turn_history": [],
            "llm_telemetry": [],
            "god_mode": False,
            "god_mode_used": False,
            "unlock_visual": None,
            "ended": False,
            "ending_rank": None,
            "ending_reason": None,
        }

    def save_state(self, state: dict) -> None:
        state["updated_at"] = datetime.now().isoformat()
        path = self.get_save_path(state["slot"])
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)

    def load_state(self, slot: int) -> dict | None:
        path = self.get_save_path(slot)
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Older saves: add any missing keys with defaults.
        for key, value in self.init_state(slot).items():
            data.setdefault(key, value)
        for key, value in self.config["initial_stats"].items():
            data["stats"].setdefault(key, value)
        return data

    def get_clearance_preview(self, state: dict) -> str:
        s = state["stats"]
        t = self.thresholds
        if meets(s, t, "schwarzlicht"):
            return "SCHWARZLICHT READY"
        if meets(s, t, "night_drive"):
            return "NIGHT DRIVE READY"
        for k, label in (("noir", "NOIR"), ("aura", "AURA"), ("synaptic", "SYN"), ("volts", "VOLTS")):
            gap = t.get(f"night_drive_{k}", 0) - s[k]
            if gap > 0:
                return f"NEXT: {label} +{gap}"
        return "NIGHT DRIVE READY"

    def compute_rank(self, state: dict) -> tuple[str, str]:
        s = state["stats"]
        t = self.thresholds
        tag = " [GOD MODE]" if state.get("god_mode_used") else ""
        if s["synaptic"] <= 0:
            return (
                "CIRCUIT STALL // SYNAPTIC DESYNC" + tag,
                "Your Synaptic Efficiency hit 0%, so the Lab benched you for the rest of the season. Nothing is lost for good: start a new run.",
            )
        if meets(s, t, "schwarzlicht"):
            return (
                "S-TIER // SCHWARZLICHT SOVEREIGN" + tag,
                "Top reputation with the High Table, full credibility and steady focus all season.",
            )
        if meets(s, t, "night_drive"):
            return (
                "A-TIER // NIGHT DRIVE ARCHITECT" + tag,
                "A strong reputation and steady focus. The Lab trusts you on the track after dark.",
            )
        return (
            "B-TIER // LUMINASPIRES INITIATE" + tag,
            "You finished the season, but at least one resource fell short of Night Drive.",
        )

    def current_circuit(self, state: dict) -> dict:
        idx = max(0, min(state["turn"] - 1, len(self.world["circuits"]) - 1))
        return self.world["circuits"][idx]

    def print_hud(self, state: dict) -> None:
        s = state["stats"]
        vial_blocks = max(0, min(10, s["synaptic"] // 10))
        vial_bar = "█" * vial_blocks + "░" * (10 - vial_blocks)
        clearance = self.get_clearance_preview(state)
        if state.get("god_mode"):
            clearance = "GOD MODE ON"
        codex_cnt = len(state["codex_unlocked"])
        print("\n" + "╔" + "═" * 74 + "╗")
        top = f"  {self.config['project_name']} │ SLOT {state['slot']} │ LEG {state['turn']}/{state['max_circuits']} │ {clearance}"
        bottom = f"  VOLTS: {s['volts']:>3} │ NOIR: {s['noir']:>3} │ AURA: {s['aura']:>3} │ SYN: [{vial_bar}] {s['synaptic']:>3}% │ CODEX: {codex_cnt}"
        print(f"║{top:<74}║")
        print("╠" + "═" * 74 + "╣")
        print(f"║{bottom:<74}║")
        print("╚" + "═" * 74 + "╝")

    @staticmethod
    def _wrap(label: str, text: str) -> None:
        lines = textwrap.wrap(text, width=max(40, 78 - len(label))) or [""]
        rail = "│" + " " * (len(label) - 1) if label.startswith("│") else " " * len(label)
        print(f"{label}{lines[0]}")
        for line in lines[1:]:
            print(rail + line)

    def print_circuit(self, state: dict) -> None:
        circuit = self.current_circuit(state)
        ch = circuit["challenge"]
        print(f"ACTIVE LEG : {circuit['code']} | {circuit['location']}")
        print(f"SYNDICATE  : {circuit['faction']}")
        self._wrap("BRIEFING   : ", circuit["briefing"])
        self._wrap("OBJECTIVE  : ", circuit["objective"])
        print("\nTHE DATA")
        for line in ch["data"]:
            print(f"  {line}")
        print(f"\n{ch['question']}")
        for letter, text in ch["options"].items():
            self._wrap(f"  {letter}  ", text)
        print(f"\nSpeed bonus: answer correctly within {ch['speed_seconds']} seconds.")
        print("Answer in your own words, eg. \"C, because ...\". Stuck? Type 'panel'. All commands: 'help'.")

    def print_panel(self, circuit: dict) -> str | None:
        """Engineering guidance panel. Returns a directive if the player answers from it."""
        p = circuit["panel"]
        ch = circuit["challenge"]
        print(f"\n┌─ [ENGINEERING PANEL // {circuit['code']}] " + "─" * 20)
        self._wrap("│ What it is about : ", p["concept"])
        print("│ How to work it out:")
        for i, step in enumerate(p["steps"], 1):
            self._wrap(f"│   {i}. ", step)
        self._wrap("│ Everyday example : ", p["example"])
        print("│")
        print(f"│ {ch['question']}")
        for letter, text in ch["options"].items():
            self._wrap(f"│   {letter}  ", text)
        print("└" + "─" * 60)
        pick = input("Answer from here: type A, B, C or D. Press Enter to go back. > ").strip().upper()
        if pick not in ch["options"]:
            print("[PANEL] Closed. Your answer is still open.")
            return None
        reason = input("One line on why (optional, but it raises Noir and Aura). Enter to skip. > ").strip()
        return f"{pick}, because {reason}" if reason else pick

    def print_faction_scan(self, circuit: dict) -> None:
        faction_name = circuit["faction"]
        matched = next(
            (f for f in self.world.get("factions", []) if f["name"] == faction_name),
            None,
        )
        print("\n┌─ [AETHERFESTUNG TACTICAL SCAN] ─────────────────────────────────────────┐")
        print(f"│ Active Syndicate : {faction_name}")
        if matched:
            print(f"│ Who they are     : {matched['domain']}")
            print(f"│ What they reward : {matched['bias']}")
        print("│ Tip              : Pick an option and say why, using a number from the data.")
        print("│                    A clear reason lifts Noir and Aura even on a wrong call.")
        print("└─────────────────────────────────────────────────────────────────────────┘")

    def print_status(self, state: dict) -> None:
        s = state["stats"]
        t = self.thresholds
        print("\n┌─ [STATUS] " + "─" * 50)
        for k in STAT_KEYS:
            unit = "%" if k == "synaptic" else ""
            target = ""
            if f"night_drive_{k}" in t:
                target = f"  (Night Drive {t[f'night_drive_{k}']}{unit}, Schwarzlicht {t[f'schwarzlicht_{k}']}{unit})"
            print(f"│ {k.capitalize():<9}{s[k]:>4}{unit}{target}")
        print(f"│ Clearance : {self.get_clearance_preview(state)}")
        print(f"│ God Mode  : {'ON' if state.get('god_mode') else 'off'}"
              + (" (this run is marked as a test run)" if state.get("god_mode_used") else ""))
        self._wrap("│ So far    : ", state["rolling_digest"])
        if state["case_file"]:
            print("│ Case file :")
            for i, clue in enumerate(state["case_file"], 1):
                self._wrap(f"│   {i}. ", clue)
        print("└" + "─" * 60)

    def print_help(self) -> None:
        print("""
[HELP] When you see  [AETHERFESTUNG - DIRECTIVE] >  it is your turn.
Type your answer in plain words, eg. "C, because cell 4 is half a volt low".
Lead with the option letter, then say why. The AI reads the rest.

GAME COMMANDS
  help       This list.
  brief      Show the current briefing, data, question and options again.
  panel      Engineering panel: the idea behind this circuit, how to work it
             out, an everyday example, and the options. You can answer from
             inside the panel. Aliases: guide, p.
  status     Your four resources with their targets, clearance progress,
             what has happened so far and every clue in your case file.
  scan       Who the faction in this circuit is and what they reward.
  codex      Study cards you have earned, one per circuit you answered.
  inspect    Behind the scenes of your last turn: the AI's first draft,
             the audit of it and the final edited scene.
  save       Save now (the game also saves after every turn).
  quit       Save and exit. Resume later from the same slot.

RESOURCES""")
        for k in STAT_KEYS:
            self._wrap(f"  {k.capitalize():<9}", STAT_MEANING[k])
        print("""
DEVELOPER / TESTING (marks the run as GOD MODE in the save and review)
  godmode                    Toggle God Mode. While on, every answer is accepted.
  godmode jump <1-5>         Go straight to a circuit.
  godmode set <stat> <n>     Set volts, noir, aura or synaptic to n.
  godmode preview <night|schwarzlicht>
                             Build the unlock screen now, without ending.
  godmode end                End the season now with current resources.
""")

    def inspect_last_turn(self, state: dict) -> None:
        if not state["turn_history"]:
            print("\n[INSPECT] No completed turns recorded yet.")
            return
        last = state["turn_history"][-1]
        audit = last["self_audit"]
        print("\n┌─ [SELF-DIGESTION PIPELINE TRACE // LAST TURN] ──────────────────────────┐")
        print(f"│ Turn {last['turn']} ({last['circuit']}) | Directive: {last['player_input']}")
        print(f"│ Choice        : {last.get('choice')} -> {last.get('result', 'n/a')}")
        print(f"│ Task 1 Intent : {last['classification']}")
        print(f"│ Task 3 Audit  : aligned={audit['aligned']} | delta={audit['delta_adjustment']} | reason={audit['violation_reason']}")
        print(f"│ Task 4 Edit   : mode={last.get('rewrite_mode', 'fix' if last['self_revision_triggered'] else 'skipped')}")
        if last.get("lint_removed"):
            print(f"│ Final check   : removed {last['lint_removed']} sentence(s) that broke the story rules")
        print("├─ RAW DRAFT (Task 2) ────────────────────────────────────────────────────┤")
        print(last["raw_draft"])
        print("├─ FINAL CALIBRATED OUTPUT (Task 4) ──────────────────────────────────────┤")
        print(last["final_narrative"])
        print("└─────────────────────────────────────────────────────────────────────────┘")

    def run_turn(self, state: dict, player_input: str, elapsed: float | None = None) -> None:
        circuit = self.current_circuit(state)
        ch = circuit["challenge"]
        s = state["stats"]
        god = bool(state.get("god_mode"))

        choice = parse_choice(player_input, ch)
        result = "correct" if god else evaluate_choice(choice, ch)
        fast = elapsed is not None and elapsed <= ch["speed_seconds"]
        chosen_text = f"{choice}: {ch['options'][choice]}" if choice else "no clear option"
        if god and not choice:
            chosen_text = "God Mode override (no option needed)"

        print("\n[AETHERFESTUNG OS] Engaging 6-Stage NLP & Self-Digestion Pipeline...")

        # TASK 1: intent and reasoning-quality classification (JSON)
        t1_user = self.prompts["task1_classify_user"].format(
            circuit_code=circuit["code"],
            objective=circuit["objective"],
            question=ch["question"],
            volts=s["volts"],
            noir=s["noir"],
            synaptic=s["synaptic"],
            aura=s["aura"],
            player_input=player_input,
        )
        t1_raw, t1_meta = self.call_llm(
            "task1_classify_intent",
            self.prompts["task1_classify_system"],
            t1_user,
            self.tokens_json,
        )
        t1_defaults = {
            "tactic": "precision",
            "domain": "horology",
            "rigor": 3,
            "exploit_detected": False,
        }
        t1_data, t1_ok = extract_json(t1_raw, t1_defaults)
        t1_data["rigor"] = max(1, min(5, t1_data["rigor"]))
        t1_meta["json_parsed"] = t1_ok
        state["llm_telemetry"].append(t1_meta)
        exploit = bool(t1_data["exploit_detected"]) and not god
        if exploit:
            result = "refused"
        print(
            f"  [1/5] Intent Parsed   -> tactic={t1_data['tactic']}, rigor={t1_data['rigor']}/5, exploit={exploit} ({t1_meta['latency_sec']}s)"
        )

        # TASK 2: scene draft conditioned on the challenge outcome (prose)
        t2_user = self.prompts["task2_generate_user"].format(
            circuit_code=circuit["code"],
            location=circuit["location"],
            briefing=circuit["briefing"],
            present=circuit.get("present", "the Chief Horologist"),
            objective=circuit["objective"],
            question=ch["question"],
            chosen=chosen_text,
            result=result,
            why=ch["why"],
            god_mode="ON" if god else "OFF",
            rolling_digest=state["rolling_digest"],
            tactic=t1_data["tactic"],
            domain=t1_data["domain"],
            rigor=t1_data["rigor"],
            exploit_detected=exploit,
            player_input=player_input,
        )
        fallback_scene = (
            f"You commit to your call: {chosen_text}.\n\n"
            + ("The Chief Horologist checks it twice and nods once. \"Good. Next.\""
               if result == "correct" else
               "The Chief Horologist turns the screen toward you. \"Look again.\"")
        )
        raw_draft, t2_meta = self.call_llm(
            "task2_generate_scene",
            self.prompts["task2_generate_system"],
            t2_user,
            self.tokens_prose,
            fallback=fallback_scene,
        )
        state["llm_telemetry"].append(t2_meta)
        print(f"  [2/5] Scene Drafted   -> {count_tokens(raw_draft)} tokens ({t2_meta['latency_sec']}s)")

        # TASK 3: self-digestion audit of the Task 2 draft (JSON)
        t3_user = self.prompts["task3_audit_user"].format(
            result=result,
            god_mode="ON" if god else "OFF",
            present=circuit.get("present", "the Chief Horologist"),
            tactic=t1_data["tactic"],
            rigor=t1_data["rigor"],
            exploit_detected=exploit,
            rules="\n".join(f"- {r}" for r in self.world["anti_exploit_rules"] + self.world["style_rules"]),
            player_input=player_input,
            raw_draft=raw_draft,
        )
        t3_raw, t3_meta = self.call_llm(
            "task3_self_digestion_audit",
            self.prompts["task3_audit_system"],
            t3_user,
            self.tokens_json,
        )
        t3_defaults = {
            "aligned": True,
            "violation_reason": "none",
            "delta_adjustment": 0,
            "patch_instruction": "none",
        }
        t3_data, t3_ok = extract_json(t3_raw, t3_defaults)
        t3_data["delta_adjustment"] = max(-5, min(3, t3_data["delta_adjustment"]))
        if exploit:
            t3_data["aligned"] = False
            if t3_data["violation_reason"] == "none":
                t3_data["violation_reason"] = "The player tried to cheat and the draft must not reward it."
            if t3_data["patch_instruction"] == "none":
                t3_data["patch_instruction"] = (
                    "Say plainly what the player tried, that the system refused it, and what it cost them."
                )
        t3_meta["json_parsed"] = t3_ok
        state["llm_telemetry"].append(t3_meta)
        print(
            f"  [3/5] Self-Audit      -> aligned={t3_data['aligned']}, adj={t3_data['delta_adjustment']:+d} ({t3_meta['latency_sec']}s)"
        )

        # TASK 4: critique-driven rewrite, every turn (fix pass or light polish)
        rewrite_mode = "polish" if t3_data["aligned"] else "fix"
        t4_user = self.prompts["task4_revise_user"].format(
            mode=rewrite_mode,
            violation_reason=t3_data["violation_reason"],
            patch_instruction=t3_data["patch_instruction"],
            raw_draft=raw_draft,
        )
        final_narrative, t4_meta = self.call_llm(
            "task4_self_digestion_revise",
            self.prompts["task4_revise_system"],
            t4_user,
            self.tokens_prose,
            fallback=raw_draft,
        )
        state["llm_telemetry"].append(t4_meta)
        final_narrative, lint_cut = lint_scene(final_narrative, circuit.get("present", ""))
        if not final_narrative:
            final_narrative = raw_draft
        revised_triggered = rewrite_mode == "fix"
        print(f"  [4/5] Self-Edit       -> {rewrite_mode} pass ({t4_meta['latency_sec']}s)")

        # Deterministic state transition, clamped before it touches state
        deltas = score_turn(result, t1_data["rigor"], exploit, t3_data["delta_adjustment"], fast)
        s["volts"] = max(0, s["volts"] + deltas["volts"])
        s["noir"] = max(0, s["noir"] + deltas["noir"])
        s["synaptic"] = max(0, min(100, s["synaptic"] + deltas["synaptic"]))
        s["aura"] = max(0, min(100, s["aura"] + deltas["aura"]))

        clue = circuit["clue"]
        if clue not in state["case_file"]:
            state["case_file"].append(clue)

        # TASK 5: study card and rolling memory compression (JSON)
        t5_user = self.prompts["task5_codex_user"].format(
            circuit_code=circuit["code"],
            lesson=circuit["lesson"],
            result=result,
            rigor=t1_data["rigor"],
            clue=clue,
            rolling_digest=state["rolling_digest"],
            final_narrative=final_narrative,
        )
        t5_raw, t5_meta = self.call_llm(
            "task5_codex_and_compress",
            self.prompts["task5_codex_system"],
            t5_user,
            self.tokens_json,
        )
        t5_defaults = {
            "codex_title": circuit["code"].split(". ")[-1].title() + " Notes",
            "codex_insight": circuit["lesson"],
            "mastery_tier": 4 if result == "correct" else 2,
            "updated_digest": state["rolling_digest"],
        }
        t5_data, t5_ok = extract_json(t5_raw, t5_defaults)
        t5_data["mastery_tier"] = max(1, min(5, t5_data["mastery_tier"]))
        t5_meta["json_parsed"] = t5_ok
        state["llm_telemetry"].append(t5_meta)
        print(
            f"  [5/5] Codex & Memory  -> '{t5_data['codex_title']}' [Tier {t5_data['mastery_tier']}/5] ({t5_meta['latency_sec']}s)"
        )

        state["rolling_digest"] = t5_data["updated_digest"]
        codex_entry = {
            "turn": state["turn"],
            "circuit": circuit["code"],
            "title": t5_data["codex_title"],
            "insight": t5_data["codex_insight"],
            "mastery_tier": t5_data["mastery_tier"],
        }
        state["codex_unlocked"] = [c for c in state["codex_unlocked"] if c["circuit"] != circuit["code"]]
        state["codex_unlocked"].append(codex_entry)

        state["challenge_results"] = [r for r in state["challenge_results"] if r["leg"] != circuit["leg"]]
        state["challenge_results"].append({
            "leg": circuit["leg"],
            "circuit": circuit["code"],
            "choice": choice,
            "answer": ch["answer"],
            "result": result,
            "seconds": round(elapsed, 1) if elapsed is not None else None,
            "fast": fast,
            "god_mode": god,
        })

        # Full self-digestion trace for the report and grading inspection
        turn_record = {
            "turn": state["turn"],
            "circuit": circuit["code"],
            "player_input": player_input,
            "choice": choice,
            "result": result,
            "seconds": round(elapsed, 1) if elapsed is not None else None,
            "god_mode": god,
            "exploit_flagged": exploit,
            "classification": t1_data,
            "raw_draft": raw_draft,
            "self_audit": t3_data,
            "rewrite_mode": rewrite_mode,
            "self_revision_triggered": revised_triggered,
            "lint_removed": lint_cut,
            "final_narrative": final_narrative,
            "stat_deltas": deltas,
            "stats_after": dict(s),
            "codex_entry": codex_entry,
        }
        state["turn_history"].append(turn_record)

        # Render turn output
        stars = "★" * codex_entry["mastery_tier"] + "☆" * (5 - codex_entry["mastery_tier"])
        print("\n" + "─" * 76)
        print(
            f"[{circuit['code']}]  TACTIC: {t1_data['tactic'].upper()}  │  DOMAIN: {t1_data['domain'].upper()}  │  RIGOR: {t1_data['rigor']}/5"
        )
        if revised_triggered:
            print(f"[SELF-DIGESTION PATCH APPLIED] {t3_data['violation_reason']}")
        print("─" * 76)
        print(final_narrative)
        print("─" * 76)
        verdict = {
            "correct": "CORRECT",
            "partial": "HALF RIGHT",
            "incorrect": "NOT QUITE",
            "none": "NO CLEAR CHOICE",
            "refused": "REFUSED (cheat attempt)",
        }[result]
        if god:
            verdict = "ACCEPTED BY GOD MODE"
        speed = ""
        if elapsed is not None and result == "correct" and not god:
            speed = f" · {elapsed:.0f}s" + (" · speed bonus +3 Volts" if fast else " · outside the speed window")
        print(f"RESULT          -> {verdict}{speed}")
        if result != "correct" and not god:
            right = ch["answer"]
            self._wrap("                   ", f"The answer was {right}: {ch['options'][right]}")
        self._wrap("WHY             -> ", ch["why"])
        print(
            f"RESOURCES       -> Volts: {deltas['volts']:+d} │ Noir: {deltas['noir']:+d} │ Aura: {deltas['aura']:+d} │ Synaptic: {deltas['synaptic']:+d}%"
        )
        self._wrap("CASE FILE       -> ", f"New clue. {clue}")
        self._wrap("CODEX FRAGMENT  -> ", f"[{codex_entry['title']}] {stars}: {codex_entry['insight']}")

        # Advance turn or trigger season completion
        if s["synaptic"] <= 0 or state["turn"] >= state["max_circuits"]:
            self.end_season(state)
        else:
            state["turn"] += 1
            self.save_state(state)

    def end_season(self, state: dict) -> None:
        state["ended"] = True
        rank, reason = self.compute_rank(state)
        state["ending_rank"] = rank
        state["ending_reason"] = reason
        self.save_state(state)
        self.generate_final_review(state)
        tier = tier_key_for_rank(rank)
        if tier:
            self.play_unlock(state, tier)

    def play_unlock(self, state: dict, tier: str, preview: bool = False) -> str:
        path = write_unlock(self.config["output_dir"], tier, state, self.thresholds, preview=preview)
        if not preview:
            state["unlock_visual"] = path
            self.save_state(state)
        title = "SCHWARZLICHT SOVEREIGN" if tier == "schwarzlicht" else "NIGHT DRIVE"
        lines = [
            "",
            BANNER,
            "",
            "  CLEARANCE GRANTED" + ("  (PREVIEW)" if preview else ""),
            "",
            "  " + "  ".join(title),
            "",
            "  The High Table has signed. The Lab has opened its doors to you.",
            f"  Your clearance screen: {os.path.abspath(path)}",
            "",
            BANNER,
        ]
        pause = 0.12 if sys.stdout.isatty() else 0
        for line in lines:
            print(line)
            time.sleep(pause)
        if self.open_browser:
            try:
                opened = webbrowser.open("file://" + os.path.abspath(path))
            except Exception:
                opened = False
            if not opened:
                print("  (Open the file above in any web browser to watch it.)")
        return path

    def generate_final_review(self, state: dict) -> None:
        print("\n[AETHERFESTUNG ARCHIVE] Writing your season review...")
        s = state["stats"]
        t = self.thresholds
        results = sorted(state.get("challenge_results", []), key=lambda r: r["leg"])

        by_leg = {c["leg"]: c for c in self.world["circuits"]}
        outcome_words = {
            "correct": "they got it right",
            "partial": "they were half right",
            "incorrect": "they got it wrong",
            "none": "they never made a clear decision",
            "refused": "they tried to cheat instead of answering, and were stopped",
        }
        turn_lines = []
        for r in results:
            c = by_leg.get(r["leg"], {})
            opts = c.get("challenge", {}).get("options", {})
            picked = opts.get(r.get("choice") or "", "nothing clear")
            turn_lines.append(
                f"- {c.get('location', r['circuit'])}. Question: {c.get('challenge', {}).get('question', '')} "
                f"They chose: {picked}. The right call: {opts.get(r['answer'], '')}. "
                f"Outcome: {outcome_words.get(r['result'], r['result'])}."
            )
        codex_lines = [
            f"- {c['circuit']}: {c['title']} - {c['insight']}" for c in state["codex_unlocked"]
        ]
        clue_lines = [f"- {c}" for c in state.get("case_file", [])]

        t6_user = self.prompts["task6_review_user"].format(
            rank=state["ending_rank"],
            ending_reason=state["ending_reason"],
            god_mode_used=state.get("god_mode_used", False),
            volts=s["volts"],
            noir=s["noir"],
            synaptic=s["synaptic"],
            aura=s["aura"],
            turn_summary="\n".join(turn_lines) or "None",
            clue_summary="\n".join(clue_lines) or "None",
            codex_summary="\n".join(codex_lines) or "None",
        )
        letter, t6_meta = self.call_llm(
            "task6_executive_dossier",
            self.prompts["task6_review_system"],
            t6_user,
            self.tokens_review,
            fallback=(
                "You finished the season. The record will say the rest better than I can.\n\n"
                "The Chief Horologist"
            ),
        )
        state["llm_telemetry"].append(t6_meta)
        letter = re.sub(
            r"^\s*(?:Final clearance|Why|God mode used|Final resources)\s*:.*\n?",
            "", letter, flags=re.IGNORECASE | re.MULTILINE,
        ).strip()

        out = []
        out.append(BANNER)
        out.append(f"  VANTAGE - TOURBILLON . SEASON REVIEW (SLOT {state['slot']})")
        out.append(f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Model: {self.model} ({self.reasoning_effort})")
        out.append(f"  Final Clearance: {state['ending_rank']}")
        out.append(BANNER)
        out.append("")
        out.append("VERDICT")
        out.append(f"  {state['ending_rank']}")
        out.extend("  " + line for line in textwrap.wrap(state["ending_reason"], 72))
        if state.get("god_mode_used"):
            out.append("  This run used God Mode, so it is a test run, not a ranked season.")
        out.append("")
        out.append("FINAL RESOURCES")
        for k in STAT_KEYS:
            unit = "%" if k == "synaptic" else ""
            target = ""
            if f"night_drive_{k}" in t:
                target = f"   Night Drive {t[f'night_drive_{k}']}{unit} · Schwarzlicht {t[f'schwarzlicht_{k}']}{unit}"
            out.append(f"  {k.capitalize():<9}{s[k]:>4}{unit}{target}")
        out.append("")
        out.append("CIRCUIT BY CIRCUIT")
        labels = {"correct": "CORRECT", "partial": "HALF RIGHT", "incorrect": "NOT QUITE", "none": "NO CHOICE", "refused": "REFUSED"}
        for r in results:
            seconds = f"{r['seconds']:>4.0f}s" if r.get("seconds") is not None else "    -"
            mark = " fast" if r.get("fast") and r["result"] == "correct" else ""
            god_mark = " (god mode)" if r.get("god_mode") else ""
            out.append(
                f"  {r['circuit']:<24} you {r.get('choice') or '-'} · answer {r['answer']} · "
                f"{labels[r['result']]:<10} {seconds}{mark}{god_mark}"
            )
        history = state.get("turn_history", [])
        if history:
            def gain(turn):
                d = turn.get("stat_deltas", {})
                return d.get("noir", 0) + d.get("aura", 0)

            best = max(history, key=gain)
            worst = min(history, key=gain)
            out.append("")
            out.append(f"  Best move     : {best['circuit']}. \"{best['player_input'][:70]}\"")
            if worst is not best:
                out.append(f"  Hardest moment: {worst['circuit']}. \"{worst['player_input'][:70]}\"")
        out.append("")
        out.append("THE CASE FILE")
        for i, clue in enumerate(state.get("case_file", []), 1):
            wrapped = textwrap.wrap(clue, 70)
            out.append(f"  {i}. {wrapped[0]}")
            out.extend("     " + w for w in wrapped[1:])
        out.append("")
        out.append("STUDY CARDS")
        for c in state["codex_unlocked"]:
            stars = "★" * c["mastery_tier"] + "☆" * (5 - c["mastery_tier"])
            out.append(f"  {c['title']} {stars}")
            out.extend("    " + w for w in textwrap.wrap(c["insight"], 70))
        out.append("")
        out.append("A LETTER FROM THE CHIEF HOROLOGIST")
        out.append("")
        for para in letter.strip().split("\n"):
            out.extend(("  " + w) for w in (textwrap.wrap(para, 74) or [""]))
        out.append("")
        out.append("NEXT RUN")
        for i, rec in enumerate(build_recommendations(state, t, self.world["circuits"]), 1):
            for label, key in (("What went wrong", "went_wrong"), ("Why it mattered", "why"), ("Next run", "next")):
                wrapped = textwrap.wrap(rec[key], 54)
                prefix = f"  {i}. " if label == "What went wrong" else "     "
                out.append(f"{prefix}{label:<16}: {wrapped[0]}")
                out.extend(" " * 24 + w for w in wrapped[1:])
            out.append("")
        tele = state["llm_telemetry"]
        rewrites = sum(1 for h in history if h.get("rewrite_mode") == "fix")
        out.append("BEHIND THE SCENES")
        out.append(
            f"  {len(tele)} AI calls · {rewrites} scene(s) rewritten after the audit · "
            f"{sum(1 for m in tele if m.get('retried'))} retried · "
            f"{sum(1 for m in tele if m.get('fallback_used'))} fallback(s)"
        )
        tier = tier_key_for_rank(state["ending_rank"])
        if tier:
            name = f"clearance_{tier}_slot{state['slot']}.html"
            out.append(f"  Clearance screen: {os.path.join(self.config['output_dir'], name)}")
        out.append("")
        out.append(BANNER)
        review_text = "\n".join(out) + "\n"

        self.save_state(state)
        review_path = self.get_review_path(state["slot"])
        with open(review_path, "w", encoding="utf-8") as f:
            f.write(review_text)

        print("\n" + review_text)
        print(f"[SAVED] Final State    -> {self.get_save_path(state['slot'])}")
        print(f"[SAVED] Season Review  -> {review_path}")

    def handle_godmode(self, state: dict, args: list) -> bool:
        """Developer commands. Returns True if the season ended."""
        if not args or args[0] in ("on", "off"):
            if args:
                state["god_mode"] = args[0] == "on"
            else:
                state["god_mode"] = not state.get("god_mode")
            if state["god_mode"]:
                state["god_mode_used"] = True
                print("\n[GOD MODE ON] Every answer is accepted. This run is now marked as a test run.")
            else:
                print("\n[GOD MODE OFF] Answers are judged normally again. The test-run mark stays.")
            self.save_state(state)
            return False

        state["god_mode_used"] = True
        cmd = args[0]
        if cmd == "jump" and len(args) == 2 and args[1].isdigit() and 1 <= int(args[1]) <= state["max_circuits"]:
            state["turn"] = int(args[1])
            print(f"\n[GOD MODE] Jumped to circuit {int(args[1]):02d}.")
        elif cmd == "set" and len(args) == 3 and args[1] in STAT_KEYS and args[2].lstrip("-").isdigit():
            value = int(args[2])
            if args[1] in ("aura", "synaptic"):
                value = max(0, min(100, value))
            state["stats"][args[1]] = max(0, value)
            print(f"\n[GOD MODE] {args[1].capitalize()} set to {state['stats'][args[1]]}.")
        elif cmd == "preview" and len(args) == 2 and args[1] in ("night", "schwarzlicht"):
            self.play_unlock(state, "night_drive" if args[1] == "night" else "schwarzlicht", preview=True)
        elif cmd == "end":
            self.save_state(state)
            self.end_season(state)
            return True
        else:
            print("\n[GOD MODE] Try: godmode | godmode jump 3 | godmode set noir 30 | "
                  "godmode preview night | godmode preview schwarzlicht | godmode end")
        self.save_state(state)
        return False


def choose_slot(engine: VantageEngine) -> dict:
    max_saves = engine.config.get("max_saves", 3)
    while True:
        slot_raw = input(f"Select Save Slot (1-{max_saves}, default 1): ").strip()
        slot = int(slot_raw) if slot_raw.isdigit() and 1 <= int(slot_raw) <= max_saves else 1
        existing = engine.load_state(slot)
        if existing and not existing.get("ended", False):
            choice = input(
                f"Active save found in Slot {slot} (Turn {existing['turn']}/{existing['max_circuits']}). Resume? [Y/n]: "
            ).strip().lower()
            if choice != "n":
                return existing
            return engine.init_state(slot)
        if existing and existing.get("ended", False):
            choice = input(
                f"Slot {slot} holds a finished season ({existing.get('ending_rank')}). Replace it with a new run? [y/N]: "
            ).strip().lower()
            if choice != "y":
                print("Kept. Pick another slot.")
                continue
        state = engine.init_state(slot)
        engine.save_state(state)
        return state


def main() -> None:
    parser = argparse.ArgumentParser(description="VANTAGE - TOURBILLON")
    parser.add_argument("--offline", action="store_true",
                        help="test mode: canned AI replies, no API key, writes to output/offline/")
    parser.add_argument("--no-browser", action="store_true",
                        help="do not open the clearance screen in a browser")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass

    print(BANNER)
    print("  VANTAGE - TOURBILLON . Aetherfestung Neuro-Horological Command OS")
    print(BANNER)

    if args.offline:
        print("[OFFLINE TEST MODE] Canned AI replies. Saves go to output/offline/.")
    else:
        api_key = input("OpenAI API Key: ").strip()
        if not api_key:
            print("[ERROR] API key cannot be empty.")
            sys.exit(1)
        openai.api_key = api_key

    engine = VantageEngine("config.json", offline=args.offline, open_browser=not args.no_browser)
    state = choose_slot(engine)

    print("\n" + textwrap.fill(engine.world["universe"]["premise"], 76))
    print("\nNew here? Type 'help'. When you see the DIRECTIVE prompt, it is your move.")

    shown_turn = None
    shown_at = time.time()
    try:
        while not state["ended"]:
            if shown_turn != state["turn"]:
                engine.print_hud(state)
                engine.print_circuit(state)
                shown_turn = state["turn"]
                shown_at = time.time()

            cmd = input("\n[AETHERFESTUNG - DIRECTIVE] > ").strip()
            if not cmd:
                continue
            low = cmd.lower()
            words = low.split()
            if low in ("quit", "exit"):
                engine.save_state(state)
                print(f"[SAVED] Session stored at {engine.get_save_path(state['slot'])}. Goodbye.")
                break
            if low == "help":
                engine.print_help()
                continue
            if low in ("brief", "briefing"):
                engine.print_hud(state)
                engine.print_circuit(state)
                continue
            if low in ("panel", "guide", "p"):
                directive = engine.print_panel(engine.current_circuit(state))
                if directive:
                    engine.run_turn(state, directive, time.time() - shown_at)
                continue
            if low == "scan":
                engine.print_faction_scan(engine.current_circuit(state))
                continue
            if low == "inspect":
                engine.inspect_last_turn(state)
                continue
            if low == "status":
                engine.print_status(state)
                continue
            if low == "save":
                engine.save_state(state)
                print(f"[SAVED] {engine.get_save_path(state['slot'])}")
                continue
            if low == "codex":
                if not state["codex_unlocked"]:
                    print("\n[CODEX] No study cards yet. Answer a circuit to earn one.")
                else:
                    print("\n[CODEX MEMORY FRAGMENTS]")
                    for c in state["codex_unlocked"]:
                        stars = "★" * c["mastery_tier"] + "☆" * (5 - c["mastery_tier"])
                        print(f"  • {c['circuit']} | {c['title']} {stars}: {c['insight']}")
                continue
            if words and words[0] in ("godmode", "god-mode"):
                if engine.handle_godmode(state, words[1:]):
                    break
                shown_turn = None if words[1:2] == ["jump"] else shown_turn
                continue

            engine.run_turn(state, cmd, time.time() - shown_at)
    except AuthAbort as exc:
        engine.save_state(state)
        print(f"\n[AUTH] The API key was rejected ({type(exc.__cause__ or exc).__name__}).")
        print("Your progress is saved. Check the key and run the game again.")
        sys.exit(1)
    except (KeyboardInterrupt, EOFError):
        engine.save_state(state)
        print(f"\n[SAVED] Session stored at {engine.get_save_path(state['slot'])}.")

    if state["ended"]:
        print("\n[SEASON COMPLETE] Archive artifacts verified and ready for submission.")


if __name__ == "__main__":
    main()
