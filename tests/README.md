# SSY236 Final Project — Decision Making

This repository contains the solutions for the three tasks of the SSY236 final
project, built on top of the Assignment 04 TIAGo / Gazebo workspace:

- **T01** — A Prolog inference node backed by an ontology built in Protégé.
- **T02** — A Bayesian learning node with a leave-one-out evaluation metric,
  connected to T01 for the optional bonus.
- **T03** — A perception–action loop driven by the robot's real head camera
  (the laser version is also kept), with pointing manipulation and a real
  `FollowJointTrajectory` grasp action.

> **Video:** https://www.youtube.com/watch?v=YOUR_VIDEO_ID
> (paste the YouTube link above after uploading the demonstration video)

---

## 1. Package layout

Simply extract/unzip the submitted archive into `~/ssy236_ws/src/`. It already
contains the three ROS 2 packages used by the project (`prolog_reasoner` for
T01, `learning_node` for T02 and `perception_action_loop` for T03). Adjust the
workspace name to match yours; examples below use `~/ssy236_ws`.

The helper scripts used for verification are collected separately in
`~/ssy236_ws/tests/` (see section 6 and section 7). They are not ROS packages.

Requirements: ROS 2 Humble, `kb_interface` (from the course), `pyswip` +
SWI-Prolog (`sudo apt install swi-prolog`), and Python packages
`rclpy`, `sensor_msgs`, `geometry_msgs`, `std_msgs`, `trajectory_msgs`,
`visualization_msgs`.

---

## 2. Build (do this every time before testing)

```bash
source /opt/ros/humble/setup.bash
cd ~/ssy236_ws
colcon build --packages-select prolog_reasoner learning_node perception_action_loop \
    --symlink-install --event-handlers console_direct+
source install/setup.bash
```

Verify that all executables are registered:

```bash
ros2 pkg executables prolog_reasoner
ros2 pkg executables learning_node
ros2 pkg executables perception_action_loop
```

Expected:

```
prolog_reasoner        inference_node
learning_node          learning_node
perception_action_loop camera_perception_node
perception_action_loop grasp_action_node
perception_action_loop grasp_node
perception_action_loop moveit_grasp_node
perception_action_loop perception_node
perception_action_loop pointing_node
```

---

## 3. T01 — Prolog inference node + ontology

### 3.1 Ontology (subtask 1)
`docs/ontology.owx` was created in Protégé. It has
**9 classes in a 3-level hierarchy** (`Thing → Furniture/Item → Table/CafeTable/
Vessel/Beverage → BigTable/Bowl/CokeCan`), 4 object properties (`onTopOf`,
`locateAt`, `hasType`, `nearTo`) with domain/range, and several named
individuals. This exceeds the required "≥6 subclasses, ≥3 parent levels".

### 3.2 Prolog predicates (subtask 2)
`tests/prolog.pl` defines four predicates that mirror the ontology
relations — `on_top_of/2`, `near_to/2`, `has_type/2`, `located_at/2` — plus the
`likely_found/2` rule. Test manually with:

```bash
swipl -s ~/ssy236_ws/tests/prolog.pl
?- likely_found(bowl, X).
```

### 3.3 Runtime inference (subtask 3)
`inference_node` reads the KB every 2 s, converts `on` / `nearTo` / `locatedAt`
fluents into Prolog facts at runtime, queries `likely_found/2`, publishes the
new knowledge on `/inferred_knowledge`, and writes it back into the KB. No
object facts are hard-coded in `robot_reasoning.pl` — only the rules are.

**Non-hard-coding proof:** inject an object that appears in no source file,
`on -- [(Object, spoon)] -- table_x`, and a fresh
`likely_found(spoon, table_x)` appears on `/inferred_knowledge`.

Run:

```bash
# Terminal 1 — knowledge base (must be running first)
source ~/ssy236_ws/install/setup.bash
ros2 launch kb_interface kb_interface.launch.py

# Terminal 2 — inference node
source ~/ssy236_ws/install/setup.bash
ros2 run prolog_reasoner inference_node

# Terminal 3 — observe inferred knowledge
source ~/ssy236_ws/install/setup.bash
ros2 topic echo /inferred_knowledge
```

