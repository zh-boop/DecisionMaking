#!/bin/bash
# T03 - one-shot verification with the ROBOT'S REAL front laser.
# Starts the A4 Gazebo TIAGo world, then perception/pointing/grasp nodes.
# Perception reads /scan_front_raw directly from the Gazebo world
# (the robot front laser in simulation).
#
# Usage:
#   bash ~/ssy236_ws/tests/t03_real_sensor_test.sh
# Optional real arm/gripper drive (best-effort, see README):
#   ENABLE_REAL_ACTUATION=1 bash .../t03_real_sensor_test.sh

set +e
BASE=~/ssy236_ws/tests
CONSOLE_LOG="$BASE/t03_real_sensor_console.log"
NODE_LOG_DIR=/tmp/t03_real_node_logs
mkdir -p "$NODE_LOG_DIR"

{
echo "======================================================"
echo " T03 REAL-SENSOR TEST - setup + build"
echo " $(date '+%Y-%m-%d %H:%M:%S')"
echo "======================================================"

source /opt/ros/humble/setup.bash

# 1. Copy package + force rebuild (ignore mtime issues from UNC writes).
mkdir -p ~/ssy236_ws/src/perception_action_loop
cp -r "$BASE/wsl_perception_action_loop/." ~/ssy236_ws/src/perception_action_loop/
touch ~/ssy236_ws/src/perception_action_loop/setup.py
find ~/ssy236_ws/src/perception_action_loop -name '*.py' -exec touch {} \;

cd ~/ssy236_ws
colcon build --base-paths src --packages-select perception_action_loop --symlink-install --event-handlers console_direct+
source ~/ssy236_ws/install/setup.bash

echo "Executables:"
ros2 pkg executables perception_action_loop

# 2. Clean any stale perception-action nodes (do NOT kill Gazebo/KB here).
pkill -f 'perception_action_loop' 2>/dev/null
sleep 1

# 3. ALWAYS kill stale Gazebo processes and start a fresh one.
#    Reusing an existing topic is unreliable here: a dead/zombie Gazebo can
#    leave /scan_front_raw listed with no window and no live data.
echo "Cleaning any stale Gazebo processes ..."
pkill -f 'tiago_gazebo.launch.py' 2>/dev/null
pkill -f 'gz_server' 2>/dev/null
pkill -f 'gz sim' 2>/dev/null
pkill -f 'ign gazebo' 2>/dev/null
if [ -f /tmp/t03_gazebo.pid ]; then
    OLD_PID=$(cat /tmp/t03_gazebo.pid)
    kill "$OLD_PID" 2>/dev/null
    pkill -P "$OLD_PID" 2>/dev/null
fi
sleep 3

echo "Starting Gazebo TIAGo world (A4 custom_world, real laser) ..."
ros2 launch tiago_the_explorer tiago_gazebo.launch.py \
    is_public_sim:=True base_type:=omni_base \
    world_name:=custom_world navigation:=True slam:=True \
    > "$NODE_LOG_DIR/gazebo.log" 2>&1 &
GAZ_PID=$!
echo "$GAZ_PID" > /tmp/t03_gazebo.pid
echo "Gazebo launcher PID=$GAZ_PID"

# 4. Wait for /scan_front_raw to exist (real laser from Gazebo).
echo "Waiting for /scan_front_raw ..."
for i in $(seq 1 90); do
    if ros2 topic list 2>/dev/null | grep -qx '/scan_front_raw'; then
        echo "  /scan_front_raw available after ${i}s"
        break
    fi
    sleep 1
done

# 4b. Pause for MANUAL POSITIONING: drive the robot in front of an object.
echo ""
echo "======================================================"
echo " MANUAL POSITIONING - drive the robot to an object"
echo "======================================================"
echo "The front laser only sees objects within range. In a NEW"
echo "WSL terminal, drive the robot in front of the bowl/can:"
echo ""
echo "  source /opt/ros/humble/setup.bash"
echo "  source ~/ssy236_ws/install/setup.bash"
echo "  ros2 run teleop_twist_keyboard teleop_twist_keyboard \\"
echo "      --ros-args -r cmd_vel:=/mobile_base_controller/cmd_vel_unstamped"
echo ""
echo "Keys: i=forward  j=left  l=right  ,=backward  k=stop"
echo "Park the robot ~0.5-1 m in front of an object, then come"
echo "back here and press ENTER to start perception + collection."
echo "(If an object is already in front, just press ENTER.)"
read -r WAIT_INPUT

# 5. Start perception/pointing/grasp with the real laser only.
ENABLE=${ENABLE_REAL_ACTUATION:-0}
# rclpy BOOL parameters must be passed as true/false, not 0/1 (a 0/1
# override is parsed as INTEGER and declare_parameter rejects it).
if [ "$ENABLE" = "1" ]; then ENABLE_BOOL=true; else ENABLE_BOOL=false; fi
echo "ENABLE_REAL_ACTUATION=$ENABLE"

ros2 run perception_action_loop perception_node \
    > "$NODE_LOG_DIR/perception_node.log" 2>&1 &
P1=$!
ros2 run perception_action_loop pointing_node \
    --ros-args -p use_arm_command:=$ENABLE_BOOL \
    > "$NODE_LOG_DIR/pointing_node.log" 2>&1 &
P2=$!
ros2 run perception_action_loop grasp_node \
    --ros-args -p use_gripper_command:=$ENABLE_BOOL -p grasp_distance:=1.5 \
    > "$NODE_LOG_DIR/grasp_node.log" 2>&1 &
P3=$!
echo "Nodes started: perception=$P1 pointing=$P2 grasp=$P3"

sleep 3

echo "Collecting real sensor + status via python test ..."
python3 "$BASE/t03_real_sensor_test.py"

# 6. Clean up every process this script started.
for p in "$P1" "$P2" "$P3"; do
    kill "$p" 2>/dev/null
done
if [ -n "$GAZ_PID" ]; then
    kill "$GAZ_PID" 2>/dev/null
    pkill -P "$GAZ_PID" 2>/dev/null
    rm -f /tmp/t03_gazebo.pid
fi
pkill -f 'perception_action_loop' 2>/dev/null
echo "Cleanup done. Logs in $NODE_LOG_DIR"
echo "Finished $(date '+%Y-%m-%d %H:%M:%S')"
} 2>&1 | tee "$CONSOLE_LOG"
