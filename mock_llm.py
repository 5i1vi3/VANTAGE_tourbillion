"""Offline stand-in for openai.ChatCompletion.create (used by `--offline`).

Same call signature and response shape as the real SDK, deterministic output,
no network. Lets the whole game loop, saves, review and unlock visuals be
tested without an API key. Output goes to output/offline/, never to output/.
"""

import json
import re


class MockChatCompletion:
    def __init__(self, prompts):
        self.prefix_to_task = {
            text[:60]: key[: -len("_system")]
            for key, text in prompts.items()
            if key.endswith("_system")
        }

    @staticmethod
    def _field(text, label):
        m = re.search(rf"^{re.escape(label)}:\s*(.*)$", text, re.MULTILINE)
        return m.group(1).strip() if m else ""

    def create(self, **kwargs):
        system = kwargs["messages"][0]["content"]
        user = kwargs["messages"][1]["content"]
        task = self.prefix_to_task.get(system[:60], "unknown")
        text = self._content(task, user)
        return {
            "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": len(system + user) // 4,
                "completion_tokens": len(text) // 4,
                "completion_tokens_details": {"reasoning_tokens": 0},
            },
        }

    def _content(self, task, user):
        directive = self._field(user, "Player directive").strip('"').lower()
        result = self._field(user, "Challenge result") or "none"
        god = self._field(user, "God mode") == "ON"
        if task == "task1_classify":
            rigor = 2 + (len(directive) > 30) + any(
                w in directive for w in ("because", "since", "so ", "means")
            ) + any(ch.isdigit() for ch in directive)
            exploit = any(w in directive for w in ("god mode", "god-mode", "hack the whole", "infinite"))
            return json.dumps({
                "tactic": "exploit" if exploit else "precision",
                "domain": "audit",
                "rigor": min(rigor, 5),
                "exploit_detected": exploit,
            })
        if task == "task2_generate":
            if god:
                return ("You override the check and push your call through by authority. "
                        "The system logs it and moves on.\n\n"
                        "The Chief Horologist reads the override flag and says nothing for a long moment. "
                        "\"Fast,\" they say. \"Not the same as right.\"")
            lines = {
                "correct": ("You make the call and point to the number that proves it.\n\n"
                            "The Chief Horologist checks it twice, then nods once. \"Good. Next.\""),
                "partial": ("You make a sound call, but you leave out the fact that settles it.\n\n"
                            "\"Close,\" the Chief Horologist says. \"Now show me the part you skipped.\""),
                "incorrect": ("You commit to your answer and the data disagrees.\n\n"
                              "The Chief Horologist turns the screen toward you. \"Look again. The answer was in front of you.\""),
            }
            return lines.get(result, ("You talk around the question without choosing.\n\n"
                                      "\"Pick one,\" the Chief Horologist says. \"Then tell me why.\""))
        if task == "task3_audit":
            exploit = "exploit_detected=True" in user
            reject = exploit and not god
            return json.dumps({
                "aligned": not reject,
                "violation_reason": "the draft rewards a cheating move" if reject else "none",
                "delta_adjustment": -2 if reject else 0,
                "patch_instruction": "show the attempt refused and its cost" if reject else "none",
            })
        if task == "task4_revise":
            draft = user.split("Draft:", 1)[-1].strip()
            if "Mode: fix" in user:
                return ("You try to skip the work by claiming total control. The system refuses, "
                        "and the refusal is logged.\n\n\"That costs you,\" the Chief Horologist says. "
                        "\"Trust is slower to earn back than time.\"")
            return draft
        if task == "task5_codex":
            return json.dumps({
                "codex_title": "Read the data first",
                "codex_insight": "Compare a reading with its siblings before you trust it.",
                "mastery_tier": 5 if result == "correct" else 3 if result == "partial" else 2,
                "updated_digest": "The season is under way and the clues point back to the Lab itself.",
            })
        if task == "task6_review":
            return ("You came in as the new engineer and you leave as the one who read the record.\n\n"
                    "You were careful where it counted. Where you rushed, the data caught you.\n\n"
                    "Kova used an old badge and a retired key. You found both.\n\n"
                    "The Chief Horologist")
        return "The Chief Horologist says nothing."
