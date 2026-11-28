"""Decision/reflection contracts referenced to the released DiLu implementation.

Prompt templates are extracted from the pinned upstream Python AST. SDK
transport, strict validation and offline observations are explicit adapters.
"""

from copy import deepcopy
from dataclasses import dataclass
import json
from pathlib import Path
import re
import textwrap


UPSTREAM_COMMIT = "74c4aa96a8f5816731d5eb5cc1d93add30674287"
DILU_PROTOCOL_VERSION = "dilu_offline_v2_original_memory_actions"
DILU_CANDIDATE_SCHEMA = "dilu_candidate_batch_v2"
ACTIONS = {
    0: "LANE_LEFT", 1: "IDLE", 2: "LANE_RIGHT", 3: "FASTER", 4: "SLOWER",
}
ACTION_DESCRIPTIONS = {
    0: "Turn-left - change lane to the left of the current lane",
    1: "IDLE - remain in the current lane with current speed",
    2: "Turn-right - change lane to the right of the current lane",
    3: "Acceleration - accelerate the vehicle",
    4: "Deceleration - decelerate the vehicle",
}
_PROMPT_ARTIFACT = json.loads(Path(__file__).with_name("dilu_upstream_prompts.json").read_text(encoding="utf-8"))
if _PROMPT_ARTIFACT["upstream_commit"] != UPSTREAM_COMMIT:
    raise ValueError("DiLu prompt revision mismatch")
PROMPTS = _PROMPT_ARTIFACT["templates"]
DRIVER_SYSTEM = PROMPTS["driver_system_message"]
REFLECTION_LESSON_MARKER = "#### What should ChatGPT do to avoid such errors in the future:"
REFLECTION_CORRECTION_MARKER = "#### Corrected version of ChatGPT response:"


def _render(template, values):
    return re.sub(r"<[A-Z_]+>", lambda match: values.get(match.group(), match.group()), template)


def parse_action(response: str, available_actions=tuple(ACTIONS)) -> int:
    suffix = str(response).rsplit("####", 1)[-1].strip()
    if not re.fullmatch(r"[0-4]", suffix):
        raise ValueError("DiLu response must end with an integer action in 0..4")
    action = int(suffix)
    if action not in available_actions:
        raise ValueError("DiLu selected an unavailable action")
    return action


def memory_match(entries, description):
    """Match the pinned addMemory quote removal and first substring upsert."""
    description = description.replace("'", "")
    if not description.strip():
        raise ValueError("Empty normalized memory description")
    index = next((i for i, entry in enumerate(entries)
                  if description in entry["scenario_description"]), None)
    return description, index


def decision_messages(description: str, available_actions, memories: list[dict]):
    actions = tuple(available_actions)
    if not actions or any(type(action) is not int or action not in ACTIONS for action in actions):
        raise ValueError("Invalid DiLu available actions")
    available = "Your available actions are: \n" + "".join(
        f"{ACTION_DESCRIPTIONS[a]} Action_id: {a}\n" for a in actions
    )
    question = _render(PROMPTS["driver_human_message"], {
        "<SCENARIO_DESCRIPTION>": description,
        "<DRIVING_INTENTIONS>": "Drive safely and avoid collisons",
        "<AVAILABLE_ACTIONS>": available,
    }).replace("        ", "")
    messages = [{"role": "system", "content": DRIVER_SYSTEM}]
    for memory in memories:
        messages.extend([
            {"role": "user", "content": memory["human_question"]},
            {"role": "assistant", "content": memory["llm_response"]},
        ])
    messages.append({"role": "user", "content": question})
    return messages


@dataclass(frozen=True)
class DiLuExperience:
    scenario_description: str
    human_question: str
    llm_response: str
    action: int
    available_actions: tuple[int, ...]


