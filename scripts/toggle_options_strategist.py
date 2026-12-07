"""Toggle options_strategy_task on or off inside crew.jsonc.

Run from the project root:
    uv run python scripts/toggle_options_strategist.py on     # include options_strategy_task in `crewai run`
    uv run python scripts/toggle_options_strategist.py off    # disable in `crewai run` (default; standalone runner still works)

Even when disabled in crew.jsonc, you can run the dedicated agent on demand anytime with:
    uv run python options_strategist.py
"""
import re
import shutil
import sys
from pathlib import Path

mode = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
if mode not in ("on", "off"):
    sys.exit("usage: toggle_options_strategist.py on|off")

root = Path(sys.argv[2] if len(sys.argv) > 2 else ".")
crew_path = root / "crew.jsonc"
crew = crew_orig = crew_path.read_text()

START = "/* OPTIONS STRATEGIST DISABLED: run python3 scripts/toggle_options_strategist.py on to include in crewai run (or run `uv run python options_strategist.py` standalone anytime)\n"
END = "    END OPTIONS STRATEGIST DISABLED */\n"

if mode == "off":
    if START not in crew:
        m = re.search(r'(\n)(    \{\n      "name": "options_strategy_task".*?\n    \},\n)', crew, re.S)
        if not m:
            sys.exit("options_strategy_task not found in crew.jsonc")
        crew = crew[: m.start(2)] + "    " + START + m.group(2) + END + crew[m.end(2) :]
else:
    crew = crew.replace("    " + START, "").replace(END, "")

if crew == crew_orig:
    print(f"options strategist in crew.jsonc: already {'disabled' if mode == 'off' else 'enabled'}")
    sys.exit(0)

shutil.copy(crew_path, crew_path.with_name(crew_path.name + ".bak"))
crew_path.write_text(crew)
print(f"options strategist in crew.jsonc: {'disabled' if mode == 'off' else 'enabled'}")
