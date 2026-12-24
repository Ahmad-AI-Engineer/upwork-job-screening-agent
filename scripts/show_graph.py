"""Print the screening pipeline as a diagram, to show what the agent does.

Needs no API key and calls nothing: it only draws the compiled graph.

Mermaid is the default because it needs nothing extra; paste it into
https://mermaid.live or a README to see the picture.

    .venv\\Scripts\\python scripts\\show_graph.py
    .venv\\Scripts\\python scripts\\show_graph.py --ascii   # needs: pip install grandalf
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.graph import build_graph  # noqa: E402


class _Unused:
    """Stands in for the model and the memory, which drawing never calls."""

    def evaluate(self, job, similar=()):  # pragma: no cover - never called
        raise NotImplementedError

    def find_similar(self, job, limit=3):  # pragma: no cover - never called
        raise NotImplementedError


def main() -> None:
    parser = argparse.ArgumentParser(description="Draw the agent's LangGraph pipeline")
    parser.add_argument("--ascii", action="store_true",
                        help="Draw in the terminal instead (needs grandalf installed)")
    args = parser.parse_args()

    drawn = build_graph(_Unused(), _Unused()).get_graph()
    print(drawn.draw_ascii() if args.ascii else drawn.draw_mermaid())


if __name__ == "__main__":
    main()
