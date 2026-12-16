"""Bayesian learning node for T02 of the final project.

The node learns a simple classification problem from robot observations:
given an object type, predict the location where that type is most likely
to be found. Observations are read from the knowledge base at runtime, so
the learned model is not hard-coded in the source.

The node also evaluates the learned model with a leave-one-out (held-out)
procedure and publishes a confusion matrix plus accuracy. Every evaluated
sample is predicted by a model trained on all the OTHER observations, so the
reported accuracy measures generalisation instead of re-scoring the training
data itself. Learned decisions are published on /learned_decision and written
back to the KB as learned_location fluents.
"""

from collections import defaultdict

import rclpy
from rclpy.node import Node

from robot_swiss_knife_msgs.msg import Fluent, KnowledgeItem
from robot_swiss_knife_msgs.srv import GetFluentAssertions, UpdateKB
from std_msgs.msg import String


def type_from_object(object_name):
    """Map an observed object name to a coarse object type."""
    name = str(object_name).lower()
    if 'bowl' in name:
        return 'bowl'
    if 'coke' in name or 'can' in name:
        return 'coke_can'
    if 'beer' in name:
        return 'beer'
    if 'bottle' in name:
        return 'bottle'
    if 'table' in name:
        return 'table'
    return name


def observations_from_fluents(fluents):
    """Convert KB 'on' fluents into (object_type, location) observations."""
    observations = []
    for fluent in fluents:
        if fluent.name != 'on':
            continue
        obj = None
        for param in fluent.params:
            if param.name == 'Object':
                obj = param.value
        if obj is None:
            continue
        observations.append((type_from_object(obj), str(fluent.value)))
    return observations


class BayesianLocationLearner:
    """Multinomial Bayesian classifier with Laplace smoothing."""

    def __init__(self, alpha=1.0):
        self.alpha = float(alpha)
        self.counts = defaultdict(lambda: defaultdict(int))
        self.locations = set()

    def train(self, observations):
        """Train the model from a list of (object_type, location) pairs."""
        self.counts.clear()
        self.locations.clear()
        for obj_type, location in observations:
            self.counts[obj_type][location] += 1
            self.locations.add(location)

    def posterior(self, obj_type, location):
        """Return P(location | object_type) with Laplace smoothing."""
        total = sum(self.counts[obj_type].values())
        num_locations = max(len(self.locations), 1)
        numerator = self.counts[obj_type].get(location, 0) + self.alpha
        denominator = total + self.alpha * num_locations
        if denominator <= 0:
            return 0.0
        return numerator / denominator

    def predict(self, obj_type):
        """Return the most likely location for an object type."""
        if not self.locations or obj_type not in self.counts:
            return None
        return max(
            self.locations,
            key=lambda loc: (
                self.counts[obj_type].get(loc, 0),
                self.posterior(obj_type, loc),
                loc,
            ),
        )


