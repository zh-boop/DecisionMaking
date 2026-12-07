#ifndef SELECT_OBJECT_BEHAVIOUR_HPP
#define SELECT_OBJECT_BEHAVIOUR_HPP

#include <behaviortree_cpp/action_node.h>
#include <behaviortree_ros2/ros_node_params.hpp>
#include <rclcpp/rclcpp.hpp>
#include <tf2_ros/transform_listener.h>
#include <tf2_ros/buffer.h>
#include <tf2/exceptions.h>
#include <geometry_msgs/msg/pose_stamped.hpp>

#include <memory>
#include <string>
#include <vector>

using namespace BT;

class SelectObjectBehaviour : public SyncActionNode
{
public:
    SelectObjectBehaviour(const std::string& name, const NodeConfig& conf,
                          const RosNodeParams& params);
    static PortsList providedPorts();
    NodeStatus tick() override;

private:
    static std::vector<std::string> split(const std::string& s);

    rclcpp::Node::SharedPtr node;
    std::unique_ptr<tf2_ros::Buffer> tf_buffer;
    std::shared_ptr<tf2_ros::TransformListener> tf_listener;
    size_t next_index = 0;
};

#endif
