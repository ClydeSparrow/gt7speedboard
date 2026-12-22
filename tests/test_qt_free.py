import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize(("statement", "expected_output"), [
    pytest.param("import sb.race.session, sb.laps, sb.gt7telepoint, sb.trackdetector, sb.gt7telemetryreceiver",
                 "False", id="race engine"),
    pytest.param("import sb.ui.pitwall, sb.ui.sources", "False", id="logic of the new screens"),
    pytest.param("from sb.helpers import Worker", "True", id="old import of the Qt worker"),
])
def test_should_load_qt_only_when_needed(statement: str, expected_output: str) -> None:
    code = f"{statement}\nimport sys\nprint(any(name.startswith('PyQt6') for name in sys.modules))"

    result = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent,
                            capture_output=True, text=True, check=True)

    assert result.stdout.strip() == expected_output
