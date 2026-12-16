"""Runtime Prolog inference node for T01 of the final project.

The node reads symbolic facts that the perception pipeline writes into the
knowledge base at runtime, converts them into Prolog facts, queries the
reasoning rules, and publishes the newly inferred knowledge.

This satisfies T01 subtask 3: new knowledge is produced at runtime from
information provided by the perception nodes (via the KB), rather than being
hard-coded in the Prolog file.
"""

import os

from ament_index_python.packages import get_package_share_directory
from pyswip import Prolog

import rclpy
from rclpy.node import Node
from robot_swiss_knife_msgs.msg import Fluent, KnowledgeItem
from robot_swiss_knife_msgs.srv import GetFluentAssertions, UpdateKB
from std_msgs.msg import String


def prolog_atom(value):
    """Convert a KB string value into a valid, safe Prolog atom."""
    atom = ''.join(c if c.isalnum() else '_' for c in str(value))
    if not atom or not (atom[0].isalpha() or atom[0] == '_'):
        atom = 'v_' + atom
    return atom


def type_from_object(object_name):
    """Infer the coarse object class from an object name (for has_type)."""
    name = str(object_name).lower()
    if 'bowl' in name:
        return 'bowl'
    if 'coke' in name or 'can' in name:
        return 'coke_can'
    if 'bottle' in name:
        return 'bottle'
    if 'table' in name:
        return 'table'
    return name


class InferenceNode(Node):
    """Periodically turn KB facts into Prolog facts and publish inferences."""

    def __init__(self):
        super().__init__('prolog_inference_node')

        self.declare_parameter('kb_fluent_srv_name', '/kb/get_fluent_assertions')
        self.declare_parameter('kb_update_srv_name', '/kb/update_kb')
        self.declare_parameter('inference_period', 2.0)

        srv_name = self.get_parameter('kb_fluent_srv_name').value
        update_name = self.get_parameter('kb_update_srv_name').value
        period = self.get_parameter('inference_period').value

        self.kb_client = self.create_client(GetFluentAssertions, srv_name)
        self.kb_update_client = self.create_client(UpdateKB, update_name)
        while not self.kb_client.wait_for_service(timeout_sec=1.0):
            self.get_logger().info('Waiting for KB service %s ...' % srv_name)

        self.inferred_pub = self.create_publisher(String, '/inferred_knowledge', 10)

        # Load the rule-only Prolog program. Runtime facts are asserted below.
        share_dir = get_package_share_directory('prolog_reasoner')
        rules_path = os.path.join(share_dir, 'prolog', 'robot_reasoning.pl')
        self.prolog = Prolog()
        self.prolog.consult(rules_path)
        self.get_logger().info('Loaded Prolog rules from %s' % rules_path)

        # Connect to the T02 learning node through its decision topic.
        self.learned_decision_sub = self.create_subscription(
            String, '/learned_decision', self.on_learned_decision, 10)
        self.get_logger().info('Subscribed to /learned_decision from T02.')

        # Guard against overlapping async requests.
        self._kb_pending = False
        self._update_pending = False

        self.timer = self.create_timer(period, self.request_kb)
        self.get_logger().info('Prolog inference node ready.')

    # ----- KB read (asynchronous, no nested spin) ---------------------------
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
        fluents = future.result().fluents
        if not fluents:
            self.get_logger().info(
                'No KB facts yet; perception has not written any objects.')
            return
        self.assert_runtime_facts(fluents)
        self.run_inference()

    # ----- Runtime facts and inference -------------------------------------
    def assert_runtime_facts(self, fluents):
        """Retract old runtime facts, then assert facts from the current KB."""
        self.prolog.retractall('on_top_of(_,_)')
        self.prolog.retractall('has_type(_,_)')
        self.prolog.retractall('near_to(_,_)')
        self.prolog.retractall('located_at(_,_)')

        for fluent in fluents:
            obj = None
            for param in fluent.params:
                if param.name == 'Object':
                    obj = param.value
            if obj is None:
                continue
            obj_a = prolog_atom(obj)

            if fluent.name == 'on':
                surf_a = prolog_atom(fluent.value)
                self.prolog.assertz('on_top_of(%s, %s)' % (obj_a, surf_a))
                self.prolog.assertz('has_type(%s, %s)' %
                                    (obj_a, prolog_atom(type_from_object(obj))))
            elif fluent.name == 'nearTo':
                self.prolog.assertz('near_to(%s, %s)' %
                                    (obj_a, prolog_atom(fluent.value)))
            elif fluent.name == 'locatedAt':
                self.prolog.assertz('located_at(%s, %s)' %
                                    (obj_a, prolog_atom(fluent.value)))

    def run_inference(self):
        found_any = False
        for solution in self.prolog.query('likely_found(Type, Location)'):
            found_any = True
            obj_type = str(solution['Type'])
            location = str(solution['Location'])
            message = 'likely_found(%s, %s)' % (obj_type, location)
            self.inferred_pub.publish(String(data=message))
            self.get_logger().info('INFERRED: %s' % message)
            self.write_back_to_kb(obj_type, location)

        if not found_any:
            self.get_logger().info('No inference from current KB facts.')

    # ----- Connection with T02 learning node -------------------------------
    def on_learned_decision(self, msg):
        """Receive learned_location(Type, Location) from the T02 node."""
        text = str(msg.data)
        prefix = 'learned_location('
        if not text.startswith(prefix) or not text.endswith(')'):
            return
        parts = [part.strip() for part in text[len(prefix):-1].split(',')]
        if len(parts) != 2:
            return

        obj_type, location = parts
        self.prolog.assertz('learned_location(%s, %s)' % (
            prolog_atom(obj_type), prolog_atom(location)))
        self.get_logger().info('Received learned decision: %s' % text)
        self.run_learning_inference(obj_type, location)

    def run_learning_inference(self, obj_type, location):
        """Publish the learned decision as a new Prolog inference."""
        message = 'suggested_location(%s, %s)' % (obj_type, location)
        self.inferred_pub.publish(String(data=message))
        self.get_logger().info('INFERRED: %s' % message)
        self.write_back_to_kb(
            obj_type, location, fluent_name='suggested_location')

    # ----- KB write-back (asynchronous) ------------------------------------
    def write_back_to_kb(self, object_name, location,
                         fluent_name='likely_found'):
        """Store the inferred knowledge back into the KB as a new fluent."""
        if self._update_pending:
            return
        item = KnowledgeItem()
        item.name = 'Object'
        item.value = object_name
        fluent = Fluent()
        fluent.name = fluent_name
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
            self.get_logger().warn('Failed to write inferred knowledge back to KB.')


def main(args=None):
    rclpy.init(args=args)
    node = InferenceNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
