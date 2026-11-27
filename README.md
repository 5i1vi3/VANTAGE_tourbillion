# VANTAGE - TOURBILLON
A Luxury-Cyberpunk Neuro-Horological Command RPG (`gpt-5-nano` | `openai==0.28.1`)
*For 115-1 IAI Lab2.2*

## 1. Premise & Universe
Set in **Leuchttiverß** (*Luminaspires* district, *Aether-Festung* command center), **VANTAGE - TOURBILLON** reimagines cyberpunk through an **Apple Liquid Glass × Bugatti Tourbillon V16** luxury engineering lens. Guided by the motto ***Acta Non Verba***, you pilot a 5-leg seasonal progression (**Circuits 01–05**: *Ignition $\rightarrow$ Pressure $\rightarrow$ Apex $\rightarrow$ Redline $\rightarrow$ Final Lap*), balancing **Volts** (execution velocity), **Noir** (prestige equity), **Aura** (credibility), and your **Liquid Glass Focus Vial** (`Synaptic Efficiency %`) to unlock **Night Drive** or **Schwarzlicht Sovereign** clearance.

## 2. Multi-Task NLP & Self-Digestion Architecture
Every turn executes a **6-task NLP pipeline** with an explicit **3-stage self-digestion loop**:
1. **Task 1 — Intent & Rigor Classification (`JSON`):** Parses player free-text directives into `{tactic, domain, rigor, exploit_detected}`.
2. **Task 2 — Conditional Scene Generation (`Prose`):** Generates bespoke *Aether-Festung* narrative outcomes conditioned on Circuit state and Task 1 output.
3. **Task 3 — Self-Digestion Lore & Anti-Exploit Audit (`JSON`):** The LLM digests its own Task 2 draft against `data/world_data.json` rules to catch "god-mode" exploits, tonal drift, or stat mismatches.
4. **Task 4 — Critique-Driven Narrative Calibration (`Prose`):** If Task 3 flags `aligned: false`, the LLM digests both the raw draft and the audit critique to rewrite the scene before display.
5. **Task 5 — Codex Extraction & Rolling Memory Compression (`JSON`):** Distills each turn into a structured **Codex Memory Fragment** and updates a compact `rolling_digest`.
6. **Task 6 — End-of-Season Executive Dossier (`output/review_1.txt`):** Synthesizes the full playthrough telemetry into an analytical post-mortem.

## 3. Setup & Execution (macOS / Conda `nlp_lab`)
```bash
conda activate nlp_lab
pip install -r requirements.txt
python3 game.py
