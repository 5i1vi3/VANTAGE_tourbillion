# VANTAGE - TOURBILLON
A Luxury-Cyberpunk Neuro-Horological Command RPG (`gpt-5-nano` | `openai==0.28.1`)

*For 115-1 IAI Lab2.2*

## Setup & Execution (macOS 
in the `VANTAGE_tourbillion` project folder:
[MacOS]
```bash
conda activate nlp_lab
pip install -r requirements.txt
python3 game.py
```

[Windows]

## 1. Premise & Universe
**VANTAGE - TOURBILLON** reimagines cyberpunk through an engineering lens.
Player pilots a 5-leg seasonal progression (**Circuits 01 - 05**: *Ignition ➝ Pressure ➝ Apex ➝ Redline ➝ Final Lap*), balancing **Volts** (execution velocity), **Noir** (prestige equity), **Aura** (credibility), and your **Liquid Glass Focus Vial** (`Synaptic Efficiency %`) to unlock **Night Drive** or **Schwarzlicht Sovereign** clearance.
Location: Set in **Leuchttiverß** (*Luminaspires* district, *Aetherfestung* command center)

---

## 2. Multi-Task NLP & Self-Digestion Architecture

1. **Task 1 — Intent & Rigor Classification:** Player enters any text as answer; the system parses player free-text directives into `{tactic, domain, rigor, exploit_detected}`.
2. **Task 2 — Conditional Scene Generation:** Generates bespoke *Aetherfestung* narrative outcomes conditioned on Circuit state and Task 1 output.
3. **Task 3 — Self-Digestion Lore & Anti-Exploit Audit:** The LLM digests its own Task 2 draft against `data/world_data.json` rules to catch "god-mode" exploits, tonal drift, or stat mismatches.
4. **Task 4 — Critique-Driven Narrative Calibration:** If Task 3 flags `aligned: false`, the LLM digests both the raw draft and the audit critique to rewrite the scene before display.
5. **Task 5 — Codex Extraction & Rolling Memory Compression:** Distills each turn into a structured **Codex Memory Fragment** and updates a compact `rolling_digest`.
6. **Task 6 — End-of-Season Executive Dossier (`output/review_1.txt`):** Synthesizes the full playthrough telemetry into an analytical post-mortem.

---

## 3. Gameplay Manual
activated with `help` in the game:

Enter a concrete, disciplined action tailored to the Circuit objective.
  • High rigor & precision tactics boost Volts, Noir, and Synaptic Efficiency.
  • Vague bragging or 'god-mode' exploits trigger the Self-Digestion Auditor and penalize stats.
  • Commands: 'scan' (syndicate bias), 'inspect' (last self-audit trace), 'status', 'codex', 'quit'.
