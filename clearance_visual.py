"""Clearance unlock visuals for VANTAGE - TOURBILLON.

Builds a single self-contained HTML page (inline CSS and SVG, no network, no
dependencies) for the Night Drive and Schwarzlicht Sovereign unlocks.
"""

import html
import os
from datetime import datetime

TIERS = {
    "night_drive": {
        "title": "NIGHT DRIVE",
        "kicker": "A-TIER CLEARANCE",
        "line": "The city is yours after dark. The Lab opens the night track to you, no escort, no curfew.",
        "bg": "#070725",
        "ink": "#f0ffff",
        "accent": "#bee9e9",
        "soft": "rgba(190, 233, 233, 0.16)",
    },
    "schwarzlicht": {
        "title": "SCHWARZLICHT SOVEREIGN",
        "kicker": "S-TIER CLEARANCE",
        "line": "A seat at the High Table, and the only key to the Schwarzlicht vault. Few engineers ever see this screen.",
        "bg": "#000000",
        "ink": "#fff8ef",
        "accent": "#fad2a5",
        "soft": "rgba(250, 210, 165, 0.14)",
    },
}


def tier_key_for_rank(rank):
    if not rank:
        return None
    upper = rank.upper()
    if "SCHWARZLICHT" in upper:
        return "schwarzlicht"
    if "NIGHT DRIVE" in upper:
        return "night_drive"
    return None


def _meter(label, value, maximum, accent):
    pct = max(0, min(100, round(100 * value / maximum))) if maximum else 0
    return (
        f'<div class="meter"><span>{html.escape(label)}</span>'
        f'<div class="bar"><i style="--w:{pct}%"></i></div>'
        f"<b>{value}</b></div>"
    )


def _night_scene():
    lanes = "".join(
        f'<span class="lane" style="--d:{i * 0.45:.2f}s"></span>' for i in range(6)
    )
    return f"""
<div class="scene night" aria-hidden="true">
  <div class="horizon"></div>
  <div class="road">{lanes}</div>
  <div class="beam left"></div><div class="beam right"></div>
</div>"""


def _schwarz_scene():
    return """
<div class="scene schwarz" aria-hidden="true">
  <svg viewBox="0 0 200 200">
    <g class="ring r1"><circle cx="100" cy="100" r="86"/><line x1="100" y1="10" x2="100" y2="24"/><line x1="100" y1="176" x2="100" y2="190"/></g>
    <g class="ring r2"><circle cx="100" cy="100" r="62"/><line x1="38" y1="100" x2="50" y2="100"/><line x1="150" y1="100" x2="162" y2="100"/></g>
    <g class="ring r3"><circle cx="100" cy="100" r="38"/><line x1="100" y1="62" x2="100" y2="138"/><line x1="62" y1="100" x2="138" y2="100"/></g>
    <circle class="core" cx="100" cy="100" r="6"/>
  </svg>
</div>"""


