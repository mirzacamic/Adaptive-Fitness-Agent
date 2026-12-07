"""B5: the LangChain generator (Adapter, ARCHITECTURE.md §9). No network, no API key, nothing patched.

Most tests hand the generator a stand-in agent. The last ones run the real LangChain agent and the real Gemini
client in a fresh Python against a small stand-in for the Gemini server, started by the test.
"""

import json
import os
import subprocess
import sys
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from fitness.adapters.fake_generator import FULL_BODY, SETS_PER_SESSION, SPLIT_FROM_DAYS
from fitness.adapters.langchain_generator import RECENT_FEEDBACK, LangChainPlanGenerator
from fitness.bootstrap import load_catalogue
from fitness.domain.models import (
    Decision,
    Feedback,
    PlannedExercise,
    PlanRequest,
    Session,
    Target,
    UserProfile,
    WorkoutPlan,
)
from fitness.domain.ports import GenerationFailed, TrainingRepository

CATALOGUE = load_catalogue()
PROFILE = UserProfile(goal="muscle", experience="beginner", equipment={"dumbbell"}, days_per_week=1)
PLAN = WorkoutPlan(sessions=[Session(exercises=[PlannedExercise(exercise_id="push_up", sets=3, reps=10)])])
MODEL = "google_genai:gemini-3.5-flash-lite"


class FeedbackOnly(TrainingRepository):
    """Stand-in repository: only the feedback matters to the generator."""

    def __init__(self, feedback: list[Feedback] | None = None) -> None:
        self.feedback = feedback or []

    def save_profile(self, profile):
        raise AssertionError("the generator must not save")

    def load_profile(self):
        return None

    def save_plan(self, plan):
        raise AssertionError("the generator must not save")

    def latest_plan(self):
        return None

    def add_feedback(self, items):
        raise AssertionError("the generator must not save")

    def all_feedback(self):
        return list(self.feedback)


class StandInAgent:
    """Records what it is given and answers with a prepared result, or raises it."""

    def __init__(self, answer):
        self.answer = answer
        self.tools = []
        self.system_prompt = ""
        self.calls = []

    def build(self, tools, system_prompt):
        self.tools, self.system_prompt = tools, system_prompt
        return self

    def invoke(self, payload, config):
        self.calls.append((payload, config))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def generator(agent: StandInAgent, repository: TrainingRepository | None = None) -> LangChainPlanGenerator:
    return LangChainPlanGenerator(MODEL, CATALOGUE, repository or FeedbackOnly(), make_agent=agent.build)


def tool(agent: StandInAgent, name: str):
    return next(candidate for candidate in agent.tools if candidate.__name__ == name)


# With a stand-in agent


def test_returns_the_agents_plan_and_sends_the_whole_request():
    agent = StandInAgent({"structured_response": PLAN})
    request = PlanRequest(profile=PROFILE, rejection="push_up must have 3 sets")

    assert generator(agent).generate(request) == PLAN

    (payload, config), = agent.calls
    assert payload == {"messages": [{"role": "user", "content": request.model_dump_json()}]}
    assert config == {"recursion_limit": 30}


NO_PLAN = [{}, {"structured_response": None}, {"structured_response": {"sessions": []}}]


@pytest.mark.parametrize("answer", NO_PLAN)
def test_an_answer_without_a_plan_is_generation_failed(answer):
    with pytest.raises(GenerationFailed, match="without a plan"):
        generator(StandInAgent(answer)).generate(PlanRequest(profile=PROFILE))


def test_every_library_error_becomes_generation_failed():
    with pytest.raises(GenerationFailed, match="RuntimeError: 429 quota exceeded"):
        generator(StandInAgent(RuntimeError("429 quota exceeded"))).generate(PlanRequest(profile=PROFILE))


def test_an_error_while_building_the_agent_becomes_generation_failed():
    """A missing API key is raised while the agent is built."""

    def no_key(tools, system_prompt):
        raise ValueError("API key required")

    failing = LangChainPlanGenerator(MODEL, CATALOGUE, FeedbackOnly(), make_agent=no_key)

    with pytest.raises(GenerationFailed, match="ValueError: API key required"):
        failing.generate(PlanRequest(profile=PROFILE))


