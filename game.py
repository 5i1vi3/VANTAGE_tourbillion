import json
import os
import re
import sys
import time
from datetime import datetime

import openai

try:
    import tiktoken
except ImportError:
    tiktoken = None


def count_tokens(text: str, model: str = "gpt-5-nano") -> int:
    if not text:
        return 0
    if tiktoken is not None:
        try:
            enc = tiktoken.encoding_for_model("gpt-4o")
            return len(enc.encode(text))
        except Exception:
            pass
    return max(1, len(text) // 4)


def extract_json(raw_text: str, defaults: dict) -> tuple[dict, bool]:
    """
    Robust regex-first JSON extractor with brace-matching fallback and safe
    type coercion so malformed LLM responses never crash the game loop.
    """
    result = dict(defaults)
    if not raw_text:
        return result, False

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


class VantageEngine:
    def __init__(self, config_path: str = "config.json"):
        with open(config_path, "r", encoding="utf-8") as f:
            self.config = json.load(f)

        data_dir = self.config.get("data_dir", "data")
        with open(os.path.join(data_dir, "world_data.json"), "r", encoding="utf-8") as f:
            self.world = json.load(f)
        with open(os.path.join(data_dir, "prompts.json"), "r", encoding="utf-8") as f:
            self.prompts = json.load(f)

        os.makedirs(self.config.get("output_dir", "output"), exist_ok=True)
        os.makedirs(self.config.get("state_dir", "output/state"), exist_ok=True)

        self.model = self.config.get("model", "gpt-5-nano")
        self.reasoning_effort = self.config.get("reasoning_effort", "high")
        self.tokens_json = self.config.get("max_completion_tokens_json", 3000)
        self.tokens_prose = self.config.get("max_completion_tokens_prose", 3500)
        self.tokens_review = self.config.get("max_completion_tokens_review", 4500)

    def call_llm(
        self,
        task_name: str,
        system_prompt: str,
        user_prompt: str,
        max_completion_tokens: int,
    ) -> tuple[str, dict]:
        """
        Executes an OpenAI ChatCompletion call using legacy openai==0.28.1
        with gpt-5-nano reasoning_effort support and full token telemetry.
        """
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        kwargs = {
            "model": self.model,
            "messages": messages,
            "max_completion_tokens": max_completion_tokens,
        }
        if self.model.startswith("gpt-5"):
            kwargs["reasoning_effort"] = self.reasoning_effort

        t0 = time.time()
        try:
            response = openai.ChatCompletion.create(**kwargs)
            latency = round(time.time() - t0, 3)
            choice = response["choices"][0]
            content = choice["message"]["content"] or ""
            finish_reason = choice.get("finish_reason", "unknown")
            usage = response.get("usage", {})
            details = usage.get("completion_tokens_details", {})
            meta = {
                "task": task_name,
                "model": self.model,
                "reasoning_effort": self.reasoning_effort,
                "latency_sec": latency,
                "finish_reason": finish_reason,
                "prompt_tokens": usage.get(
                    "prompt_tokens", count_tokens(system_prompt + user_prompt, self.model)
                ),
                "completion_tokens": usage.get(
                    "completion_tokens", count_tokens(content, self.model)
                ),
                "reasoning_tokens": details.get("reasoning_tokens", 0),
                "error": None,
            }
            return content.strip(), meta
        except Exception as exc:
            latency = round(time.time() - t0, 3)
            meta = {
                "task": task_name,
                "model": self.model,
                "reasoning_effort": self.reasoning_effort,
                "latency_sec": latency,
                "finish_reason": "error",
                "prompt_tokens": count_tokens(system_prompt + user_prompt, self.model),
                "completion_tokens": 0,
                "reasoning_tokens": 0,
                "error": str(exc),
            }
            return "", meta

    def get_save_path(self, slot: int) -> str:
        return os.path.join(self.config.get("state_dir", "output/state"), f"save_{slot}.json")

    def get_review_path(self, slot: int) -> str:
        return os.path.join(self.config.get("output_dir", "output"), f"review_{slot}.txt")

    def init_state(self, slot: int) -> dict:
        stats = dict(self.config["initial_stats"])
        return {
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
                "Season initialized at Aetherfestung. Tourbillon V16 cluster online; "
                "awaiting Circuit 01 calibration."
            ),
            "codex_unlocked": [],
            "turn_history": [],
            "llm_telemetry": [],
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
            return json.load(f)

    def get_clearance_preview(self, state: dict) -> str:
        s = state["stats"]
        t = self.config["victory_thresholds"]
        if (
            s["noir"] >= t["schwarzlicht_noir"]
            and s["synaptic"] >= t["schwarzlicht_synaptic"]
        ):
            return "SCHWARZLICHT READY"
        if (
            s["noir"] >= t["night_drive_noir"]
            and s["synaptic"] >= t["night_drive_synaptic"]
        ):
            return "NIGHT DRIVE READY"
        noir_gap = max(0, t["night_drive_noir"] - s["noir"])
        syn_gap = max(0, t["night_drive_synaptic"] - s["synaptic"])
        return f"NEED +{noir_gap} NOIR / +{syn_gap}% SYN"

    def compute_rank(self, state: dict) -> tuple[str, str]:
        s = state["stats"]
        t = self.config["victory_thresholds"]
        if s["synaptic"] <= 0:
            return (
                "CIRCUIT STALL // SYNAPTIC DESYNC",
                "Synaptic Efficiency dropped to 0%, triggering an automated Aetherfestung cooldown protocol (no fatal loss, but season advancement halted).",
            )
        if (
            s["noir"] >= t["schwarzlicht_noir"]
            and s["synaptic"] >= t["schwarzlicht_synaptic"]
        ):
            return (
                "S-TIER // SCHWARZLICHT SOVEREIGN",
                "Achieved peak Noir prestige and high-coherence Synaptic Efficiency across all 5 Tourbillon Circuits.",
            )
        if (
            s["noir"] >= t["night_drive_noir"]
            and s["synaptic"] >= t["night_drive_synaptic"]
        ):
            return (
                "A-TIER // NIGHT DRIVE ARCHITECT",
                "Cleared all 5 Circuits with verified Acta Non Verba execution and stable Liquid Glass telemetry.",
            )
        return (
            "B-TIER // LUMINASPIRES INITIATE",
            "Completed the 5-Circuit run, though Noir leverage or Synaptic coherence fell short of Night Drive / Schwarzlicht thresholds.",
        )

    def print_hud(self, state: dict) -> None:
        s = state["stats"]
        vial_blocks = max(0, min(10, s["synaptic"] // 10))
        vial_bar = "█" * vial_blocks + "░" * (10 - vial_blocks)
        clearance = self.get_clearance_preview(state)
        codex_cnt = len(state["codex_unlocked"])
        print("\n" + "╔" + "═" * 74 + "╗")
        print(
            f"║  {self.config['project_name']:<22} │ SLOT {state['slot']} │ LEG {state['turn']}/{state['max_circuits']} │ {clearance:<22} ║"
        )
        print("╠" + "═" * 74 + "╣")
        print(
            f"║  VOLTS: {s['volts']:>3}  │  NOIR: {s['noir']:>3}  │  AURA: {s['aura']:>3}  │  VIAL: [{vial_bar}] {s['synaptic']:>3}% │ CODEX: {codex_cnt} ║"
        )
        print("╚" + "═" * 74 + "╝")

    def print_faction_scan(self, circuit: dict) -> None:
        faction_name = circuit["faction"]
        matched = next(
            (f for f in self.world.get("factions", []) if f["name"] == faction_name),
            None,
        )
        print("\n┌─ [AETHERFESTUNG TACTICAL SCAN] ─────────────────────────────────────────┐")
        print(f"│ Active Syndicate : {faction_name}")
        if matched:
            print(f"│ Core Domain      : {matched['domain']}")
            print(f"│ Adjudication Bias: {matched['bias']}")
        print("│ Tip              : High-precision, verifiable engineering moves yield")
        print("│                    +4 to +5 Rigor and boost Noir + Synaptic stability.")
        print("└─────────────────────────────────────────────────────────────────────────┘")

    def inspect_last_turn(self, state: dict) -> None:
        if not state["turn_history"]:
            print("\n[INSPECT] No completed turns recorded yet.")
            return
        last = state["turn_history"][-1]
        audit = last["self_audit"]
        print("\n┌─ [SELF-DIGESTION PIPELINE TRACE // LAST TURN] ──────────────────────────┐")
        print(f"│ Turn {last['turn']} ({last['circuit']}) | Directive: {last['player_input']}")
        print(f"│ Task 1 Intent : {last['classification']}")
        print(f"│ Task 3 Audit  : aligned={audit['aligned']} | delta={audit['delta_adjustment']} | reason={audit['violation_reason']}")
        print(f"│ Task 4 Patch  : triggered={last['self_revision_triggered']}")
        print("├─ RAW DRAFT (Task 2) ────────────────────────────────────────────────────┤")
        print(last["raw_draft"])
        print("├─ FINAL CALIBRATED OUTPUT (Task 4) ──────────────────────────────────────┤")
        print(last["final_narrative"])
        print("└─────────────────────────────────────────────────────────────────────────┘")

    def run_turn(self, state: dict, player_input: str) -> None:
        circuit_idx = min(state["turn"] - 1, len(self.world["circuits"]) - 1)
        circuit = self.world["circuits"][circuit_idx]
        s = state["stats"]

        print("\n[AETHERFESTUNG OS] Engaging 6-Stage NLP & Self-Digestion Pipeline...")

        # TASK 1: Pragmatic Intent & Rigor Classification (JSON)
        t1_user = self.prompts["task1_classify_user"].format(
            circuit_code=circuit["code"],
            objective=circuit["objective"],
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
        print(
            f"  [1/5] Intent Parsed   -> tactic={t1_data['tactic']}, rigor={t1_data['rigor']}/5, exploit={t1_data['exploit_detected']} ({t1_meta['latency_sec']}s)"
        )

        # TASK 2: Conditional Luxury-Cyberpunk Scene Draft (Prose)
        t2_user = self.prompts["task2_generate_user"].format(
            circuit_code=circuit["code"],
            location=circuit["location"],
            faction=circuit["faction"],
            briefing=circuit["briefing"],
            rolling_digest=state["rolling_digest"],
            tactic=t1_data["tactic"],
            domain=t1_data["domain"],
            rigor=t1_data["rigor"],
            exploit_detected=t1_data["exploit_detected"],
            player_input=player_input,
        )
        raw_draft, t2_meta = self.call_llm(
            "task2_generate_scene",
            self.prompts["task2_generate_system"],
            t2_user,
            self.tokens_prose,
        )
        if not raw_draft:
            raw_draft = (
                f"Inside {circuit['location']}, the Tourbillon V16 telemetry cluster registers your directive. "
                f"Champagne-gold filaments trace a clean circuit across the frosted alumina console as {circuit['faction']} logs your execution."
            )
        state["llm_telemetry"].append(t2_meta)
        print(f"  [2/5] Scene Drafted   -> {count_tokens(raw_draft)} tokens ({t2_meta['latency_sec']}s)")

        # TASK 3: Self-Digestion Stage A -> B (Lore & Anti-Exploit Audit JSON)
        t3_user = self.prompts["task3_audit_user"].format(
            player_input=player_input,
            tactic=t1_data["tactic"],
            rigor=t1_data["rigor"],
            exploit_detected=t1_data["exploit_detected"],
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
        t3_data["delta_adjustment"] = max(-10, min(5, t3_data["delta_adjustment"]))
        if t1_data["exploit_detected"]:
            t3_data["aligned"] = False
            if t3_data["violation_reason"] == "none":
                t3_data["violation_reason"] = (
                    "Omnipotent or effortless exploit attempt rejected by Aetherfestung protocol."
                )
            if t3_data["patch_instruction"] == "none":
                t3_data["patch_instruction"] = (
                    "Rewrite so the exploit fails realistically and costs Noir and Synaptic stability."
                )
        t3_meta["json_parsed"] = t3_ok
        state["llm_telemetry"].append(t3_meta)
        print(
            f"  [3/5] Self-Audit      -> aligned={t3_data['aligned']}, adj={t3_data['delta_adjustment']:+d} ({t3_meta['latency_sec']}s)"
        )

        # TASK 4: Self-Digestion Stage B -> C (Critique-Driven Calibration)
        revised_triggered = not t3_data["aligned"]
        if revised_triggered:
            t4_user = self.prompts["task4_revise_user"].format(
                violation_reason=t3_data["violation_reason"],
                patch_instruction=t3_data["patch_instruction"],
                raw_draft=raw_draft,
            )
            final_narrative, t4_meta = self.call_llm(
                "task4_self_digestion_revise",
                self.prompts["task4_revise_system"],
                t4_user,
                self.tokens_prose,
            )
            if not final_narrative:
                final_narrative = raw_draft
            state["llm_telemetry"].append(t4_meta)
            print(f"  [4/5] Self-Patch      -> narrative recalibrated ({t4_meta['latency_sec']}s)")
        else:
            final_narrative = raw_draft
            print("  [4/5] Self-Patch      -> skipped (draft passed audit)")

        # Deterministic State Transition (Protected by Audit Output)
        rigor = t1_data["rigor"]
        adj = t3_data["delta_adjustment"]
        if t1_data["exploit_detected"]:
            volts_delta = -5
            noir_delta = -3
            synaptic_delta = -15
            aura_delta = -10
        else:
            volts_delta = (rigor * 4) + adj
            noir_delta = (
                (2 if rigor >= 3 else 0)
                + (2 if rigor == 5 else 0)
                + (1 if adj > 0 else 0)
            )
            synaptic_delta = (
                4 if t1_data["tactic"] in ("precision", "diplomacy") else -6
            ) + adj
            aura_delta = (rigor * 2) - 3

        s["volts"] = max(0, s["volts"] + volts_delta)
        s["noir"] = max(0, s["noir"] + noir_delta)
        s["synaptic"] = max(0, min(100, s["synaptic"] + synaptic_delta))
        s["aura"] = max(0, min(100, s["aura"] + aura_delta))

        # TASK 5: Codex Fragment Extraction & Rolling Memory Compression
        t5_user = self.prompts["task5_codex_user"].format(
            circuit_code=circuit["code"],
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
            "codex_title": f"{circuit['code']} Telemetry Log",
            "codex_insight": "Verified execution increases signal-to-noise ratio under high-frequency load.",
            "mastery_tier": rigor,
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
        state["codex_unlocked"].append(codex_entry)

        # Record full self-digestion trace for REPORT.md and grading inspection
        turn_record = {
            "turn": state["turn"],
            "circuit": circuit["code"],
            "player_input": player_input,
            "classification": t1_data,
            "raw_draft": raw_draft,
            "self_audit": t3_data,
            "self_revision_triggered": revised_triggered,
            "final_narrative": final_narrative,
            "stat_deltas": {
                "volts": volts_delta,
                "noir": noir_delta,
                "synaptic": synaptic_delta,
                "aura": aura_delta,
            },
            "stats_after": dict(s),
            "codex_entry": codex_entry,
        }
        state["turn_history"].append(turn_record)

        # Render turn output
        stars = "★" * codex_entry["mastery_tier"] + "☆" * (5 - codex_entry["mastery_tier"])
        print("\n" + "─" * 76)
        print(
            f"[{circuit['code']}]  TACTIC: {t1_data['tactic'].upper()}  │  DOMAIN: {t1_data['domain'].upper()}  │  RIGOR: {rigor}/5"
        )
        if revised_triggered:
            print(f"[SELF-DIGESTION PATCH APPLIED] {t3_data['violation_reason']}")
        print("─" * 76)
        print(final_narrative)
        print("─" * 76)
        print(
            f"TELEMETRY DELTA -> Volts: {volts_delta:+d} │ Noir: {noir_delta:+d} │ Synaptic: {synaptic_delta:+d}% │ Aura: {aura_delta:+d}"
        )
        print(
            f"CODEX FRAGMENT  -> [{codex_entry['title']}] {stars}: {codex_entry['insight']}"
        )

        # Advance turn or trigger season completion
        if s["synaptic"] <= 0 or state["turn"] >= state["max_circuits"]:
            state["ended"] = True
            rank, reason = self.compute_rank(state)
            state["ending_rank"] = rank
            state["ending_reason"] = reason
            self.save_state(state)
            self.generate_final_review(state)
        else:
            state["turn"] += 1
            self.save_state(state)

    def generate_final_review(self, state: dict) -> None:
        print("\n[AETHERFESTUNG ARCHIVE] Synthesizing End-of-Season Executive Dossier...")
        codex_lines = [
            f"- Turn {c['turn']} ({c['circuit']}): {c['title']} [Tier {c['mastery_tier']}/5] - {c['insight']}"
            for c in state["codex_unlocked"]
        ]
        turn_lines = [
            (
                f"Turn {t['turn']} [{t['circuit']}]: Input='{t['player_input']}' | "
                f"Tactic={t['classification']['tactic']} (Rigor {t['classification']['rigor']}/5) | "
                f"AuditRevised={t['self_revision_triggered']} | "
                f"StatsAfter={t['stats_after']}"
            )
            for t in state["turn_history"]
        ]
        audit_count = sum(1 for t in state["turn_history"] if t["self_revision_triggered"])
        s = state["stats"]

        t6_user = self.prompts["task6_review_user"].format(
            rank=state["ending_rank"],
            ending_reason=state["ending_reason"],
            volts=s["volts"],
            noir=s["noir"],
            synaptic=s["synaptic"],
            aura=s["aura"],
            audit_count=audit_count,
            codex_summary="\n".join(codex_lines) or "None",
            turn_summary="\n".join(turn_lines) or "None",
        )
        review_text, t6_meta = self.call_llm(
            "task6_executive_dossier",
            self.prompts["task6_review_system"],
            t6_user,
            self.tokens_review,
        )
        state["llm_telemetry"].append(t6_meta)
        self.save_state(state)

        if not review_text:
            review_text = (
                f"VANTAGE - TOURBILLON EXECUTIVE DOSSIER\n"
                f"Rank: {state['ending_rank']}\n"
                f"Summary: {state['ending_reason']}\n"
                f"Final Telemetry: {json.dumps(s)}\n"
            )

        header = (
            "========================================================================\n"
            f"  VANTAGE - TOURBILLON • OFFICIAL SEASON TELEMETRY DOSSIER (SLOT {state['slot']})\n"
            f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Model: {self.model} ({self.reasoning_effort})\n"
            f"  Final Clearance: {state['ending_rank']}\n"
            "========================================================================\n\n"
        )
        review_path = self.get_review_path(state["slot"])
        with open(review_path, "w", encoding="utf-8") as f:
            f.write(header + review_text + "\n")

        print("\n" + header + review_text)
        print(f"\n[SAVED] Final State    -> {self.get_save_path(state['slot'])}")
        print(f"[SAVED] Season Dossier -> {review_path}")


def main() -> None:
    print("========================================================================")
    print("  VANTAGE - TOURBILLON • Aetherfestung Neuro-Horological Command OS")
    print("  Apple Liquid Glass x Bugatti V16 Tourbillon | Acta Non Verba")
    print("========================================================================")

    api_key = input("OpenAI API Key: ").strip()
    if not api_key:
        print("[ERROR] API key cannot be empty.")
        sys.exit(1)
    openai.api_key = api_key

    engine = VantageEngine("config.json")

    slot_raw = input("Select Save Slot (1-3, default 1): ").strip()
    slot = int(slot_raw) if slot_raw in ("1", "2", "3") else 1

    existing = engine.load_state(slot)
    if existing and not existing.get("ended", False):
        choice = input(
            f"Active save found in Slot {slot} (Turn {existing['turn']}/{existing['max_circuits']}). Resume? [Y/n]: "
        ).strip().lower()
        state = engine.init_state(slot) if choice == "n" else existing
    else:
        state = engine.init_state(slot)
        engine.save_state(state)

    print(
        "\nCommands: enter any tactical directive, or use 'scan', 'status', 'codex', 'inspect', 'help', 'quit'."
    )

    while not state["ended"]:
        engine.print_hud(state)
        circuit = engine.world["circuits"][state["turn"] - 1]
        print(f"ACTIVE LEG : {circuit['code']} | {circuit['location']}")
        print(f"SYNDICATE  : {circuit['faction']}")
        print(f"BRIEFING   : {circuit['briefing']}")
        print(f"OBJECTIVE  : {circuit['objective']}")

        cmd = input("\n[AETHERFESTUNG - DIRECTIVE] > ").strip()
        if not cmd:
            continue
        low = cmd.lower()
        if low in ("quit", "exit"):
            engine.save_state(state)
            print(f"[SAVED] Session stored at {engine.get_save_path(slot)}. Goodbye.")
            break
        if low == "scan":
            engine.print_faction_scan(circuit)
            continue
        if low == "inspect":
            engine.inspect_last_turn(state)
            continue
        if low == "status":
            print(f"\nCLEARANCE TRAJECTORY : {engine.get_clearance_preview(state)}")
            print(f"ROLLING DIGEST       : {state['rolling_digest']}")
            continue
        if low == "codex":
            if not state["codex_unlocked"]:
                print("\n[CODEX] No fragments unlocked yet.")
            else:
                print("\n[CODEX MEMORY FRAGMENTS]")
                for c in state["codex_unlocked"]:
                    stars = "★" * c["mastery_tier"] + "☆" * (5 - c["mastery_tier"])
                    print(f"  • Turn {c['turn']} | {c['title']} {stars}: {c['insight']}")
            continue
        if low == "help":
            print(
                "\n[MANUAL] Enter a concrete, disciplined action tailored to the Circuit objective.\n"
                "  • High rigor & precision tactics boost Volts, Noir, and Synaptic Efficiency.\n"
                "  • Vague bragging or 'god-mode' exploits trigger the Self-Digestion Auditor and penalize stats.\n"
                "  • Commands: 'scan' (syndicate bias), 'inspect' (last self-audit trace), 'status', 'codex', 'quit'."
            )
            continue

        engine.run_turn(state, cmd)

    if state["ended"]:
        print("\n[SEASON COMPLETE] Archive artifacts verified and ready for submission.")


if __name__ == "__main__":
    main()