class DiLuAgent:
    def __init__(self, llm, memory, *, few_shot_num=3, reflection_llm=None):
        if type(few_shot_num) is not int or few_shot_num < 0:
            raise ValueError("few_shot_num must be a nonnegative integer")
        if few_shot_num and (memory is None or len(memory.entries) < few_shot_num):
            raise ValueError("DiLu requires a frozen seed memory with enough examples")
        self.llm = llm
        self.memory = memory
        self.few_shot_num = few_shot_num
        self.reflection_llm = reflection_llm or llm
        # Deliberately separate from the frozen retrieval store, as in run_dilu.py.
        self.updated_experiences = memory.entries if memory else []

    def decide(self, description: str, available_actions):
        memories = self.memory.retrieve(description, self.few_shot_num) if self.few_shot_num else []
        messages = decision_messages(description, available_actions, memories)
        response = self.llm.complete_messages(messages, temperature=0.0, max_completion_tokens=2000)
        repair_response = None
        try:
            action = parse_action(response, available_actions)
        except ValueError:
            repair_response = self.llm.complete_messages([{
                "role": "user",
                "content": _render(PROMPTS["driver_check_message"], {
                    "<DECISION_ACTION>": response.rsplit("####", 1)[-1],
                }),
            }], temperature=0.0, max_completion_tokens=2000)
            action = parse_action(repair_response, available_actions)
        experience = DiLuExperience(description, messages[-1]["content"], response,
                                    action, tuple(available_actions))
        return experience, {
            "retrieved_memory_ids": [m["id"] for m in memories],
            "distances": [m["distance"] for m in memories],
            "messages": messages, "action_repair_response": repair_response,
        }

    def finish_episode(self, experiences, *, outcome="unknown", collision_index=None,
                       closed_loop=False, approved=False, reflection_enabled=True):
        """Outcome must come from the controlled environment, never a replay label."""
        if not reflection_enabled:
            return {"status": "disabled", "reflection_calls": 0, "candidates": []}
        if not closed_loop or outcome == "unknown":
            return {"status": "unavailable_no_closed_loop_outcome", "reflection_calls": 0,
                    "candidates": []}
        candidates = []
        calls = 0
        if type(approved) is not bool or type(closed_loop) is not bool:
            raise ValueError("Approval and closed-loop provenance must be explicit booleans")
        if outcome == "collision":
            if type(collision_index) is not int or not 0 <= collision_index < len(experiences):
                raise ValueError("Invalid controlled collision index")
            for index in range(collision_index, -1, -1):
                experience = experiences[index]
                if experience.action == 4:
                    continue
                response = self.reflection_llm.complete_messages([
                    {"role": "system", "content": PROMPTS["reflection_system_message"]},
                    {"role": "user", "content": textwrap.dedent(_render(
                        PROMPTS["reflection_human_message_raw"], {
                            "<ORIGINAL_QUESTION>": experience.human_question,
                            "<ORIGINAL_RESPONSE>": experience.llm_response,
                        },
                    ))},
                ], temperature=0.0, max_completion_tokens=1000)
                calls = 1
                if REFLECTION_LESSON_MARKER not in response or REFLECTION_CORRECTION_MARKER not in response:
                    raise ValueError("Missing DiLu reflection sections")
                corrected_action = parse_action(response, experience.available_actions)
                lesson = response.split(REFLECTION_LESSON_MARKER, 1)[1].strip()
                corrected = "#### I have made a misake before and below is my self-reflection:\n" + lesson
                candidates.append({
                    "scenario_description": experience.scenario_description,
                    "human_question": experience.human_question,
                    "llm_response": corrected, "action": experience.action,
                    "corrected_action": corrected_action,
                    "original_action": experience.action, "comments": "mistake-correction",
                    "decision_index": index,
                })
                break
        elif outcome == "success":
            for index, experience in enumerate(experiences):
                if index % 5 == 1:
                    candidates.append({
                        "scenario_description": experience.scenario_description,
                        "human_question": experience.human_question,
                        "llm_response": experience.llm_response, "action": experience.action,
                        "comments": "no-mistake-direct",
                        "decision_index": index,
                    })
        else:
            raise ValueError("Unknown controlled episode outcome")
        if approved:
            for candidate in candidates:
                updated = deepcopy(candidate)
                normalized, matching = memory_match(self.updated_experiences, updated["scenario_description"])
                updated["scenario_description"] = normalized
                if matching is None:
                    self.updated_experiences.append(updated)
                else:
                    existing = self.updated_experiences[matching]
                    self.updated_experiences[matching] = {
                        **existing, **updated, "scenario_description": existing["scenario_description"],
                    }
        return {"status": "approved" if approved else "pending_approval",
                "reflection_calls": calls, "candidates": candidates}