def test_a_long_error_is_shortened():
    with pytest.raises(GenerationFailed) as failure:
        generator(StandInAgent(RuntimeError("x" * 5000))).generate(PlanRequest(profile=PROFILE))

    assert len(str(failure.value)) == 300


def test_search_exercises_offers_only_what_the_user_can_do():
    agent = StandInAgent({"structured_response": PLAN})
    generator(agent).generate(PlanRequest(profile=PROFILE, excluded={"push_up"}))

    chest = tool(agent, "search_exercises")("chest")

    ids = [exercise["id"] for exercise in chest]
    assert "push_up" not in ids  # excluded
    assert "wide_push_up" in ids and "dumbbell_floor_press" in ids
    assert "kettlebell_floor_press" not in ids  # needs equipment the user lacks
    assert {exercise["equipment"] for exercise in chest} <= {"none", "dumbbell"}
    assert tool(agent, "search_exercises")("unknown") == []


def test_get_recent_feedback_returns_the_latest_ratings():
    ratings = [
        Feedback(exercise_id="push_up", sets_completed=3, effort=day % 10 + 1, day=date(2026, 12, 1))
        for day in range(RECENT_FEEDBACK + 5)
    ]
    agent = StandInAgent({"structured_response": PLAN})
    generator(agent, FeedbackOnly(ratings)).generate(PlanRequest(profile=PROFILE))

    recent = tool(agent, "get_recent_feedback")()

    assert recent == [item.model_dump(mode="json") for item in ratings[-RECENT_FEEDBACK:]]
    json.dumps(recent)  # the tool result must be plain JSON


def test_the_prompt_names_every_muscle_group_and_the_limits():
    agent = StandInAgent({"structured_response": PLAN})
    generator(agent).generate(PlanRequest(profile=PROFILE))

    groups = {exercise.muscle_group for exercise in CATALOGUE.available(set(CATALOGUE.equipment_options()))}
    assert all(group in agent.system_prompt for group in groups)
    assert "Sets are 1 to 6, reps are 1 to 30" in agent.system_prompt


def test_the_prompt_asks_for_the_plan_structure_of_the_fake_generator():
    """Both generators write the same kind of first plan. This keeps the numbers in the prompt in step."""
    agent = StandInAgent({"structured_response": PLAN})
    generator(agent).generate(PlanRequest(profile=PROFILE))

    assert f"from {SPLIT_FROM_DAYS} training days" in agent.system_prompt
    for experience, sets in SETS_PER_SESSION.items():
        assert f"{sets} for {experience}" in agent.system_prompt
    assert f"at most {len(FULL_BODY)} exercises" in agent.system_prompt


# The real agent and client against a stand-in Gemini server


