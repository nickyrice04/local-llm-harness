#!/bin/sh
# Run the four Part-15 tasks one after another through Seymour's API (one
# model, one run at a time, so every measurement is of an uncontended
# engine). Each task's workspace is evals/results/overhaul2-tasks/<task>/;
# drive.py records the run facts beside the outputs. Usage, from the repo
# root, with the app up at 127.0.0.1:8765 and the model loaded:
#     sh evals/judge/overhaul2/run_all.sh
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$HERE/../../.." || exit 1
for task in xlsx pptx threejs python; do
  echo "##### START $task $(date)"
  .venv/bin/python "$HERE/drive.py" "$task" "$HERE/prompts/$task.txt" --timeout 1800 > "evals/results/overhaul2-tasks/_run-$task.log" 2>&1
  echo "##### END $task $(date) exit=$?"
done
echo "##### CHAIN DONE $(date)"
