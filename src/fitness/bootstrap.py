"""The only place that picks the concrete classes and connects them (ARCHITECTURE.md §3).

Everything else knows only the interfaces. Environment variables choose what is built:

- `FITNESS_DB`: the SQLite file. Default `fitness.db` in the folder the app is started from.
- `PLAN_GENERATOR`: `fake` (the default, needs no API key) or `langchain` (Gemini through LangChain).
- `LLM_MODEL`: for `langchain`, the model, like `google_genai:gemini-3.5-flash-lite`. Gemini also needs
  `GOOGLE_API_KEY`. Under `streamlit run`, the values in `.streamlit/secrets.toml` become environment variables.
"""

import json
import logging
import os
from collections.abc import Mapping
from importlib.resources import files

from fitness.adapters.fake_generator import FakePlanGenerator
from fitness.adapters.sqlite_repository import SqliteRepository
from fitness.application.service import TrainingService
from fitness.domain.adaptation import AdaptationPolicy, Deload, Hold, Progress, Replace
from fitness.domain.catalogue import ExerciseCatalogue
from fitness.domain.checks import EquipmentCheck, KnownExerciseCheck, PlanCheck, TargetCheck
from fitness.domain.models import Exercise
from fitness.domain.ports import PlanGenerator, TrainingRepository
from fitness.domain.session_count_check import SessionCountCheck

DEFAULT_DB = "fitness.db"
GENERATORS = ("fake", "langchain")


def load_catalogue() -> ExerciseCatalogue:
    """The exercise list from `catalogue.json`. The domain receives the exercises and reads no files."""
    entries = json.loads(files("fitness.adapters").joinpath("catalogue.json").read_text(encoding="utf-8"))
    return ExerciseCatalogue(Exercise(**entry) for entry in entries)


def build_policy() -> AdaptationPolicy:
    """The adaptation rules (Strategy). The first that matches wins, so Hold, which always matches, is last."""
    return AdaptationPolicy([Replace(), Deload(), Progress(), Hold()])


def build_check_chain(catalogue: ExerciseCatalogue) -> PlanCheck:
    """The plan checks (Chain of Responsibility), in the order they run. A new check is one more link here."""
    return KnownExerciseCheck(catalogue, EquipmentCheck(catalogue, TargetCheck(SessionCountCheck())))


def build_generator(
    settings: Mapping[str, str], catalogue: ExerciseCatalogue, repository: TrainingRepository
) -> PlanGenerator:
    """The generator that `PLAN_GENERATOR` names."""
    name = settings.get("PLAN_GENERATOR", "fake")
    if name == "fake":
        return FakePlanGenerator(catalogue)
    if name == "langchain":
        model_name = settings.get("LLM_MODEL")
        if not model_name:
            raise ValueError("PLAN_GENERATOR=langchain needs LLM_MODEL (google_genai:<model name>)")
        # Imported only here, so the fake mode does not load LangChain.
        from fitness.adapters.langchain_generator import LangChainPlanGenerator

        return LangChainPlanGenerator(model_name, catalogue, repository)
    raise ValueError(f"Unknown PLAN_GENERATOR {name!r}. Choose one of: {', '.join(GENERATORS)}.")


def build_service(environ: Mapping[str, str] = os.environ) -> TrainingService:
    """A ready TrainingService for the UI. Tests pass their own `environ` instead of patching the real one."""
    # TrainingService logs every attempt. This shows those lines on the console; it does nothing if logging is
    # already set up, for example by pytest.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    catalogue = load_catalogue()
    repository = SqliteRepository(environ.get("FITNESS_DB", DEFAULT_DB))
    generator = build_generator(environ, catalogue, repository)
    return TrainingService(repository, generator, build_policy(), build_check_chain(catalogue))
