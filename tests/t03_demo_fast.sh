#!/bin/bash
# Fast T03 demo for the FP meeting.
# Prerequisite: run t03_camera_test.sh ONCE before the meeting so Gazebo and
# move_group are already running and the robot is parked in front of an object.
# This script does NOT rebuild, does NOT restart Gazebo, and does NOT touch
# move_group. It only starts the four T03 nodes and collects a short report.

set +e
BASE=~/ssy236_ws/tests
CONSOLE_LOG="$BASE/t03_demo_fast_console.log"
NODE_LOG_DIR=/tmp/t03_camera_node_logs
mkdir -p "$NODE_LOG_DIR"

{
echo "======================================================"
echo " T03 FAST DEMO - reuses running Gazebo + move_group"
echo " $(date '+%Y-%m-%d %H:%M:%S')"
echo "======================================================"

source /opt/ros/humble/setup.bash
source ~/ssy236_ws/install/setup.bash

echo "Checking prerequisites ..."
if ! ros2 topic list 2>/dev/null | grep -qx '/head_front_camera/rgb/image_raw'; then
    echo "ERROR: head camera topic missing. Start Gazebo first with t03_camera_test.sh."
    exit 1
fi
if ! ros2 action list 2>/dev/null | grep -q '/move_group'; then
    echo "ERROR: /move_group missing. Start MoveIt first with t03_camera_test.sh."
    exit 1
fi
echo "  prerequisites OK"

echo "Starting T03 nodes ..."
ros2 run perception_action_loop camera_perception_node \
    > "$NODE_LOG_DIR/camera_perception_node.log" 2>&1 &
P1=$!
ros2 run perception_action_loop pointing_node \
    > "$NODE_LOG_DIR/pointing_node.log" 2>&1 &
P2=$!
ros2 run perception_action_loop grasp_node \
    --ros-args -p grasp_distance:=1.5 \
    > "$NODE_LOG_DIR/grasp_node.log" 2>&1 &
P3=$!
ros2 run perception_action_loop moveit_grasp_node \
    --ros-args -p grasp_distance:=1.5 \
    -p move_group:=arm -p ee_link:=arm_tool_link \
    -p depth_to_height_offset:=0.60 \
    > "$NODE_LOG_DIR/moveit_grasp_node.log" 2>&1 &
P4=$!
echo "Nodes started: camera=$P1 pointing=$P2 grasp=$P3 moveit_grasp=$P4"
sleep 3

echo "Collecting for 12 seconds ..."
T03_COLLECT_SECONDS=12 python3 "$BASE/t03_camera_test.py"

echo "Cleaning up only the nodes started by this script ..."
for p in "$P1" "$P2" "$P3" "$P4"; do kill "$p" 2>/dev/null; done
cp "$NODE_LOG_DIR/moveit_grasp_node.log" "$BASE/t03_moveit_grasp_node_log.txt" 2>/dev/null
echo "Finished $(date '+%Y-%m-%d %H:%M:%S')"
} 2>&1 | tee "$CONSOLE_LOG"