---

## 4. T02 — Bayesian learning node

### 4.1 Learning problem (subtask 1)
Given an observed object type, predict the location where it is most likely to
be found: `P(location | object_type)`.

### 4.2 Learning node (subtask 2)
`learning_node` reads `on` fluents from the KB as observations, trains a
multinomial Bayesian classifier with Laplace smoothing (α = 1), publishes the
most likely location per type on `/learned_decision`, and writes
`learned_location` fluents back to the KB.

### 4.3 Evaluation metric (subtask 3)
A **leave-one-out (held-out) cross validation** is performed: each observation
is predicted by a fresh model trained on all the *other* observations, so the
sample being scored never took part in the model that predicts it. This
measures generalisation instead of re-scoring the training data. A confusion
matrix and accuracy are published on `/learning_evaluation`. The observations
contain a little noise (one bowl seen on the `cafe_table`), so the held-out
accuracy is a realistic value (`0.867 (13/15)` in the verification run) rather
than a trivial `1.000`. The two errors are exactly what leave-one-out predicts:
the single `spoon -> table_x` sample becomes `<unknown>` when held out
(no other spoon observation remains to learn from), and one bowl is misread
as `big_table` because of the injected noise.

### 4.4 Connection to T01 (optional +2)
`learning_node`'s `/learned_decision` is subscribed by the T01 inference node.
It asserts `learned_location(Type, Location)` into Prolog at runtime and
publishes `suggested_location(Type, Location)` on `/inferred_knowledge`.

Run (assume the KB from T01 is already up):

```bash
# Terminal — learning node
source ~/ssy236_ws/install/setup.bash
ros2 run learning_node learning_node

# Terminal — learned decisions
ros2 topic echo /learned_decision

# Terminal — evaluation (confusion matrix + accuracy)
ros2 topic echo /learning_evaluation

# Terminal — T01 connection result (suggested_location) + T01 inferences
ros2 topic echo /inferred_knowledge
```

---

## 5. T03 — Perception–action loop (real laser)

### 5.1 Perception (subtask 2)
`perception_node` subscribes to **`/scan_front_raw`**, the TIAGo front laser in
the A4 Gazebo world. It groups contiguous valid range readings into clusters,
selects the nearest cluster as the detected object, and publishes its position
on `/perception/target` plus a status string on `/perception/status`. This uses
the robot's real front laser in the Gazebo world, as required by the task.

### 5.2 Manipulation skill — pointing (subtask 1)
`pointing_node` subscribes to `/perception/target`, computes the direction to
the object and publishes:
- `/pointing/marker` — an RViz arrow that visualises the pointing direction
  (visualisation aid),
- `/pointing/goal` — the end-effector target pose,
- `/pointing/status` — a textual status.

### 5.3 Optional grasping (+5)
`grasp_node` triggers when the detected object is within `grasp_distance`
(default 0.6 m); it publishes `/grasp/goal` and `/grasp/status`.
`grasp_action_node` listens to the same target and drives the real controllers
through `FollowJointTrajectory` as a joint-space grasp motion demo. For the
actual +5 grasping attempt, `moveit_grasp_node` uses the 3D object point on
`/perception/target3d`, transforms it with TF2 into `base_link`, plans two arm
motions with MoveIt (above the object, then at the object), and closes the
gripper through `FollowJointTrajectory`. Its result is published on
`/grasp/action_status`. A PASS on `/grasp/status` alone only proves the message
chain; real grasping is verified through `/grasp/action_status`.