class GeminiStandIn:
    """Answers generateContent like Gemini: first a call to search_exercises, then the plan. Or always an
    error, if a status is given."""

    def __init__(self, status: int = 200, plan: dict | None = None) -> None:
        self.status = status
        self.plan = plan or PLAN.model_dump()
        self.requests: list[dict] = []
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                stand_in.requests.append({"path": self.path, "body": body})
                if stand_in.status != 200:
                    error = {"code": stand_in.status, "message": "quota exceeded"}
                    self._send(stand_in.status, {"error": error})
                elif len(body["contents"]) == 1:
                    self._send(200, _reply({"name": "search_exercises", "args": {"muscle_group": "chest"}}))
                else:
                    self._send(200, _reply({"name": "WorkoutPlan", "args": stand_in.plan}))

            def _send(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _reply(function_call: dict) -> dict:
    return {
        "candidates": [
            {"content": {"role": "model", "parts": [{"functionCall": function_call}]}, "finishReason": "STOP"}
        ],
        "usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 1, "totalTokenCount": 2},
    }


SCRIPT = """
import sys
from fitness.adapters.langchain_generator import LangChainPlanGenerator
from fitness.bootstrap import load_catalogue
from fitness.domain.models import PlanRequest
from fitness.domain.ports import GenerationFailed
from tests_support import FeedbackOnly
request = PlanRequest.model_validate_json(sys.argv[1])
try:
    generator = LangChainPlanGenerator(sys.argv[2], load_catalogue(), FeedbackOnly())
    print("PLAN", generator.generate(request).model_dump_json())
except GenerationFailed as error:
    print("FAILED", error)
"""


def run_real_agent(gemini: GeminiStandIn, request: PlanRequest, tmp_path) -> str:
    """Runs the generator in a fresh Python, where the Gemini client reads the stand-in's address."""
    (tmp_path / "tests_support.py").write_text(
        "from fitness.domain.ports import TrainingRepository\n"
        "class FeedbackOnly(TrainingRepository):\n"
        "    def save_profile(self, p): pass\n    def load_profile(self): return None\n"
        "    def save_plan(self, p): pass\n    def latest_plan(self): return None\n"
        "    def add_feedback(self, i): pass\n    def all_feedback(self): return []\n"
    )
    environment = {**os.environ, "GOOGLE_GEMINI_BASE_URL": gemini.url, "GOOGLE_API_KEY": "not-a-real-key"}
    environment["PYTHONPATH"] = os.pathsep.join(filter(None, [str(tmp_path), environment.get("PYTHONPATH")]))
    command = [sys.executable, "-c", SCRIPT, request.model_dump_json(), MODEL]
    result = subprocess.run(command, env=environment, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def test_the_real_agent_calls_a_tool_and_returns_the_plan(tmp_path):
    gemini = GeminiStandIn()
    request = PlanRequest(
        profile=PROFILE,
        targets=[Target(exercise_id="push_up", decision=Decision.HOLD, sets=3, reps=10)],
        excluded={"wide_push_up"},
    )
    try:
        output = run_real_agent(gemini, request, tmp_path)
    finally:
        gemini.close()

    assert output == f"PLAN {PLAN.model_dump_json()}"
    first, second = gemini.requests
    assert first["path"].endswith("/models/gemini-3.5-flash-lite:generateContent")
    tools = [d["name"] for entry in first["body"]["tools"] for d in entry.get("functionDeclarations", [])]
    assert sorted(tools) == ["WorkoutPlan", "get_recent_feedback", "search_exercises"]
    assert "follow every target exactly" in str(first["body"]["systemInstruction"])
    thinking = first["body"]["generationConfig"]["thinkingConfig"]
    assert thinking.get("thinkingLevel", thinking.get("thinking_level")) == "LOW"  # Gemini reads both spellings
    assert json.loads(first["body"]["contents"][0]["parts"][0]["text"]) == json.loads(request.model_dump_json())
    # The tool really ran: its answer, sent back to the model, offers chest exercises without the excluded one.
    parts = [part for turn in second["body"]["contents"] for part in turn["parts"]]
    (answer,) = [part["functionResponse"] for part in parts if "functionResponse" in part]
    offered = [exercise["id"] for exercise in answer["response"]["output"]]
    assert answer["name"] == "search_exercises"
    assert "dumbbell_floor_press" in offered and "wide_push_up" not in offered


def test_an_invalid_plan_is_reported_at_once_not_retried_inside_the_agent(tmp_path):
    """The service must see every failed attempt, so LangChain may not retry on its own
    (handle_errors=False)."""
    too_many_sets = {"sessions": [{"exercises": [{"exercise_id": "push_up", "sets": 9, "reps": 10}]}]}
    gemini = GeminiStandIn(plan=too_many_sets)
    try:
        output = run_real_agent(gemini, PlanRequest(profile=PROFILE), tmp_path)
    finally:
        gemini.close()

    assert output.startswith("FAILED")
    assert "sets" in output
    assert len(gemini.requests) == 2  # the tool call and the plan, nothing after it


def test_a_rate_limit_is_retried_once_then_reported(tmp_path):
    gemini = GeminiStandIn(status=429)
    started = time.monotonic()
    try:
        output = run_real_agent(gemini, PlanRequest(profile=PROFILE), tmp_path)
    finally:
        gemini.close()

    assert output.startswith("FAILED")
    assert "quota exceeded" in output
    assert len(gemini.requests) == 2  # the call and one retry
    assert time.monotonic() - started < 60