class LearningNode(Node):
    """ROS2 node that learns location decisions from KB observations."""

    def __init__(self):
        super().__init__('bayesian_learning_node')

        self.declare_parameter('kb_fluent_srv_name', '/kb/get_fluent_assertions')
        self.declare_parameter('kb_update_srv_name', '/kb/update_kb')
        self.declare_parameter('learning_period', 2.0)
        self.declare_parameter('laplace_alpha', 1.0)

        srv_name = self.get_parameter('kb_fluent_srv_name').value
        update_name = self.get_parameter('kb_update_srv_name').value
        period = self.get_parameter('learning_period').value
        alpha = self.get_parameter('laplace_alpha').value

        self.kb_client = self.create_client(GetFluentAssertions, srv_name)
        self.kb_update_client = self.create_client(UpdateKB, update_name)
        while not self.kb_client.wait_for_service(timeout_sec=1.0):
            self.get_logger().info('Waiting for KB service %s ...' % srv_name)

        self.decision_pub = self.create_publisher(String, '/learned_decision', 10)
        self.evaluation_pub = self.create_publisher(
            String, '/learning_evaluation', 10
        )

        self.learner = BayesianLocationLearner(alpha)
        self._kb_pending = False
        self._update_pending = False
        self._last_signature = None

        self.timer = self.create_timer(period, self.request_kb)
        self.get_logger().info('Bayesian learning node ready.')

    # ----- KB read (asynchronous, no nested spin) --------------------------
    def request_kb(self):
        if self._kb_pending:
            return
        request = GetFluentAssertions.Request()
        request.name = ''
        self._kb_future = self.kb_client.call_async(request)
        self._kb_pending = True
        self._kb_future.add_done_callback(self.on_kb_response)

    def on_kb_response(self, future):
        self._kb_pending = False
        if future.result() is None:
            self.get_logger().warn('KB fluent query failed.')
            return

        observations = observations_from_fluents(future.result().fluents)
        if not observations:
            self.get_logger().info(
                'No on-observations in KB yet; waiting for perception.'
            )
            return

        self.learner.train(observations)
        self.evaluate_model(observations)
        self.publish_decisions()

    # ----- Evaluation metric ----------------------------------------------
    def evaluate_model(self, observations):
        """Publish a leave-one-out (held-out) confusion matrix and accuracy.

        Each observation is predicted by a freshly trained model that was
        fitted on all the OTHER observations. The evaluated sample never
        contributes to the model that predicts it, so this is a genuine
        held-out evaluation rather than re-scoring the training data.
        """
        actual_labels = sorted(set(loc for _, loc in observations))
        predicted_labels = actual_labels + ['<unknown>']

        matrix = {
            actual: {predicted: 0 for predicted in predicted_labels}
            for actual in actual_labels
        }

        correct = 0
        for held_out_index, (obj_type, actual) in enumerate(observations):
            # Build the training fold without the held-out observation.
            train_fold = (
                observations[:held_out_index]
                + observations[held_out_index + 1:]
            )
            fold_learner = BayesianLocationLearner(self.learner.alpha)
            fold_learner.train(train_fold)

            predicted = fold_learner.predict(obj_type)
            if predicted is None:
                predicted = '<unknown>'
            matrix[actual][predicted] += 1
            if predicted == actual:
                correct += 1

        lines = [
            'Confusion matrix (leave-one-out hold-out; '
            'rows=actual location, cols=predicted location)',
            'predicted: ' + ' '.join('%8s' % label for label in predicted_labels),
        ]
        for actual in actual_labels:
            values = ' '.join(
                '%8d' % matrix[actual][predicted]
                for predicted in predicted_labels
            )
            lines.append('actual %-8s: %s' % (actual, values))

        accuracy = float(correct) / float(len(observations))
        lines.append(
            'Accuracy = %.3f (%d/%d)' % (accuracy, correct, len(observations))
        )
        lines.append('Evaluation method: leave-one-out cross validation '
                     '(each sample predicted by a model trained on the rest)')

        text = '\n'.join(lines)
        self.evaluation_pub.publish(String(data=text))
        for line in lines:
            self.get_logger().info(line)

    # ----- Learned decisions ----------------------------------------------
    def publish_decisions(self):
        """Publish and store the learned location for each object type."""
        for obj_type in sorted(self.learner.counts.keys()):
            location = self.learner.predict(obj_type)
            if location is None:
                continue
            message = 'learned_location(%s, %s)' % (obj_type, location)
            self.decision_pub.publish(String(data=message))
            self.get_logger().info('LEARNED: %s' % message)
            self.write_back_to_kb(obj_type, location)

    # ----- KB write-back (asynchronous) ------------------------------------
    def write_back_to_kb(self, obj_type, location):
        """Store the learned decision back into the KB."""
        if self._update_pending:
            return

        item = KnowledgeItem()
        item.name = 'Object'
        item.value = obj_type

        fluent = Fluent()
        fluent.name = 'learned_location'
        fluent.params = [item]
        fluent.value = location

        request = UpdateKB.Request()
        request.operation = UpdateKB.Request.INSERT
        request.fluents = [fluent]

        self._update_future = self.kb_update_client.call_async(request)
        self._update_pending = True
        self._update_future.add_done_callback(self.on_update_response)

    def on_update_response(self, future):
        self._update_pending = False
        if future.result() is None or not future.result().success:
            self.get_logger().warn('Failed to write learned decision to KB.')


def main(args=None):
    rclpy.init(args=args)
    node = LearningNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
