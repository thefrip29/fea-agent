"""python -m harness "<brief>": run the agent loop (task 2.3)."""
import sys

from harness.agent import main

sys.exit(main(sys.argv[1:]))
