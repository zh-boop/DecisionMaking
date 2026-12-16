# learning_node

Bayesian learning node for T02 of the final project.

The node reads `on` fluents from the KB, learns `P(location | object_type)` with Laplace smoothing, publishes `/learned_decision`, writes `learned_location` fluents back to the KB, and publishes a leave-one-out confusion matrix with accuracy on `/learning_evaluation`.

Build:

```bash
cd ~/ssy236_ws
colcon build --packages-select learning_node --symlink-install
source install/setup.bash
```

Run:

```bash
ros2 run learning_node learning_node
```
