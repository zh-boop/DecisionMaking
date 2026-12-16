"""Camera-based perception node for T03 of the final project.

This node uses the TIAGo head camera (a real robot sensor) and OpenCV colour
segmentation to detect objects on a table. It subscribes to the RGB image and
the aligned depth image of /head_front_camera, finds the largest red blob
(coke can) or light blob (bowl), reads the real distance from the depth image,
and publishes the object position in EXACTLY the same format as the laser
perception node, so pointing_node and grasp_node need no changes:

    /perception/target  (geometry_msgs/PointStamped)
    /perception/status  (std_msgs/String)

No cv_bridge is required: Image messages are decoded with numpy directly.
OpenCV (opencv-python-headless) and numpy must be installed in the WSL Python.
"""

import math
import time

import numpy as np
import cv2

import rclpy
from rclpy.node import Node

from geometry_msgs.msg import PointStamped
from sensor_msgs.msg import Image, CameraInfo
from std_msgs.msg import Bool, String


def decode_rgb(msg):
    """Decode a sensor_msgs/Image (8-bit colour) into a BGR numpy array."""
    height, width = msg.height, msg.width
    step = msg.step if msg.step else width * 3
    enc = msg.encoding.lower()
    raw = np.frombuffer(msg.data, dtype=np.uint8).reshape(height, step)
    if enc.startswith('bgra') or enc.startswith('rgba'):
        channels = 4
        arr = raw[:, :width * channels].reshape(height, width, channels)
        if enc.startswith('rgba'):
            return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
        return cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    channels = 3
    arr = raw[:, :width * channels].reshape(height, width, channels)
    if enc.startswith('rgb'):
        return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    return arr