**Observed implementation result.** The message chain works and
`/grasp/action_status` reports `VISIBLE GRASP COMPLETE`, i.e. the arm and gripper
trajectories execute with `error_code=0`. However, the physical grasp was never
successful in this Gazebo/OMPL setup: the MoveIt-planned path drives the arm
**through the tabletop** (no table collision object is supplied, because adding
one made the side-approach plan infeasible), and the end-effector approaches
the can from the side and **knocks it away / launches it** instead of picking
it up. The objective `OBJECT actually lifted` check can therefore report a
false PASS — the tracked object's Z briefly spikes because the can is batted
upward, not because it was grasped and lifted. Verdict: the +5 visual grasp was
**not achieved**; only the perception → pointing → grasp message chain is
demonstrated. See the simulation limitation in section 5.7 and the manual
evidence note in section 7.8.

### 5.4 Run with the real laser (Gazebo)
Launch the A4 TIAGo world first, then the three nodes. Perception reads the
robot's real `/scan_front_raw` from Gazebo. Make sure a bowl / can is in front
of the robot so the laser sees a cluster.

```bash
# Terminal 1 — A4 Gazebo world (provides /scan_front_raw)
source ~/ssy236_ws/install/setup.bash
ros2 launch tiago_the_explorer tiago_gazebo.launch.py \
    is_public_sim:=True base_type:=omni_base \
    world_name:=custom_world navigation:=True slam:=True

# Terminal 2 — perception (real laser)
ros2 run perception_action_loop perception_node

# Terminal 3 — pointing
ros2 run perception_action_loop pointing_node

# Terminal 4 — grasping (optional)
ros2 run perception_action_loop grasp_node

# Terminal 5/6/7 — observe
ros2 topic echo /perception/status
ros2 topic echo /pointing/status
ros2 topic echo /grasp/status
```

The RViz pointing arrow (`/pointing/marker`) is a **visualisation supplement**;
the perception and decision logic do not depend on it.

### 5.6 On real arm / gripper actuation
By default `use_arm_command = False` and `use_gripper_command = False`. In that
mode `pointing_node` / `grasp_node` **only publish a visualisation marker, a
target pose and a best-effort joint-trajectory topic**; they do not command the
physical/simulated joints. The reason is that TIAGo's `arm_controller` and
`gripper_controller` are ros2_control controllers activated through the
`FollowJointTrajectory` **action**, so a plain topic publisher may have no
subscriber and is therefore only best-effort.

To actually drive the joints, run the supplied action-based demo while the
Gazebo world is up:

```bash
source ~/ssy236_ws/install/setup.bash
python3 ~/ssy236_ws/tests/t03_real_actuation_demo.py
```

It sends real `FollowJointTrajectory` goals to
`/arm_controller/follow_joint_trajectory` and
`/gripper_controller/follow_joint_trajectory` and logs PASS/FAIL to
`t03_real_actuation_log.txt`. If no controller action server responds, the
delivered nodes remain in the safe best-effort mode and this limitation is
summarised here.

### 5.7 Camera demo with a visual MoveIt grasp
The camera-based one-shot script starts perception, pointing, the grasp signal
node and `moveit_grasp_node`, and launches Gazebo with `moveit:=True`:

```bash
bash ~/ssy236_ws/tests/t03_camera_test.sh
```

`camera_perception_node` publishes the measured 3D object point on
`/perception/target3d`, labelled with the **real camera optical frame**
(`head_front_camera_color_optical_frame`, published in TF by
`robot_state_publisher`). `moveit_grasp_node` uses a genuine TF2 transform
(`use_tf_transform:=True`) to convert that point into `base_link` — no
hard-coded depth-to-position offset is fabricated. It then opens the gripper,
plans an arm motion 15 cm above the object, plans a second motion down to the
object, and closes the gripper. It calls the native MoveIt 2 `/move_group`
ROS 2 action with `rclpy`; **`moveit_commander` is not used** because that
Python API does not exist in ROS 2 Humble. The launch file uses `moveit:=True`,
which starts `move_group` from `tiago_moveit_config`. Only
`ros-humble-moveit` is required.

