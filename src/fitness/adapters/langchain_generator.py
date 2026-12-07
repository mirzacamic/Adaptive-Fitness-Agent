"""The LLM plan generator: a LangChain agent on Gemini behind the PlanGenerator port (ARCHITECTURE.md §9).

Pattern: Adapter. The core asks for `generate(request)` and gets a WorkoutPlan or GenerationFailed. LangChain,
its types and its exceptions stay in this file, the only one that imports LangChain.
"""

from collections.abc import Callable
from typing import Any

from langchain.agents import create_agent
from langchain.agents.structured_output import ToolStrategy
from langchain.chat_models import init_chat_model

from fitness.domain.catalogue import ExerciseCatalogue
from fitness.domain.models import Exercise, PlanRequest, WorkoutPlan
from fitness.domain.ports import GenerationFailed, PlanGenerator, TrainingRepository

# Decided in build step 5. The client makes the call and one retry, and waits at most a minute per call, so a
# rate limit cannot freeze the app for minutes; TrainingService's three attempts do the rest, each one logged.
# The client's `max_retries` counts every attempt, the first call included, so 2 means one retry.
CLIENT_ATTEMPTS = 2
TIMEOUT_SECONDS = 60
# Gemini 3.5 Flash-Lite defaults to minimal thinking, which can end tool use too early on multi-step tasks.
THINKING_LEVEL = "low"
RECURSION_LIMIT = 30  # N tool calls in a row need 2N + 2 steps, so 30 allows 14
RECENT_FEEDBACK = 20  # how many of the latest ratings get_recent_feedback returns
MAX_REASON_LENGTH = 300  # library errors can be long; the reason goes back to the model and into the log

SYSTEM_PROMPT = """You write workout plans for a fitness app. The user message is a JSON plan request.

Rules:
- Write exactly one session per training day: as many sessions as profile.days_per_week.
- Use only exercise ids that search_exercises returns. Muscle groups: {muscle_groups}.
- Without targets, compose a plan that fits the goal, the experience and the equipment. Up to 3 training days
  a week, make every session full body; from 4 training days, alternate upper-body and lower-body sessions.
  Size each session by its total number of sets: about 20 for beginner, 25 for intermediate and 30 for advanced
  users, with at most 10 exercises. Put the main compound exercises first.
- With targets, follow every target exactly: an exercise whose decision is hold, progress or deload appears with
  exactly the target's sets and reps.
- An exercise whose decision is replace, and every exercise in excluded, must not appear. Give each replaced
  exercise one substitute from search_exercises, with the replaced exercise's sets and reps. Add nothing else.
- Sets are 1 to 6, reps are 1 to 30. An exercise has the same sets and reps wherever it appears.
- If rejection is set, it says why the last plan was refused. Fix exactly that.
- get_recent_feedback shows the user's latest ratings, if they help.
Answer by calling the WorkoutPlan tool."""

AgentFactory = Callable[[list[Callable[..., Any]], str], Any]


class LangChainPlanGenerator(PlanGenerator):
    """Asks a LangChain agent for the plan. Every library error becomes GenerationFailed."""

    def __init__(
        self,
        model_name: str,
        catalogue: ExerciseCatalogue,
        repository: TrainingRepository,
        make_agent: AgentFactory | None = None,
    ) -> None:
        """`model_name` is like "google_genai:gemini-3.5-flash-lite". Tests pass a stand-in as `make_agent`."""
        self._model_name = model_name
        self._catalogue = catalogue
        self._repository = repository
        self._make_agent = make_agent or self._real_agent

    def generate(self, request: PlanRequest) -> WorkoutPlan:
        try:
            # The agent is built inside the try: a missing API key is raised while building it.
            agent = self._make_agent(self._tools(request), self._system_prompt())
            result = agent.invoke(
                {"messages": [{"role": "user", "content": request.model_dump_json()}]},
                config={"recursion_limit": RECURSION_LIMIT},
            )
        except Exception as error:  # the port lets only GenerationFailed escape
            raise GenerationFailed(_short(f"{type(error).__name__}: {error}")) from error
        plan = result.get("structured_response")
        if not isinstance(plan, WorkoutPlan):
            raise GenerationFailed("The model answered without a plan.")
        return plan

    def _real_agent(self, tools: list[Callable[..., Any]], system_prompt: str) -> Any:
        model = init_chat_model(
            self._model_name,
            max_retries=CLIENT_ATTEMPTS,
            timeout=TIMEOUT_SECONDS,
            thinking_level=THINKING_LEVEL,
        )
        # handle_errors=False: LangChain would otherwise retry invalid plans inside the agent, where the service
        # can neither count nor log them.
        return create_agent(
            model=model,
            tools=tools,
            system_prompt=system_prompt,
            response_format=ToolStrategy(WorkoutPlan, handle_errors=False),
        )

    def _system_prompt(self) -> str:
        groups = dict.fromkeys(exercise.muscle_group for exercise in self._all_exercises())
        return SYSTEM_PROMPT.format(muscle_groups=", ".join(groups))

    def _all_exercises(self) -> list[Exercise]:
        return self._catalogue.available(set(self._catalogue.equipment_options()))

    def _tools(self, request: PlanRequest) -> list[Callable[..., Any]]:
        """The agent's tools, built for this request so they know the user's equipment and exclusions."""
        allowed = [
            exercise
            for exercise in self._catalogue.available(request.profile.equipment)
            if exercise.id not in request.excluded
        ]
        repository = self._repository

        def search_exercises(muscle_group: str) -> list[dict[str, str]]:
            """List the exercises of one muscle group that the user can do: id, name and equipment."""
            return [
                {"id": exercise.id, "name": exercise.name, "equipment": exercise.equipment}
                for exercise in allowed
                if exercise.muscle_group == muscle_group
            ]

        def get_recent_feedback() -> list[dict[str, Any]]:
            """List the user's latest ratings: exercise id, sets completed, effort from 1 to 10, pain, day."""
            return [item.model_dump(mode="json") for item in repository.all_feedback()[-RECENT_FEEDBACK:]]

        return [search_exercises, get_recent_feedback]


def _short(reason: str) -> str:
    return reason if len(reason) <= MAX_REASON_LENGTH else reason[: MAX_REASON_LENGTH - 1] + "…"
