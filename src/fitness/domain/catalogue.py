from collections.abc import Iterable

from .models import Exercise

NO_EQUIPMENT = "none"


class ExerciseCatalogue:
    """Every exercise a plan may contain. Receives the data: the domain reads no files."""

    def __init__(self, exercises: Iterable[Exercise]) -> None:
        self._exercises = {exercise.id: exercise for exercise in exercises}

    def get(self, exercise_id: str) -> Exercise | None:
        """Return the exercise, or None if the catalogue does not know it."""
        return self._exercises.get(exercise_id)

    def available(self, equipment: set[str]) -> list[Exercise]:
        """Return what can be done with this equipment, in catalogue order."""
        usable = equipment | {NO_EQUIPMENT}
        return [exercise for exercise in self._exercises.values() if exercise.equipment in usable]

    def equipment_options(self) -> list[str]:
        """Return the choices for onboarding. Having no equipment is not a choice."""
        return sorted({exercise.equipment for exercise in self._exercises.values()} - {NO_EQUIPMENT})