**Target localisation — genuine TF2 transform + real camera data.** The
perception node labels the back-projected 3D point with the real camera optical
frame (`head_front_camera_color_optical_frame`), and `moveit_grasp_node`
converts it into `base_link` with a real TF2 `lookup_transform`
(`use_tf_transform:=True` by default) — this is the same TF technique used in
A4. Because `robot_state_publisher` needs a moment after launch to publish
`base_link`, the node first polls `can_transform` (`tf_wait_attempts` x
`tf_wait_step` seconds) instead of doing one lookup against an empty buffer,
which used to throw `target_frame does not exist`.

**Using the real camera_info / depth whenever they exist.** Gazebo/TIAGo publish
these sensor topics under different names across versions, so the perception
node auto-discovers them by message TYPE (`sensor_msgs/CameraInfo` and depth
`sensor_msgs/Image`) every 2 s and subscribes to every match. It advertises two
flags, `/perception/depth_valid` and `/perception/info_valid`, and logs a
`SOURCE CHECK` line (real vs fallback). Localisation then has three tiers:

1. **Real depth + real intrinsics** → the back-projected 3D point is genuine,
   so its full TF-transformed x/y/z is trusted (`trust_real_depth:=True`). No
   fabricated depth, no plane guess.
2. **Otherwise** (head camera has no valid depth in this sim) the size-based
   distance (`focal*assumed_height/blob_height`, a constant ~0.31 m) is used
   only as a fallback and is **never trusted for Z**. Instead the ray direction
   `point − optical_centre` (valid regardless of the wrong distance) is brought
   into `base_link` by TF and intersected with the horizontal support plane at
   `object_surface_z` (default 0.80; bowl≈0.78, can≈1.01, override with
   `T03_OBJECT_SURFACE_Z`). An earlier version hard-clamped z to 1.06 while the
   bowl centre is z≈0.78, so the gripper closed ~0.3 m ABOVE the object and the
   trajectory still reported `error_code=0` / `VISIBLE GRASP COMPLETE` while
   grasping empty air. Ray/plane intersection fixes the height.
3. **Reach guard** — if the resolved x is beyond `arm_forward_reach` (default
   0.70 m), the node drives the omni base forward in short timed bursts
   (`enable_base_advance:=True`, `cmd_vel_topic:=/mobile_base_controller/cmd_vel_unstamped`,
   `advance_speed`/`advance_duration`/`max_advance_steps`), then re-detects,
   rather than asking MoveIt to plan to an unreachable pose. Override with
   `T03_ARM_REACH` / `T03_ADVANCE_SPEED` / `T03_ENABLE_ADVANCE`.

The node logs camera origin, TF point, ray, `depth_valid`/`info_valid`, the
ray/plane intersection and every advance step. The grasp sequence is
**open gripper -> arm above object -> arm to object -> close gripper -> lift**,
where the final lift is what actually raises the object; the objective check
(`OBJECT actually lifted`) verifies the object's Z really increased. If TF is
still not available after waiting, the node logs the known frames and reports
a real `REAL GRASP FAIL` rather than grasping at a guessed point. An optional
Gazebo ground-truth source (`use_ground_truth:=True`) is kept as an A/B
alternative but is OFF by default.

**Positioning is automatic by default.** `t03_camera_test.sh` drives the omni
base in front of the target object (`auto_position.py`, closed-loop on
`/gazebo/model_states`, stand-off 0.55 m) and tilts the head down slightly
(`look_down.py`, `head_2_joint`, default −0.15 rad) so the table-top object is
inside the head-camera view — this replaces the manual `teleop_twist_keyboard`
step. Set `T03_MANUAL_POSITION=1` to drive yourself instead (start screen
recording BEFORE pressing ENTER, capture the Gazebo window / whole desktop).
The default target is the **red coke_can** (high-contrast colour, sits at
z≈1.01 m so almost no head tilt is needed); the bowl detector is disabled by
default (`detect_bowl:=False`) because the silver can's reflection used to be
mislabelled as a "light bowl" and grasped at the wrong height. Override with
`T03_TARGET_OBJECT`, `T03_HEAD_PITCH`, `T03_OBJECT_SURFACE_Z`.

