#!/bin/bash
# T01 + T02 + T03 verification for WSL.
#
# Each subtask is independently runnable. Arguments are passed to the Python
# verifier, so a grader can check one subtask at a time:
#   bash t_all_test.sh --list                 # list all check ids
#   bash t_all_test.sh T01_ontology           # run ONE check
#   bash t_all_test.sh T02_learning T02_evaluation
#   bash t_all_test.sh                        # run ALL checks (default)

set -e

WS=~/ssy236_ws
BASE=~/ssy236_ws/tests
CONSOLE_LOG="$BASE/t_all_console_log.txt"

{
echo "======================================================"
echo " BUILD PHASE (copy + colcon build)"
echo " Time: $(date '+%Y-%m-%d %H:%M:%S')"
echo "======================================================"

echo "[1/4] Copying all three packages ..."
mkdir -p "$WS/src/prolog_reasoner" "$WS/src/learning_node" "$WS/src/perception_action_loop"
cp -r "$BASE/wsl_prolog_reasoner_fix/." "$WS/src/prolog_reasoner/"
cp -r "$BASE/wsl_learning_node/." "$WS/src/learning_node/"
cp -r "$BASE/wsl_perception_action_loop/." "$WS/src/perception_action_loop/"

echo "[2/4] Forcing rebuild timestamps ..."
touch "$WS/src/prolog_reasoner/setup.py" "$WS/src/prolog_reasoner/prolog_reasoner/inference_node.py"
touch "$WS/src/learning_node/setup.py" "$WS/src/learning_node/learning_node/learning_node.py"
touch "$WS/src/perception_action_loop/setup.py"

echo "[3/4] Building packages ..."
cd "$WS"
source /opt/ros/humble/setup.bash
colcon build --base-paths src --packages-select prolog_reasoner learning_node perception_action_loop --symlink-install
echo "BUILD DONE"
} >> "$CONSOLE_LOG" 2>&1

# IMPORTANT: source runs in THIS shell, not inside a pipe subshell.
# Otherwise newly built packages are invisible to the ros2 run calls below.
cd "$WS"
source /opt/ros/humble/setup.bash
source "$WS/install/setup.bash"
echo "[4/4] Workspace sourced in main shell." >> "$CONSOLE_LOG" 2>&1

echo "Visible perception_action_loop executables:" >> "$CONSOLE_LOG" 2>&1
ros2 pkg executables perception_action_loop >> "$CONSOLE_LOG" 2>&1 || echo "  (NOT VISIBLE)" >> "$CONSOLE_LOG"

echo "Cleaning up any stale nodes from a previous run ..." | tee -a "$CONSOLE_LOG"
# A leftover KB may still advertise its service but no longer answer calls.
# Kill stale processes so the test always starts from a clean ROS graph.
for pat in kb_interface inference_node learning_node perception_action_loop \
           perception_node pointing_node grasp_node; do
    pkill -9 -f "$pat" >> "$CONSOLE_LOG" 2>&1 || true
done
sleep 2

echo "Starting verification (args: ${*:-all}) ..." | tee -a "$CONSOLE_LOG"
python3 "$BASE/t_all_test.py" "$@" 2>&1 | tee -a "$CONSOLE_LOG"