def build_html(tier_key, state, thresholds, preview=False):
    t = TIERS[tier_key]
    s = state.get("stats", {})
    god = state.get("god_mode_used", False)
    results = state.get("challenge_results", [])
    correct = sum(1 for r in results if r.get("result") == "correct")
    clues = len(state.get("case_file", []))
    codex = len(state.get("codex_unlocked", []))
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    scene = _night_scene() if tier_key == "night_drive" else _schwarz_scene()
    badge = ""
    if god:
        badge = '<p class="badge">GOD MODE RUN · not a ranked clearance</p>'
    if preview:
        badge += '<p class="badge">PREVIEW</p>'
    meters = "".join([
        _meter("Volts", s.get("volts", 0), max(100, s.get("volts", 0)), t["accent"]),
        _meter("Noir", s.get("noir", 0), max(30, s.get("noir", 0)), t["accent"]),
        _meter("Aura", s.get("aura", 0), 100, t["accent"]),
        _meter("Synaptic", s.get("synaptic", 0), 100, t["accent"]),
    ])
    title = html.escape(t["title"])
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · VANTAGE - TOURBILLON</title>
<style>
:root {{ --bg:{t['bg']}; --ink:{t['ink']}; --accent:{t['accent']}; --soft:{t['soft']}; }}
* {{ box-sizing:border-box; margin:0; padding:0; }}
html,body {{ height:100%; }}
body {{ background:var(--bg); color:var(--ink); font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Helvetica Neue",Helvetica,Arial,sans-serif; overflow-x:hidden; display:flex; align-items:center; justify-content:center; padding:24px 16px; }}
main {{ width:min(720px,100%); text-align:center; position:relative; z-index:1; }}
.kicker {{ letter-spacing:.42em; font-size:12px; color:var(--accent); opacity:0; animation:rise .9s ease 1.4s forwards; }}
h1 {{ font-weight:200; letter-spacing:.18em; font-size:clamp(28px,7vw,60px); margin:14px 0 10px; opacity:0; animation:rise 1.2s ease 1.8s forwards; }}
.line {{ max-width:520px; margin:0 auto 28px; line-height:1.6; opacity:0; animation:rise 1s ease 2.6s forwards; color:color-mix(in srgb,var(--ink) 80%,transparent); }}
.panel {{ border:1px solid var(--soft); border-radius:18px; padding:20px 22px; background:color-mix(in srgb,var(--bg) 85%,var(--accent) 4%); opacity:0; animation:rise 1s ease 3.2s forwards; }}
.meter {{ display:grid; grid-template-columns:84px 1fr 44px; gap:12px; align-items:center; font-size:13px; margin:9px 0; text-align:left; }}
.meter b {{ font-weight:500; text-align:right; font-variant-numeric:tabular-nums; }}
.bar {{ height:3px; background:var(--soft); border-radius:3px; overflow:hidden; }}
.bar i {{ display:block; height:100%; width:0; background:var(--accent); animation:fill 1.6s cubic-bezier(.2,.7,.2,1) 3.6s forwards; }}
.facts {{ display:flex; justify-content:space-around; gap:12px; margin-top:18px; font-size:12px; letter-spacing:.12em; color:var(--accent); flex-wrap:wrap; }}
.foot {{ margin-top:22px; font-size:11px; letter-spacing:.2em; opacity:.55; }}
.badge {{ display:inline-block; margin:6px 4px 0; padding:4px 10px; border:1px solid var(--accent); border-radius:999px; font-size:11px; letter-spacing:.14em; color:var(--accent); }}
.scene {{ position:fixed; inset:0; z-index:0; pointer-events:none; }}
.night .horizon {{ position:absolute; left:0; right:0; top:58%; height:1px; background:var(--soft); }}
.night .road {{ position:absolute; left:50%; top:58%; width:2px; height:42%; transform:translateX(-50%); }}
.night .lane {{ position:absolute; left:0; top:0; width:2px; height:28px; background:var(--accent); opacity:0; animation:lane 2.7s linear var(--d) infinite; }}
.night .beam {{ position:absolute; top:58%; width:46vw; height:42vh; opacity:.07; background:linear-gradient(to bottom,var(--accent),transparent); animation:sweep 6s ease-in-out infinite alternate; }}
.night .left {{ right:50%; clip-path:polygon(100% 0,100% 0,0 100%,40% 100%); }}
.night .right {{ left:50%; clip-path:polygon(0 0,0 0,60% 100%,100% 100%); animation-delay:-3s; }}
.schwarz svg {{ position:absolute; left:50%; top:50%; width:min(92vmin,760px); transform:translate(-50%,-50%); opacity:.22; }}
.schwarz circle, .schwarz line {{ fill:none; stroke:var(--accent); stroke-width:.6; }}
.schwarz .core {{ fill:var(--accent); stroke:none; }}
.ring {{ transform-origin:100px 100px; }}
.r1 {{ animation:spin 60s linear infinite; }}
.r2 {{ animation:spin 24s linear infinite reverse; }}
.r3 {{ animation:spin 8s linear infinite; }}
.veil {{ position:fixed; inset:0; background:#000; z-index:2; animation:lift 1.4s ease .2s forwards; pointer-events:none; }}
@keyframes rise {{ from {{ opacity:0; transform:translateY(10px); }} to {{ opacity:1; transform:none; }} }}
@keyframes fill {{ to {{ width:var(--w); }} }}
@keyframes spin {{ to {{ transform:rotate(360deg); }} }}
@keyframes lane {{ 0% {{ opacity:0; transform:translateY(0) scaleY(.3); }} 15% {{ opacity:.8; }} 100% {{ opacity:0; transform:translateY(40vh) scaleY(2.4); }} }}
@keyframes sweep {{ to {{ opacity:.12; }} }}
@keyframes lift {{ to {{ opacity:0; }} }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation-duration:.01s !important; animation-delay:0s !important; animation-iteration-count:1 !important; }}
  .bar i {{ width:var(--w); }}
}}
</style>
</head>
<body>
<div class="veil"></div>
{scene}
<main>
  <p class="kicker">{html.escape(t['kicker'])} · SLOT {state.get('slot', 1)}</p>
  <h1>{title}</h1>
  <p class="line">{html.escape(t['line'])}</p>
  {badge}
  <section class="panel" style="margin-top:22px">
    {meters}
    <div class="facts"><span>{correct}/5 CORRECT CALLS</span><span>{clues} CLUE{'' if clues == 1 else 'S'}</span><span>{codex} STUDY CARD{'' if codex == 1 else 'S'}</span></div>
  </section>
  <p class="foot">VANTAGE - TOURBILLON · AETHERFESTUNG · {stamp}</p>
</main>
</body>
</html>
"""


def write_unlock(output_dir, tier_key, state, thresholds, preview=False):
    name = f"clearance_{tier_key}_{'preview' if preview else 'slot' + str(state.get('slot', 1))}.html"
    path = os.path.join(output_dir, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(build_html(tier_key, state, thresholds, preview=preview))
    return path
