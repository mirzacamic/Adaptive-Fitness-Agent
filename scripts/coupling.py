"""Coupling per package: incoming and outgoing dependencies, and instability (ARCHITECTURE.md §12).

The parts are the packages directly under fitness, and the module bootstrap. On the import graph that grimp
builds, the script counts for each part:

- incoming (Ca): modules of other parts that import one of its modules
- outgoing (Ce): modules of other parts that its modules import
- instability: Ce / (Ca + Ce), from 0 (others depend on it, it depends on nobody) to 1 (the reverse)

Only modules of fitness count. Third-party packages are listed separately; the standard library is left out.

Run from the repository root, after installing the project: python scripts/coupling.py
"""

import sys
from dataclasses import dataclass

import grimp

ROOT = "fitness"


@dataclass
class Part:
    """The measurements of one package, or of the module bootstrap."""

    name: str
    modules: int
    incoming: int
    outgoing: int
    depends_on: list[str]
    third_party: list[str]

    @property
    def instability(self) -> float | None:
        """None when the part has no dependencies at all, so the ratio is undefined."""
        total = self.incoming + self.outgoing
        return self.outgoing / total if total else None


def measure(graph: grimp.ImportGraph) -> list[Part]:
    """One Part per package or module directly under ROOT, the most stable first."""
    parts = [_measure_part(graph, name) for name in graph.find_children(ROOT)]
    return sorted(parts, key=lambda part: (_sort_key(part.instability), part.name))


def _measure_part(graph: grimp.ImportGraph, name: str) -> Part:
    members = {name} | graph.find_descendants(name)
    imported = set().union(*(graph.find_modules_directly_imported_by(module) for module in members))
    importers = set().union(*(graph.find_modules_that_directly_import(module) for module in members))
    outgoing = {module for module in imported - members if _is_internal(module)}
    incoming = {module for module in importers - members if _is_internal(module)}
    external = {module for module in imported if not _is_internal(module)} - {ROOT}
    return Part(
        name=name.removeprefix(f"{ROOT}."),
        modules=len(members),
        incoming=len(incoming),
        outgoing=len(outgoing),
        depends_on=sorted({_part_of(module) for module in outgoing}),
        third_party=sorted(external - set(sys.stdlib_module_names)),
    )


def _is_internal(module: str) -> bool:
    return module.startswith(f"{ROOT}.")


def _part_of(module: str) -> str:
    """fitness.domain.models -> domain"""
    return module.split(".")[1]


def _sort_key(instability: float | None) -> float:
    return 2.0 if instability is None else instability  # parts without dependencies last


def markdown(parts: list[Part]) -> str:
    """The table for docs/metrics.md. A dash marks an undefined instability or an empty list."""
    lines = [
        "| Part | Modules | Incoming (Ca) | Outgoing (Ce) | Instability | Depends on | Third-party |",
        "|---|---|---|---|---|---|---|",
    ]
    for part in parts:
        instability = "–" if part.instability is None else f"{part.instability:.2f}"
        lines.append(
            f"| {part.name} | {part.modules} | {part.incoming} | {part.outgoing} | {instability} "
            f"| {', '.join(part.depends_on) or '–'} | {', '.join(part.third_party) or '–'} |"
        )
    return "\n".join(lines)


def main() -> None:
    """Print the table. No cache: the script leaves no files behind."""
    graph = grimp.build_graph(ROOT, include_external_packages=True, cache_dir=None)
    print(markdown(measure(graph)))


if __name__ == "__main__":
    main()