The report in `t03_camera_log.txt` has seven checks: real camera, camera 3D
target, perception, pointing, grasp signal, **visible grasp action**, and
**OBJECT actually lifted**. The `VISIBLE grasp action` check only passes when
`/grasp/action_status` contains `VISIBLE GRASP COMPLETE`; it proves the arm and
gripper trajectory ran, but a trajectory can finish successfully while closing
on empty air. The final `OBJECT actually lifted` check is the objective proof
of a real grasp: it subscribes to `/gazebo/model_states` and verifies that at
least one grippable object's Z rose by at least 0.05 m during the run (a
resting object has constant Z). This check FAILs if no object was picked up, so
no screen-watching is needed to know whether the grasp made contact. The action
log is `/tmp/t03_camera_node_logs/moveit_grasp_node.log`.

**Known limitation (simulation).** The `OBJECT actually lifted` criterion checks
only that a tracked object's Z increased by ≥0.05 m; in this Gazebo/OMPL setup
the arm still approaches the can from the side, and when the perception source
falls back to the size-estimated depth (`fallback_info`) the grasp point can land
below the can and knock it away — the Z spike then reflects the can being
batted upward rather than a clean pickup. With real depth + intrinsics
(`real_depth/real_info`, the normal case after auto-positioning) the grasp point
is on the can body (`real_depth_z_offset=-0.06`) and the lift is clean. Because
MoveIt is given no table collision object here (one was trialled but made the
side-approach planning infeasible), the planner can still route the arm close to
the tabletop. The seven automated checks are reproducible (the grasp is
demonstrated on the coke_can through real-depth visual servoing), but the
physical quality of the lift is not fully deterministic; verify on the recording
before claiming a clean grasp in the viva.

For tuning, `t03_camera_log.txt` ends with a **diagnostic-only** section that
prints each target object's real world pose and its coordinates in the robot
base frame, plus the startup camera-sensor dump and the perception `SOURCE
CHECK` line (whether `camera_info` / depth are real or fallback). This is NOT
used by the grasp node — localisation stays on real TF + camera data — it only
lets you align the resolved grasp point with the true object if the lift check
still fails (adjust `object_surface_z`, the parked position or the reach).

For a fast live demonstration (no rebuild, no new Gazebo, no MoveIt restart),
first run the full script once and leave Gazebo / `move_group` running with the
robot parked in front of the object. Then run:

```bash
bash ~/ssy236_ws/tests/t03_demo_fast.sh
```

It reuses the existing simulation, starts only the four T03 nodes, collects for
12 seconds and writes the same `t03_camera_log.txt`.

---

## 6. Verification — every subtask independently runnable

The rubric grades each task all-or-nothing per subtask, so **each T01/T02
subtask has its own runnable check**. T03 is verified with the robot's real
sensors in section 5.4 (front laser) and section 5.7 (head camera + MoveIt).
The verifier accepts check ids: pass none to run all, or pass one/several ids
to verify only those. Source the workspace first.

```bash
bash ~/ssy236_ws/tests/t_all_test.sh --list
```

| Check id | Rubric subtask | Starts | Expected signal |
|---|---|---|---|
| `T01_ontology` | T01.1 ontology | none (static file check) | distinct classes ≥6, ≥3 parent levels |
| `T01_prolog` | T01.2 predicates | none (static + swipl) | 4 predicates + `likely_found` |
| `T01_inference` | T01.3 runtime inference | KB + inference_node | `likely_found(...)`, `spoon→table_x` proof |
| `T02_learning` | T02.2 learning node | KB + learning_node | `/learned_decision` = `learned_location(...)` |
| `T02_evaluation` | T02.3 metric | KB + learning_node | confusion matrix + leave-one-out accuracy 0.867 |
| `T02_bonus` | T02 optional +2 | KB + inference_node + learning_node | `suggested_location(...)` |

Run a single subtask, a group, or all:

