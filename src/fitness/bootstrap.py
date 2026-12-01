"""The only place that picks concrete classes."""

from fitness.application.service import TrainingService
from fitness.domain.catalogue import ExerciseCatalogue


def load_catalogue() -> ExerciseCatalogue:
    raise NotImplementedError


def build_service() -> TrainingService:
    raise NotImplementedError
