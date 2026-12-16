"""Laser-based perception node for T03 of the final project.

The node reads the robot's front laser scan, groups contiguous range readings
into clusters, selects the nearest cluster as a perceived object, and publishes
its position. This is the perception stage of a perception-action loop and
uses a real robot sensor (the laser scanner).
"""

import math

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import PointStamped
from sensor_msgs.msg import LaserScan
from std_msgs.msg import String


class PerceptionNode(Node):
    """Detect the nearest object cluster from a laser scan."""

    def __init__(self):
        super().__init__('t03_perception_node')

        self.declare_parameter('scan_topic', '/scan_front_raw')
        self.declare_parameter('target_topic', '/perception/target')
        self.declare_parameter('min_range', 0.2)
        self.declare_parameter('max_range', 4.0)
        self.declare_parameter('cluster_gap', 0.12)

        scan_topic = self.get_parameter('scan_topic').value
        target_topic = self.get_parameter('target_topic').value
        self.min_range = float(self.get_parameter('min_range').value)
        self.max_range = float(self.get_parameter('max_range').value)
        self.cluster_gap = float(self.get_parameter('cluster_gap').value)

        self.target_pub = self.create_publisher(PointStamped, target_topic, 10)
        self.status_pub = self.create_publisher(String, '/perception/status', 10)
        self.scan_sub = self.create_subscription(
            LaserScan, scan_topic, self.scan_callback, 10)

        self.get_logger().info('T03 perception node ready on %s' % scan_topic)

    def scan_callback(self, msg):
        clusters = self.find_clusters(msg)
        if not clusters:
            self.status_pub.publish(String(data='no_object'))
            return

        target = min(clusters, key=lambda c: c['distance'])

        out = PointStamped()
        out.header = msg.header
        out.point.x = target['x']
        out.point.y = target['y']
        out.point.z = 0.0
        self.target_pub.publish(out)

        status = 'object detected: x=%.2f y=%.2f distance=%.2f' % (
            target['x'], target['y'], target['distance'])
        self.status_pub.publish(String(data=status))
        self.get_logger().info(status)

    def find_clusters(self, msg):
        """Group contiguous valid range readings into object clusters."""
        clusters = []
        current = []
        angle_min = msg.angle_min
        angle_inc = msg.angle_increment

        for index, distance in enumerate(msg.ranges):
            valid = math.isfinite(distance)
            valid = valid and self.min_range <= distance <= self.max_range
            if valid:
                angle = angle_min + index * angle_inc
                current.append((distance, angle))
            else:
                self.flush_cluster(current, clusters)
                current = []
        self.flush_cluster(current, clusters)
        return clusters

    def flush_cluster(self, readings, clusters):
        if len(readings) < 3:
            return
        xs = [r * math.cos(a) for r, a in readings]
        ys = [r * math.sin(a) for r, a in readings]
        clusters.append({
            'x': sum(xs) / len(xs),
            'y': sum(ys) / len(ys),
            'distance': min(r for r, _ in readings),
        })


def main(args=None):
    rclpy.init(args=args)
    node = PerceptionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