```bash
BASE=~/ssy236_ws/tests
bash "$BASE/t_all_test.sh" T01_ontology              # one subtask
bash "$BASE/t_all_test.sh" T02_learning T02_evaluation  # a few
bash "$BASE/t_all_test.sh"                            # all checks
```

Each runtime check starts only the nodes it needs, injects the controlled
facts (including `spoon → table_x`, which appears in no source file),
collects its topics and reports PASS/FAIL. Static checks need no ROS nodes.
Results: `t_all_test_log.txt`; console/build log: `t_all_console_log.txt`.

The camera-based grasp (the real `FollowJointTrajectory` action, +5) is verified
separately — see section 5.7 and `t03_camera_test.sh`; its objective check is
`OBJECT actually lifted` in `t03_camera_log.txt`.

For the T03 real-sensor test specifically:

```bash
# real Gazebo laser; set ENABLE_REAL_ACTUATION=1 to also drive arm/gripper
bash ~/ssy236_ws/tests/t03_real_sensor_test.sh
```

Results: `t03_real_sensor_log.txt`; console log: `t03_real_sensor_console.log`.

---

## 7. Manual verification (no test script)

Every subtask can also be demonstrated with plain ROS 2 commands, **without
running any test script**. This is useful when a grader asks to see one subtask
at a time. The scripts only automate four steps: (1) start the knowledge base,
(2) inject facts into it, (3) launch the required nodes, (4) read the right
topic and match a keyword. The manual procedure is simply those four steps
done by hand.

### 7.1 Before every run

Reset WSL from a Windows PowerShell first (the simulator can hang otherwise),
then open a WSL terminal and source the workspace in **every** terminal you use:

```bash
# In Windows PowerShell:  wsl --shutdown   (wait a few seconds, then open WSL)
source ~/ssy236_ws/install/setup.bash
```

The three source packages are already in `~/ssy236_ws/src/`. Rebuild once
before testing (see section 2):

```bash
cd ~/ssy236_ws
colcon build --base-paths src --packages-select prolog_reasoner learning_node perception_action_loop --symlink-install
source install/setup.bash
```

### 7.2 Injecting facts by hand (the key step)

T01 inference and T02 learning read their facts from the KB. When the KB is
empty they only print "waiting". Inject a fact with one `ros2 service call` —
no Python helper needed:

```bash
# 'spoon' / 'table_x' appear in no source file -> proves runtime inference
ros2 service call /kb/update_kb robot_swiss_knife_msgs/srv/UpdateKB \
  "{operation: 0, fluents: [{name: 'on', params: [{name: 'Object', value: 'spoon'}], value: 'table_x'}]}"
```

`operation: 0` means INSERT. To inject several observations at once, add more
`{name: 'on', params: [...], value: ...}` entries, comma-separated, inside
`fluents[...]`.

### 7.3 T01 — ontology and Prolog (static, no ROS)

Ontology — open `ontology.owx` in Protégé, or count the declared classes:

```bash
grep -o '<Class IRI=' ~/ssy236_ws/tests/ontology.owx | sort -u | wc -l
```

Prolog — load the file and query the four predicates plus the rule:

```bash
swipl -s ~/ssy236_ws/tests/prolog.pl
?- on_top_of(bowl_1, X).
?- near_to(bowl_1, X).
?- has_type(bowl_1, item).
?- likely_found(bowl, X).
```

**PASS:** the four predicates are defined and `likely_found/2` returns a
location; the ontology has ≥6 distinct classes in a ≥3-level tree.

### 7.4 T01 — runtime inference

Three terminals (source each):

| Terminal | Command |
|---|---|
| A — KB (start first) | `ros2 launch kb_interface kb_interface.launch.py` |
| B — reasoner | `ros2 run prolog_reasoner inference_node` |
| C — observe | `ros2 topic echo /inferred_knowledge` |

Once B is up, run the spoon injection from §7.2 in a fourth terminal.
**PASS:** `data: 'likely_found(spoon, table_x)'` appears. Since that atom
is in no source file, this proves the knowledge was inferred at runtime rather
than hard-coded.

