#!/bin/bash
# T03 - one-shot verification with the ROBOT'S HEAD CAMERA + OpenCV.
# Starts a fresh A4 Gazebo TIAGo world, pauses so the user can drive the
# robot in front of an object, then runs camera perception + pointing + grasp
# and collects the results into t03_camera_log.txt.
#
# Usage:
#   bash ~/ssy236_ws/tests/t03_camera_test.sh

set +e
BASE=~/ssy236_ws/tests
CONSOLE_LOG="$BASE/t03_camera_console.log"
NODE_LOG_DIR=/tmp/t03_camera_node_logs
mkdir -p "$NODE_LOG_DIR"

{
echo "======================================================"
echo " T03 CAMERA PERCEPTION TEST - setup + build"
echo " $(date '+%Y-%m-%d %H:%M:%S')"
echo "======================================================"

source /opt/ros/humble/setup.bash

# 0. Ensure OpenCV + numpy are available for the WSL python.
echo "[0/4] Checking python deps (opencv / numpy) ..."
python3 -c 'import cv2, numpy' 2>/dev/null
if [ $? -ne 0 ]; then
    echo "  Installing opencv-python-headless and numpy ..."
    pip3 install --user opencv-python-headless numpy 2>&1 | tail -5
fi
python3 -c 'import cv2, numpy' 2>/dev/null && echo "  cv2/numpy OK" || echo "  WARNING: cv2/numpy still missing"

# 1. Copy package + force rebuild.
echo "[1/4] Copying package and building ..."
mkdir -p ~/ssy236_ws/src/perception_action_loop
cp -r "$BASE/wsl_perception_action_loop/." ~/ssy236_ws/src/perception_action_loop/
touch ~/ssy236_ws/src/perception_action_loop/setup.py
find ~/ssy236_ws/src/perception_action_loop -name '*.py' -exec touch {} \;
cd ~/ssy236_ws
colcon build --base-paths src --packages-select perception_action_loop --symlink-install --event-handlers console_direct+
source ~/ssy236_ws/install/setup.bash
echo "Executables:"
ros2 pkg executables perception_action_loop

# 2. Force a fresh Gazebo (stale topics are unreliable here).
echo "[2/4] Starting fresh Gazebo TIAGo world ..."
pkill -f 'tiago_gazebo.launch.py' 2>/dev/null
pkill -f 'gz_server' 2>/dev/null
pkill -f 'gz sim' 2>/dev/null
pkill -f 'ign gazebo' 2>/dev/null
pkill -f 'perception_action_loop' 2>/dev/null
if [ -f /tmp/t03_camera_gazebo.pid ]; then
    kill "$(cat /tmp/t03_camera_gazebo.pid)" 2>/dev/null
fi
sleep 3

ros2 launch tiago_the_explorer tiago_gazebo.launch.py \
    is_public_sim:=True base_type:=omni_base \
    world_name:=custom_world navigation:=True slam:=True moveit:=True \
    > "$NODE_LOG_DIR/gazebo.log" 2>&1 &
GAZ_PID=$!
echo "$GAZ_PID" > /tmp/t03_camera_gazebo.pid
echo "Gazebo launcher PID=$GAZ_PID"

# 3. Wait for the head camera RGB topic.
echo "Waiting for /head_front_camera/rgb/image_raw ..."
for i in $(seq 1 90); do
    if ros2 topic list 2>/dev/null | grep -qx '/head_front_camera/rgb/image_raw'; then
        echo "  camera topic available after ${i}s"
        break
    fi
    sleep 1
done

# Diagnose which camera sensor topics actually carry data. The perception node
# now auto-discovers camera_info / depth topics by type; this section shows the
# raw graph so a missing real depth/intrinsics is diagnosable from the console.
echo "---- all head_camera topics (diagnostic) ----"
ros2 topic list 2>/dev/null | grep -iE 'head.*camera|camera.*info|depth' | sort
echo "  -- any CameraInfo topic with data (K matrix) --"
for ci in $(ros2 topic list -t 2>/dev/null | grep 'sensor_msgs/msg/CameraInfo' | awk '{print $1}'); do
    echo "    topic: $ci"
    timeout 3 ros2 topic echo "$ci" --once 2>/dev/null | grep -A6 'k:' | head -7 || echo "    (no data)"
done
echo "  -- any depth Image topic with data --"
for dt in $(ros2 topic list -t 2>/dev/null | grep 'sensor_msgs/msg/Image' | awk '{print $1}' | grep -i depth); do
    echo "    topic: $dt"
    timeout 3 ros2 topic echo "$dt" --once 2>/dev/null | grep -E 'encoding|height|width' | head -4 || echo "    (no data)"
done
echo "--------------------------------------------"

# 3a. Resolve the MoveIt MoveGroup action BY TYPE and reuse the one that
#     Gazebo already started via moveit:=True. TIAGo remaps it to /move_action,
#     so matching the literal string '/move_group' is wrong. Starting a second
#     move_group here created duplicate servers and made goals/results get
#     mismatched (error_code=99999). Therefore: detect first, only launch if
#     genuinely absent, and never run two servers at once.
find_move_action() {
    ros2 action list -t 2>/dev/null | grep 'moveit_msgs/action/MoveGroup' | head -1 | awk '{print $1}'
}

MG_PID=
MOVE_ACTION_NAME=
echo "Waiting for MoveIt MoveGroup action (by type) ..."
for i in $(seq 1 40); do
    MOVE_ACTION_NAME=$(find_move_action)
    if [ -n "$MOVE_ACTION_NAME" ]; then
        echo "  MoveGroup action $MOVE_ACTION_NAME already up after ${i}s (reusing it)"
        break
    fi
    sleep 1
done

# Only start our own move_group if Gazebo did NOT provide one.
if [ -z "$MOVE_ACTION_NAME" ]; then
    if ros2 pkg list 2>/dev/null | grep -qx 'tiago_moveit_config'; then
        echo "  No MoveGroup action found; starting tiago_moveit_config/move_group.launch.py ..."
        : > "$NODE_LOG_DIR/move_group.log"
        ros2 launch tiago_moveit_config move_group.launch.py \
            use_sim_time:=True base_type:=omni_base arm_type:=tiago-arm \
            end_effector:=pal-gripper ft_sensor:=no-ft-sensor \
            > "$NODE_LOG_DIR/move_group.log" 2>&1 &
        MG_PID=$!
        for i in $(seq 1 60); do
            MOVE_ACTION_NAME=$(find_move_action)
            if [ -n "$MOVE_ACTION_NAME" ]; then
                echo "  MoveGroup action $MOVE_ACTION_NAME up after explicit launch (${i}s)"
                break
            fi
            sleep 1
        done
    else
        echo "  WARNING: tiago_moveit_config is not installed."
    fi
fi

echo "---- ros2 action list -t (all actions) ----"
ros2 action list -t 2>/dev/null
echo "--------------------------------------------"
echo "  Final MoveGroup action name: ${MOVE_ACTION_NAME:-<none>}"
if [ -z "$MOVE_ACTION_NAME" ]; then
    echo "  WARNING: no moveit_msgs/action/MoveGroup action found."
    echo "           The arm planning step will report a real FAIL."
    MOVE_ACTION_NAME='/move_action'
fi

# 3b. Pause for MANUAL POSITIONING.
echo ""
echo "======================================================"
echo "======================================================"
echo " POSITIONING - bring the object into the camera view"
echo "======================================================"
SRC_PKG="$HOME/ssy236_ws/src/perception_action_loop/perception_action_loop"
TARGET_OBJECT="${T03_TARGET_OBJECT:-coke_can}"
HEAD_PITCH="${T03_HEAD_PITCH:--0.15}"
if [ "${T03_MANUAL_POSITION:-0}" = "1" ]; then
    echo "MANUAL mode: drive the robot in a NEW WSL terminal:"
    echo "  ros2 run teleop_twist_keyboard teleop_twist_keyboard \\"
    echo "      --ros-args -r cmd_vel:=/mobile_base_controller/cmd_vel_unstamped"
    echo "Keys: i=forward j=left l=right ,=backward k=stop"
    echo "RECORDING: start screen recording BEFORE pressing ENTER."
    read -r WAIT_INPUT
else
    echo "AUTO mode: driving to '$TARGET_OBJECT' and tilting head down."
    echo "  (set T03_MANUAL_POSITION=1 to drive yourself instead)"
    timeout 60 python3 "$SRC_PKG/auto_position.py" \
        --object "$TARGET_OBJECT" --standoff "${T03_STANDOFF:-0.55}" 2>&1 \
        | sed 's/^/  /'
    echo "  auto_position exit=${PIPESTATUS[0]}"
    echo "  tilting head to pitch=$HEAD_PITCH so the table-top object is in view"
    HEAD_OK=0
    for attempt in 1 2 3; do
        OUT=$(timeout 25 python3 "$SRC_PKG/look_down.py" "$HEAD_PITCH" 2>&1)
        echo "$OUT" | sed 's/^/  /'
        if echo "$OUT" | grep -q "error_code=0"; then HEAD_OK=1; break; fi
        echo "  head tilt attempt $attempt failed, retrying ..."
        sleep 2
    done
    echo "  head_tilt_ok=$HEAD_OK"
    sleep 3
fi

# 4. Start camera perception + pointing + grasp (head camera only).
#    moveit_grasp_node plans to the camera 3D point and drives the gripper action.
echo "[3/4] Starting camera perception / pointing / grasp / real action ..."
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
# object_surface_z: real Z of the detected object's support height in the
# base frame. Bowl centre ~=0.78, can centre ~=1.01. Override via env if the
# diagnostic section shows the target object is a can instead of the bowl.
OBJECT_SURFACE_Z="${T03_OBJECT_SURFACE_Z:-1.01}"
ARM_REACH="${T03_ARM_REACH:-0.70}"
ADVANCE_SPEED="${T03_ADVANCE_SPEED:-0.10}"
ENABLE_ADVANCE="${T03_ENABLE_ADVANCE:-True}"
echo "  object_surface_z = $OBJECT_SURFACE_Z"
echo "  arm_forward_reach = $ARM_REACH  advance_speed = $ADVANCE_SPEED  enable_base_advance = $ENABLE_ADVANCE"
ros2 run perception_action_loop moveit_grasp_node \
    --ros-args -p grasp_distance:=1.5 \
    -p move_group:=arm -p ee_link:=arm_tool_link \
    -p move_group_action:="$MOVE_ACTION_NAME" \
    -p object_surface_z:="$OBJECT_SURFACE_Z" \
    -p arm_forward_reach:="$ARM_REACH" \
    -p advance_speed:="$ADVANCE_SPEED" \
    -p enable_base_advance:="$ENABLE_ADVANCE" \
    > "$NODE_LOG_DIR/moveit_grasp_node.log" 2>&1 &
P4=$!
echo "Nodes started: camera=$P1 pointing=$P2 grasp=$P3 moveit_grasp=$P4"
sleep 3

echo "[4/4] Collecting camera + status via python test ..."
python3 "$BASE/t03_camera_test.py"

# Clean up only what this script started.
for p in "$P1" "$P2" "$P3" "$P4"; do kill "$p" 2>/dev/null; done
if [ -n "$MG_PID" ]; then kill "$MG_PID" 2>/dev/null; pkill -P "$MG_PID" 2>/dev/null; fi
kill "$GAZ_PID" 2>/dev/null
pkill -P "$GAZ_PID" 2>/dev/null
pkill -f 'perception_action_loop' 2>/dev/null
rm -f /tmp/t03_camera_gazebo.pid
cp "$NODE_LOG_DIR/move_group.log" "$BASE/t03_move_group_log.txt" 2>/dev/null
cp "$NODE_LOG_DIR/moveit_grasp_node.log" "$BASE/t03_moveit_grasp_node_log.txt" 2>/dev/null
cp "$NODE_LOG_DIR/gazebo.log" "$BASE/t03_gazebo_log.txt" 2>/dev/null
echo "Cleanup done. Logs in $NODE_LOG_DIR"
echo "Finished $(date '+%Y-%m-%d %H:%M:%S')"
} 2>&1 | tee "$CONSOLE_LOG"