def decode_depth(msg):
    """Decode a depth Image into a float32 metre map (NaN where invalid)."""
    height, width = msg.height, msg.width
    step = msg.step if msg.step else width * 2
    enc = msg.encoding.lower()
    if enc.startswith('32fc'):
        raw = np.frombuffer(msg.data, dtype=np.float32).reshape(
            height, step // 4)[:, :width]
        depth = raw.copy()
    elif enc.startswith('16uc'):
        raw = np.frombuffer(msg.data, dtype=np.uint16).reshape(
            height, step // 2)[:, :width]
        depth = raw.astype(np.float32) / 1000.0
    else:
        return None
    depth[~np.isfinite(depth)] = 0.0
    depth[depth <= 0.0] = 0.0
    return depth


class CameraPerceptionNode(Node):
    """Detect table-top objects from head-camera images using colour."""

    def __init__(self):
        super().__init__('t03_camera_perception_node')

        self.declare_parameter('image_topic', '/head_front_camera/rgb/image_raw')
        self.declare_parameter('depth_topic',
                               '/head_front_camera/depth/image_raw')
        self.declare_parameter('camera_info_topic',
                               '/head_front_camera/rgb/camera_info')
        self.declare_parameter('target_topic', '/perception/target')
        self.declare_parameter('target3d_topic', '/perception/target3d')
        self.declare_parameter('frame_id', 'base_link')
        # Gazebo stamps head-camera images with base_link, but the backprojected
        # pixel coordinates are really in the camera optical frame. Publish the
        # 3D point with the real optical frame so TF2 can transform it properly.
        self.declare_parameter('frame3d_id',
                               'head_front_camera_color_optical_frame')
        self.declare_parameter('min_area', 120)
        self.declare_parameter('process_period', 0.25)
        self.declare_parameter('assumed_object_height', 0.12)
        self.declare_parameter('focal_fallback', 525.0)
        # The grey/silver coke can reflects enough light to also satisfy the
        # "light" detector, so it is sometimes mislabelled as the bowl. A
        # bowl detection then uses the WRONG support height and makes the
        # gripper strike the can from below. When targeting the red can only,
        # disable the light/bowl class entirely.
        self.declare_parameter('detect_bowl', False)

        self.image_topic = self.get_parameter('image_topic').value
        self.depth_topic = self.get_parameter('depth_topic').value
        self.info_topic = self.get_parameter('camera_info_topic').value
        self.target_topic = self.get_parameter('target_topic').value
        self.target3d_topic = self.get_parameter('target3d_topic').value
        self.frame_id = self.get_parameter('frame_id').value
        self.frame3d_id = self.get_parameter('frame3d_id').value
        self.min_area = int(self.get_parameter('min_area').value)
        self.detect_bowl = bool(self.get_parameter('detect_bowl').value)
        self.process_period = float(self.get_parameter('process_period').value)
        self.assumed_height = float(
            self.get_parameter('assumed_object_height').value)
        self.focal_fallback = float(
            self.get_parameter('focal_fallback').value)

        self.latest_depth = None
        self.focal = None
        self.focal_y = None
        self.center_x = None
        self.center_y = None
        self.last_process = 0.0
        self.last_3d_log = 0.0

        self.target_pub = self.create_publisher(
            PointStamped, self.target_topic, 10)
        self.target3d_pub = self.create_publisher(
            PointStamped, self.target3d_topic, 10)
        self.status_pub = self.create_publisher(String, '/perception/status', 10)
        self.depth_valid_pub = self.create_publisher(
            Bool, '/perception/depth_valid', 10)
        self.info_valid_pub = self.create_publisher(
            Bool, '/perception/info_valid', 10)

        self.image_sub = self.create_subscription(
            Image, self.image_topic, self.image_callback, 10)

        # Auto-discover camera_info and depth topics by message TYPE + name.
        # Gazebo/TIAGo publish these under different names across versions
        # (/head_front_camera/camera_info vs .../rgb/camera_info, depth vs
        # depth_rect, etc). A single fixed name silently left both empty,
        # forcing the size-based distance estimate and breaking the grasp Z.
        # Subscribe to every matching topic; extra subscriptions are harmless.
        self.focal_from_info = False
        self.using_real_depth = False
        self.info_received = False
        self.depth_received = False
        self._subscribed_info = set()
        self._subscribed_depth = set()
        self.extra_info_topics = []
        self.extra_depth_topics = []
        self.last_source_log = 0.0
        self.discovery_timer = self.create_timer(
            2.0, self.discover_camera_topics)
        self.discover_camera_topics()

        self.get_logger().info(
            'T03 camera perception ready on %s' % self.image_topic)
        self.get_logger().info(
            'Colour detection: red -> coke_can, light -> bowl')

    def discover_camera_topics(self):
        """Subscribe to every camera_info / depth topic found by type+name."""
        try:
            names_types = self.get_topic_names_and_types()
        except Exception as exc:
            self.get_logger().warn('topic discovery failed: %s' % exc)
            return
        for name, types in names_types:
            # Type strings are CamelCase (sensor_msgs/msg/CameraInfo, .../Image),
            # topic names use snake_case (.../camera_info, .../image_raw).
            # Lowercase BOTH before matching or nothing ever subscribes.
            joined = ' '.join(types).lower()
            low = name.lower()
            if ('camerainfo' in joined and 'camera_info' in low and
                    name not in self._subscribed_info):
                self.create_subscription(
                    CameraInfo, name, self.info_callback, 10)
                self._subscribed_info.add(name)
                self.extra_info_topics.append(name)
                self.get_logger().info('Subscribed CameraInfo: %s' % name)
            elif ('sensor_msgs/msg/image' in joined and 'depth' in low and
                  name not in self._subscribed_depth):
                self.create_subscription(
                    Image, name, self.depth_callback, 10)
                self._subscribed_depth.add(name)
                self.extra_depth_topics.append(name)
                self.get_logger().info('Subscribed depth image: %s' % name)

    def info_callback(self, msg):
        got = False
        if len(msg.k) >= 9:
            fx = float(msg.k[0]) if msg.k[0] > 0 else None
            fy = float(msg.k[4]) if msg.k[4] > 0 else None
            if fx is not None:
                self.focal = fx
                self.focal_y = fy
                self.center_x = float(msg.k[2])
                self.center_y = float(msg.k[5])
                self.focal_from_info = True
                got = True
        elif len(msg.k) >= 5 and msg.k[0] > 0:
            self.focal = float(msg.k[0])
            self.focal_from_info = True
            got = True
        if got and not self.info_received:
            self.info_received = True
            self.get_logger().info(
                'Real camera_info arrived: fx=%.1f fy=%.1f cx=%.1f cy=%.1f'
                % (self.focal, self.focal_y or self.focal,
                   self.center_x or 0.0, self.center_y or 0.0))

    def depth_callback(self, msg):
        depth = decode_depth(msg)
        if depth is None:
            return
        finite = depth[depth > 0.0]
        if finite.size == 0:
            return
        self.latest_depth = depth
        if not self.depth_received:
            self.depth_received = True
            self.get_logger().info(
                'Real depth image arrived: %d valid pixels, median=%.2f m'
                % (finite.size, float(np.median(finite))))

    def image_callback(self, msg):
        now = time.time()
        if now - self.last_process < self.process_period:
            return
        self.last_process = now

        try:
            bgr = decode_rgb(msg)
        except Exception as exc:
            self.get_logger().warn('Cannot decode image: %s' % exc)
            return

        height, width = bgr.shape[:2]
        if self.focal is None:
            self.focal = float(width) * 0.8

        hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)

        # Red objects: the coke can. Two hue ranges wrap around 0/180.
        red_low = cv2.inRange(hsv, (0, 110, 80), (12, 255, 255))
        red_high = cv2.inRange(hsv, (168, 110, 80), (180, 255, 255))
        red_mask = cv2.bitwise_or(red_low, red_high)

        # Build a NEAR-FIELD mask from the real depth image. The grey wall /
        # far background is >3 m away while table-top objects are <2 m, so
        # this removes the background that used to be mis-detected as a
        # "light bowl" (and gives the grasp a real distance). If depth is not
        # available yet, fall back to a central ROI only.
        near_mask = None
        if self.latest_depth is not None and \
                self.latest_depth.shape[:2] == (height, width):
            d = self.latest_depth
            near_mask = np.zeros((height, width), dtype=np.uint8)
            valid = (d > 0.25) & (d < 2.0)
            near_mask[valid] = 255
            # close small holes so the object surface stays connected
            near_mask = cv2.morphologyEx(
                near_mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))

        # Light, low-saturation objects: the bowl.
        light_mask = cv2.inRange(hsv, (0, 0, 170), (180, 70, 255))
        roi = np.zeros_like(light_mask)
        x0, x1 = int(width * 0.15), int(width * 0.85)
        y0, y1 = int(height * 0.20), int(height * 0.95)
        roi[y0:y1, x0:x1] = 255
        light_mask = cv2.bitwise_and(light_mask, roi)
        if near_mask is not None:
            # Only the light/bowl detector needs the depth mask to reject the
            # grey wall. The red can is already unambiguous by colour, so do
            # NOT mask it -- a depth-alignment offset could otherwise erase it.
            light_mask = cv2.bitwise_and(light_mask, near_mask)

        red_blob = self.largest_blob(red_mask)
        light_blob = self.largest_blob(light_mask) if self.detect_bowl else None

        blob = None
        label = None
        if red_blob and light_blob:
            if red_blob[0] >= light_blob[0]:
                blob, label = red_blob, 'coke_can (red)'
            else:
                blob, label = light_blob, 'bowl (light)'
        elif red_blob:
            blob, label = red_blob, 'coke_can (red)'
        elif light_blob:
            blob, label = light_blob, 'bowl (light)'

        if blob is None:
            self.status_pub.publish(String(data='no_object'))
            return

        area, cx, cy, box_h = blob
        distance = self.read_depth(cx, cy, width, height, box_h)
        lateral = (float(cx) - width / 2.0) * distance / self.focal

        out = PointStamped()
        out.header = msg.header
        out.header.frame_id = self.frame_id
        out.point.x = distance
        out.point.y = lateral
        out.point.z = 0.0
        self.target_pub.publish(out)

        # Always publish a 3D point. Prefer the measured depth and calibrated
        # intrinsics, but fall back to the estimated distance / default focal
        # length so the grasp node is never left without a target.
        raw_depth = self.raw_depth_value(cx, cy, width, height)
        focal = self.focal if self.focal else self.focal_fallback
        fy = self.focal_y if self.focal_y else focal
        px = self.center_x if self.center_x is not None else width / 2.0
        py = self.center_y if self.center_y is not None else height / 2.0
        depth3d = raw_depth if raw_depth is not None else distance
        # Advertise whether this 3D point rests on a REAL measured depth and
        # REAL intrinsics. The grasp node uses this to decide between trusting
        # the full 3D point and falling back to ray/plane geometry.
        have_real_depth = raw_depth is not None
        self.depth_valid_pub.publish(Bool(data=have_real_depth))
        self.info_valid_pub.publish(Bool(data=self.focal_from_info))
        point3d = PointStamped()
        point3d.header = msg.header
        # The pixel backprojection is in the camera OPTICAL frame (x right,
        # y down, z forward), not in base_link even though Gazebo stamps the
        # image header as base_link. Label it with the real optical frame so
        # TF2 can do a genuine camera -> base transformation downstream.
        point3d.header.frame_id = self.frame3d_id
        point3d.point.x = (float(cx) - px) * depth3d / focal
        point3d.point.y = (float(cy) - py) * depth3d / fy
        point3d.point.z = depth3d
        self.target3d_pub.publish(point3d)

        if time.monotonic() - self.last_3d_log > 5.0:
            self.last_3d_log = time.monotonic()
            self.get_logger().info(
                '3D target in %s: (%.2f, %.2f, %.2f)'
                % (point3d.header.frame_id, point3d.point.x,
                   point3d.point.y, point3d.point.z))

        src = 'real_depth' if have_real_depth else 'estimated_depth'
        info = 'real_info' if self.focal_from_info else 'fallback_info'
        status = ('object detected: %s x=%.2f y=%.2f distance=%.2f '
                  '[%s/%s]'
                  % (label, distance, lateral, distance, src, info))
        self.status_pub.publish(String(data=status))
        if time.monotonic() - self.last_source_log > 10.0:
            self.last_source_log = time.monotonic()
            self.get_logger().info(
                'SOURCE CHECK: info=%s fx=%.1f depth=%s distance=%.2f; '
                'info_topics=%s depth_topics=%s'
                % (info, self.focal, src, distance,
                   self.extra_info_topics, self.extra_depth_topics))
        self.get_logger().info(status)

    def largest_blob(self, mask):
        count, labels, stats, centroids = cv2.connectedComponentsWithStats(
            mask, 8)
        best = None
        for index in range(1, count):
            area = int(stats[index, cv2.CC_STAT_AREA])
            if area < self.min_area:
                continue
            box_h = int(stats[index, cv2.CC_STAT_HEIGHT])
            cx, cy = centroids[index]
            if best is None or area > best[0]:
                best = (area, float(cx), float(cy), box_h)
        return best

    def raw_depth_value(self, cx, cy, width, height):
        """Return a valid measured depth at the blob centre, or None."""
        if self.latest_depth is None:
            return None
        x = int(round(cx))
        y = int(round(cy))
        x0 = max(0, x - 3)
        x1 = min(width, x + 4)
        y0 = max(0, y - 3)
        y1 = min(height, y + 4)
        patch = self.latest_depth[y0:y1, x0:x1]
        patch = patch[patch > 0.0]
        if not patch.size:
            return None
        value = float(np.median(patch))
        return value if 0.1 < value < 8.0 else None

    def read_depth(self, cx, cy, width, height, box_h):
        """Read the object distance from depth, with a size-based fallback."""
        if self.latest_depth is not None:
            x = int(round(cx))
            y = int(round(cy))
            x0 = max(0, x - 3)
            x1 = min(width, x + 4)
            y0 = max(0, y - 3)
            y1 = min(height, y + 4)
            patch = self.latest_depth[y0:y1, x0:x1]
            patch = patch[patch > 0.0]
            if patch.size:
                value = float(np.median(patch))
                if 0.1 < value < 8.0:
                    return value
        # Fallback: bigger blob -> closer object.
        value = self.focal * self.assumed_height / max(box_h, 1)
        return min(8.0, max(0.3, value))


def main(args=None):
    rclpy.init(args=args)
    node = CameraPerceptionNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