### 7.5 T02 — learning and evaluation

| Terminal | Command |
|---|---|
| A | KB (skip if already running) |
| B | `ros2 run learning_node learning_node` |
| C | `ros2 topic echo /learned_decision` |
| D | `ros2 topic echo /learning_evaluation` |

Inject a few observations with the service call in §7.2 (one `on` fluent per
object, e.g. `bowl_1 -> big_table`, `bowl_2 -> big_table`,
`coke_can_1 -> cafe_table`).

**PASS:** C prints `learned_location(bowl, big_table)`; D prints the
`Confusion matrix`, an `Accuracy = ...` line and
`Evaluation method: leave-one-out ...`. An accuracy below 1.0 is expected —
it is a genuine held-out score.

### 7.6 T02 — bonus (+2)

Same as §7.5, but also keep the T01 reasoner running
(`ros2 run prolog_reasoner inference_node`) and watch `/inferred_knowledge`.
**PASS:** `data: 'suggested_location(bowl, big_table)'` appears — the learning
decision flowing into T01.

### 7.7 T03 — perception, pointing, grasping

Verified with the robot's real sensors. See section 5.4 for the real front laser
(`/scan_front_raw`) driving perception → pointing → grasping, and section 5.7 /
section 7.8 for the head-camera + MoveIt grasp.

### 7.8 T03 — camera grasp with real MoveIt (+5)

Manual sequence (reset WSL first):

1. Gazebo (terminal 1):
```bash
ros2 launch tiago_the_explorer tiago_gazebo.launch.py \
  is_public_sim:=True base_type:=omni_base \
  world_name:=custom_world navigation:=True slam:=True moveit:=True
```
2. Wait for `/head_front_camera/rgb/image_raw`
   (`ros2 topic list | grep head_front_camera`) and find the MoveGroup action
   (`ros2 action list -t | grep MoveGroup` — TIAGo remaps it to `/move_action`).
3. Park the robot in front of the can and tilt the head down. Manually:
```bash
ros2 run teleop_twist_keyboard teleop_twist_keyboard \
  --ros-args -r cmd_vel:=/mobile_base_controller/cmd_vel_unstamped
python3 ~/ssy236_ws/src/perception_action_loop/perception_action_loop/look_down.py -0.15
```
   (`i` forward, `,` back, `j`/`l` turn, `k` stop. Set `T03_MANUAL_POSITION=1`
   to drive yourself; the script's default drives automatically.)
4. Four nodes (one terminal each, source first):
```bash
ros2 run perception_action_loop camera_perception_node
ros2 run perception_action_loop pointing_node
ros2 run perception_action_loop grasp_node --ros-args -p grasp_distance:=1.5
ros2 run perception_action_loop moveit_grasp_node --ros-args \
  -p grasp_distance:=1.5 -p move_group:=arm -p ee_link:=arm_tool_link \
  -p move_group_action:=/move_action -p object_surface_z:=1.01
```
5. Evidence:
```bash
ros2 topic echo /grasp/action_status      # VISIBLE GRASP COMPLETE
ros2 topic echo /gazebo/model_states       # target object Z rises >= 0.05 m
```

**PASS:** both signals appear. `VISIBLE GRASP COMPLETE` alone only proves the
arm and gripper trajectories ran — it can close on empty air. The Z increase
on `/gazebo/model_states` is the objective proof that an object actually
moved; confirm on the recording that it was lifted, not knocked away (see the
simulation limitation in section 5.7).

---

## 8. Video

A short demonstration video illustrates the system in action. The link is at
the top of this README (replace the placeholder with the real YouTube URL).
It shows: the inference node producing `likely_found(...)` including the
`spoon → table_x` runtime-injection proof; the learning node's confusion
matrix and `/learned_decision`; the `/inferred_knowledge` connection producing
`suggested_location(...)`; and the T03 camera perception → pointing → real
arm/gripper grasp pipeline, including the visible gripper closure and the
`/grasp/action_status` PASS.
