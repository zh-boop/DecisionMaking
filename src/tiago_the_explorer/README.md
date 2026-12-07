# tiago_the_explorer

**SSY236 Assignment 4 — Exploration and Patrolling**

ROS 2 package for the TIAGo robot in Gazebo. The robot first explores the environment
(building an occupancy grid with SLAM and storing detected objects in the knowledge base),
then patrols indefinitely between the discovered objects using the ROS 2 navigation stack.

## Demonstration videos

- **Exploration:** https://youtu.be/pe3FrUmmfwY
- **NavigateToObject (patrolling):** https://youtu.be/0rEu1-mTotE

## Behaviour tree design

The `Exploration` tree in `behaviour_trees/exploration_tree.xml` runs continuously and
switches between two modes based on a knowledge-base guard:

```
RetryUntilSuccessful (num_attempts="-1")
└── Sequence
    ├── IfThenElse
    │   ├── guard: CheckExplorationDoneBehaviour
    │   ├── patrol:  SelectObjectBehaviour → NavigateToObjectBehaviour
    │   └── explore: ModelStatesSub → BoundingBoxSub → CheckObjectNearby
    │                → CalculateSymbolValues → UpdateKB → StoreObjectPoses
    └── AlwaysFailure   (forces the next iteration)
```

- **Exploration mode** — subscribe to Gazebo model states and bounding boxes, detect
  nearby objects, compute symbolic predicates, update the knowledge base, and publish
  `map → object_<name>` transforms. The robot's current pose is stored as a proxy for
  each object (the robot cannot occupy the object's real location, e.g. on a table).
- **Patrol mode** — select a target object round-robin and navigate to its stored pose,
  repeating forever. The knowledge base is no longer updated in this mode.

## Behaviours

Completed TODO implementations:

- `CheckExplorationDoneBehaviour` — calls `/kb/get_fluent_assertions` and succeeds once
  every object in `objects_to_find` appears in the knowledge base.
- `StoreObjectPosesBehaviour` — publishes static `map → object_<name>` TF frames using
  the robot's current pose as a proxy.

New behaviours added for patrolling:

- `SelectObjectBehaviour` — round-robin selection over `objects_to_find`; looks up the
  stored `object_<name>` frame and outputs `goal_pose`. The goal uses a neutral
  orientation so Nav2 does not force the robot to match an arbitrary stored heading.
  Objects without a valid frame are skipped.
- `NavigateToObjectBehaviour` — publishes the goal to `/goal_pose`, then monitors
  `map → base_link` until the robot is within `distance_threshold_m` or `timeout_s`
  elapses. It returns SUCCESS in both cases, so the patrol always advances to the next
  object even when a goal is unreachable (e.g. an object sitting on a table).

## Building

```bash
cd ~/ssy236_ws
colcon build --packages-select tiago_the_explorer
source install/setup.bash
```

## Running

Make sure a MongoDB server is running, and clear the knowledge base before a fresh run:

```bash
python3 ~/ssy236_ws/src/ssy236-dependencies/kb_interface/test/clear_kb.py
```

Start each component in its own terminal:

1. Simulation (navigation + SLAM enabled):
   ```bash
   ros2 launch tiago_the_explorer tiago_gazebo.launch.py is_public_sim:=True base_type:=omni_base world_name:=custom_world navigation:=True slam:=True
   ```
2. Knowledge base interface:
   ```bash
   ros2 launch kb_interface kb_interface.launch.py
   ```
3. Knowledge base state monitor:
   ```bash
   python3 ~/ssy236_ws/src/ssy236-dependencies/kb_interface/test/kb_state_debugger.py
   ```
4. Behaviour tree executor:
   ```bash
   ros2 launch tiago_the_explorer tree_executor.launch.xml
   ```
5. Keyboard teleoperation (reduce the speed with `q` before moving):
   ```bash
   ros2 run teleop_twist_keyboard teleop_twist_keyboard --remap cmd_vel:=/mobile_base_controller/cmd_vel_unstamped
   ```
6. Start the behaviour tree:
   ```bash
   ros2 action send_goal /behaviour_tree_server btcpp_ros2_interfaces/action/ExecuteTree "{target_tree: Exploration}"
   ```

Drive the robot near `bowl` and `coke_can` during exploration. Once both objects appear
in the knowledge base the tree switches to patrol mode — stop sending keyboard commands
at that point. Because the tree runs indefinitely, send the action goal only once and
leave the goal terminal open.

## Notes

- This assignment uses the `map` frame; the `world` frame is not available.
- The object poses are proxies at the robot's location, not the objects' true positions.
- A static transform is published for each discovered object so the frames remain
  available after exploration ends.
