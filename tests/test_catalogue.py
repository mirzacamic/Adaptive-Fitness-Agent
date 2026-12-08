"""A3: the exercise list in catalogue.json.

The names were fixed before the list was written (task A0). Every muscle group keeps two exercises without equipment, so a
painful exercise can always be replaced, whatever the user owns.
"""

import json
import re
from collections import Counter
from importlib.resources import files

from fitness.domain.catalogue import NO_EQUIPMENT, ExerciseCatalogue
from fitness.domain.models import Exercise

MUSCLE_GROUPS = {"chest", "back", "legs", "shoulders", "arms", "core"}
EQUIPMENT_CHOICES = ["barbell", "dumbbell", "kettlebell", "pull_up_bar"]


def entries() -> list[dict]:
    """The file as written. ExerciseCatalogue keeps only the last of two equal IDs, so it cannot show them."""
    return json.loads(files("fitness.adapters").joinpath("catalogue.json").read_text(encoding="utf-8"))


def exercises() -> list[Exercise]:
    return [Exercise(**entry) for entry in entries()]


def test_catalogue_loads():
    catalogue = ExerciseCatalogue(exercises())

    assert catalogue.get("push_up").name == "Push-up"
    assert catalogue.get("invented") is None
    assert catalogue.equipment_options() == EQUIPMENT_CHOICES
    assert {exercise.equipment for exercise in catalogue.available(set())} == {NO_EQUIPMENT}
    with_barbell = {exercise.id for exercise in catalogue.available({"barbell"})}
    assert {"barbell_deadlift", "push_up"} <= with_barbell
    assert "dumbbell_row" not in with_barbell


def test_no_exercise_id_appears_twice():
    counts = Counter(entry["id"] for entry in entries())

    assert [exercise_id for exercise_id, count in counts.items() if count > 1] == []


def test_names_follow_the_agreed_vocabulary():
    assert {exercise.muscle_group for exercise in exercises()} == MUSCLE_GROUPS
    assert [exercise.id for exercise in exercises() if not re.fullmatch(r"[a-z]+(_[a-z]+)*", exercise.id)] == []


def test_every_muscle_group_has_two_exercises_without_equipment():
    without_equipment = Counter(
        exercise.muscle_group for exercise in exercises() if exercise.equipment == NO_EQUIPMENT
    )

    assert {group: without_equipment[group] for group in MUSCLE_GROUPS if without_equipment[group] < 2} == {}
