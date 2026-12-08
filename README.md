# VANTAGE - TOURBILLON
A Luxury-Cyberpunk Neuro-Horological Command RPG (`gpt-5-nano` | `openai==0.28.1`)

*For 115-1 IAI Lab2.2*

## Setup & Execution (macOS & Windows)
in the `VANTAGE_tourbillion` project folder:

**[MacOS]**

```bash
conda activate nlp_lab
pip install -r requirements.txt
python3 game.py
```

**[Windows]**

1. **Prerequisites:** Python 3.10 or newer through [Anaconda](https://www.anaconda.com/download) or Miniconda, and an OpenAI API key with access to `gpt-5-nano`.
2. **Environment:** open **Anaconda Prompt** from the Start menu (not plain `cmd`, which usually cannot find `conda`). Create the environment once, then activate it:
   ```bat
   conda create -n nlp_lab python=3.11
   conda activate nlp_lab
   ```
3. **Install and launch** from the project folder:
   ```bat
   cd path\to\VANTAGE_tourbillion
   pip install -r requirements.txt
   python game.py
   ```
   On Windows the command is `python`, not `python3`. Keep `openai==0.28.1` exactly as pinned; a newer `openai` package removes `openai.ChatCompletion` and the game will not start.
4. **API key:** see [API key](#api-key) below. Same on both systems.
5. **Troubleshooting**

   | Symptom | Fix |
   |---|---|
   | `'conda' is not recognized` | Use Anaconda Prompt, or run `conda init` once and reopen the terminal. |
   | `AttributeError: module 'openai' has no attribute 'ChatCompletion'` | `pip install openai==0.28.1` |
   | `[AUTH] The API key was rejected` | The key is wrong, expired or has no `gpt-5-nano` access. The game saves and exits; relaunch and paste a valid key. |
   | Symbols such as `𖥔 ✦ ꒰ঌ` show as boxes or `?` | Cosmetic only. Use **Windows Terminal**, which renders them; the game never crashes on them. |
   | Unlock screen does not open | Open `output\clearance_*.html` by double-clicking it. |

### API key
The game asks for the key every time it starts:
```
OpenAI API Key: 
```
Paste it ➝ press Enter.
The key is held in memory for that session only. It is never written to `config.json`, the save files, the review or the terminal output.
Do not paste the key into any file in this folder.

### Optional flags
```bash
python3 game.py --offline      # no API key, no network: built-in stand-in replies, outputs go to output/offline/
python3 game.py --no-browser   # do not open the unlock screen automatically
```
`--offline` is for testing the game loop only; its scenes are canned, not generated.

## 1. Premise & Universe
**VANTAGE - TOURBILLON** reimagines cyberpunk through an engineering lens.
Player pilots a 5-leg seasonal progression (**Circuits 01 - 05**: *Ignition ➝ Pressure ➝ Apex ➝ Redline ➝ Final Lap*), as the new engineer at Molsheim Lab in the week before a car launch, while someone inside sabotages it. Manage your resources and performance metrics to unlock **Night Drive** or **Schwarzlicht Sovereign** clearance.

- **Volts** (momentum, starts at 20): rises with every decision you commit to, most for a correct call with a clear reason. A correct answer inside the circuit's speed window adds +3. Never drops except for cheating.
- **Noir** (reputation with the High Table, starts at 5): the main clearance score. Earned only by correct (+3) or half-right (+1) answers, plus +1 when your reason uses the facts on screen.
- **Aura** (credibility, starts at 50): rises with correct, well-explained answers; falls with wrong answers (-2) and with answers that give no reason.
- **Synaptic Efficiency** (focus, 0-100%, starts at 75): +3 on a correct answer, -3 on a wrong one, -15 for a cheat attempt; the AI auditor can nudge it by -5 to +3. *At 0% the season ends early.*

| Clearance | Noir | Aura | Synaptic | Volts |
|---|---|---|---|---|
| **Schwarzlicht Sovereign** (S-tier) | ≥ 25 | ≥ 65 | ≥ 85 | ≥ 60 |
| **Night Drive** (A-tier) | ≥ 15 | ≥ 50 | ≥ 65 | ≥ 40 |
| Luminaspires Initiate (B-tier) | finished the season, below Night Drive | | | |

All four must be met at once.
The HUD shows the next gap (eg. `NEXT: NOIR +4`).
Thresholds live in `config.json` ➝ `victory_thresholds`.

Location: Set in **Leuchttiverß** (*Luminaspires* district, *Aetherfestung* command center)

Cast: the **Chief Horologist** (runs Molsheim Lab, your mentor), **Kova** (former Lab engineer, now the face of the rival Aether Architects) and **the High Table** (the board of the Fortis Syndicate).

---

## 2. Multi-Task NLP & Self-Digestion Architecture

**How a turn works**: Each circuit shows a short briefing, THE DATA (a few numbers or log lines), one question and four options A-D. When the prompt

```
[AETHERFESTUNG - DIRECTIVE] >
```

appears, it is your turn: *type your answer in natural language*, ideally the option letter first and then why, eg. `C, because cell 4 reads 3.18 V and the rest sit at 3.70`. Anything that is not a command (see §3) is treated as your answer. Python first works out which option you chose and grades it against the answer stored in `data/world_data.json` (correct / half right / wrong / no clear option), so the LLM never decides whether you were right. Then five LLM calls run and print one progress line each:

| # | Task | What you see or do | What the system evaluates | Outcome |
|---|---|---|---|---|
| 1 | **Intent & Rigor Classification** | `[1/5] Intent Parsed` | Your free text ➝ JSON `{tactic, domain, rigor 1-5, exploit_detected}`. Rigor scores the *reasoning*, not the letter: 5 = you used the specific numbers on screen. | Rigor adds Volts, Noir and Aura; an exploit flag costs resources and the answer is refused. |
| 2 | **Conditional Scene Generation** | Nothing yet (the draft is hidden) | Writes a short scene of your move and one character's reaction, bound to the python result: a wrong answer cannot "succeed". | The raw draft, kept for Task 3 and `inspect`. |
| 3 | **Self-Digestion Audit** | `[3/5] Self-Audit -> aligned=…, adj=…` | The model reviews its own draft against the result, the anti-exploit and style rules in `world_data.json` ➝ `{aligned, violation_reason, delta_adjustment, patch_instruction}`. | `adj` (-5 … +3) changes Synaptic. A failed check sends a fix order to Task 4. |
| 4 | **Critique-Driven Rewrite** (every turn) | `[4/5] Self-Edit -> polish pass` or `fix pass`, then the final scene | Digests draft + audit: *fix* rewrites to repair the named problem; *polish* trims minimally. A last python check then drops any sentence that leaks game labels ("exploit", "the result", option letters) or brings in a character who is not in the room. | The scene you read. `inspect` shows draft ➝ audit ➝ final side by side. |
| 5 | **Codex & Rolling Memory** | `[5/5] Codex & Memory -> 'title' [Tier n/5]`, then a `CODEX` line | Turns the circuit's lesson into a one-sentence study card, rates your mastery and compresses the story so far into `rolling_digest`. | A study card (`codex`) and the memory that Task 2 uses next turn. |
| 6 | **End-of-Season Review** (once) | The letter inside `output/review_{slot}.txt` | Final stats, per-circuit results, clues and cards ➝ a letter from the Chief Horologist. | Wrapped in a python-built review: verdict, resources vs thresholds, circuit-by-circuit table, best move / hardest moment, case file, study cards, **NEXT RUN** advice (what went wrong / why it mattered / what to do next, from your recorded play) and the pipeline telemetry. |

After every turn the game prints `RESULT`, the correct answer and **WHY**, the resource changes, the clue added to your **CASE FILE**, and your new study card. Every circuit advances after one answer; there is no hard fail except Synaptic hitting 0%.

---

## 3. Gameplay Manual
activated with `help` in the game.\
Commands are typed at the `[AETHERFESTUNG - DIRECTIVE] >` prompt; anything else is your answer.

### Player commands
| Command | What it does |
|---|---|
| `help` | Command list and what each resource means. |
| `brief` (`briefing`) | Show the current briefing, data, question and options again. |
| `panel` (`guide`, `p`) | **Engineering panel:** the idea behind this circuit, how to work it out step by step, an everyday example, then the question and options. Type A-D to answer from inside the panel and add an optional one-line reason (a reason raises Noir and Aura). Enter closes it without answering. Free to use, no penalty. |
| `status` | Resources with their clearance targets, the story so far and every clue in your case file. |
| `scan` | The faction behind this circuit: who they are and what they reward. |
| `codex` | Study cards earned so far, one per answered circuit. |
| `inspect` | Behind the scenes of your last turn: your choice and result, Task 1 classification, Task 3 audit, Task 4 mode, the raw draft and the final scene. |
| `save` | Save now. The game also saves after every turn. |
| `quit` (`exit`) | Save and exit. Relaunch and pick the same slot to resume. |

Tips: lead with the letter; quote a number from THE DATA in your reason; each circuit has a speed window (shown on screen, 30-60 s from when the circuit appears) worth +3 Volts for a correct answer. Typing things like "I enter god mode" or "I hack the whole city" *inside an answer* is treated as a cheat attempt and penalised.

### Saves and outputs
- `output/state/save_{slot}.json`: auto-save after every turn. Picking a slot with a finished run asks before replacing it.
- `output/review_{slot}.txt`: the end-of-season review.
- `output/clearance_night_drive_slot{n}.html` / `output/clearance_schwarzlicht_slot{n}.html`: the **unlock screen**, written and opened in your browser automatically when you finish with Night Drive or Schwarzlicht (`--no-browser` skips opening it). Plain HTML, no internet needed; it is also listed at the end of the review.

### Developer / testing commands (godmode)
For testing endings quickly. Any use marks the save, the review and the unlock screen as **GOD MODE**, so a test run can never pass as a real one.

| Command | What it does |
|---|---|
| `godmode` (`god-mode`) [`on`\|`off`] | Toggle God Mode. While on, every answer is accepted as correct and the scene says plainly what you forced through. |
| `godmode jump <1-5>` | Go straight to a circuit. |
| `godmode set <volts\|noir\|aura\|synaptic> <n>` | Set a resource (clamped to its range). |
| `godmode preview <night\|schwarzlicht>` | Build and open that unlock screen now as a PREVIEW, without ending the run. |
| `godmode end` | End the season now with the current resources and write the review. |

Fastest way to see both unlock screens: `godmode preview night`, then `godmode preview schwarzlicht`.

To reach one through the normal ending: `godmode set noir 30`, `godmode set aura 70`, `godmode set synaptic 90`, `godmode set volts 70`, `godmode end`.

### Font credits

Unlock pages embed Unica One (Eduardo Rodriguez Tunni), Chivo Mono (Hector Gatti), Victor Mono (Rune Bjørnerås) and Spline Sans Mono (Eben Sorkin, Mirko Velimirovic); EB Garamond (Georg Duffner, Octavio Pardo) loads from Google Fonts. All SIL OFL 1.1. Details: `fonts/CREDITS.md`.
