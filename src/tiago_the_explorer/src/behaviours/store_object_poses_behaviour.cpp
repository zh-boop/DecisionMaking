#include "tiago_the_explorer/behaviours/store_object_poses_behaviour.hpp"
#include <behaviortree_ros2/plugins.hpp>

StoreObjectPosesBehaviour::StoreObjectPosesBehaviour(const std::string& name, const NodeConfig& conf, const RosNodeParams& params)
: SyncActionNode(name, conf), node(params.nh)
{
    this->tf_buffer = std::make_unique<tf2_ros::Buffer>(this->node->get_clock());
    this->tf_listener = std::make_shared<tf2_ros::TransformListener>(*this->tf_buffer);
    this->tf_broadcaster = std::make_unique<tf2_ros::StaticTransformBroadcaster>(*this->node);
}

PortsList StoreObjectPosesBehaviour::providedPorts()
{
    return { InputPort<std::vector<tiago_the_explorer::msg::Object>>("visible_objects") };
}

NodeStatus StoreObjectPosesBehaviour::tick()
{
    std::vector<tiago_the_explorer::msg::Object> visible_objects;
    this->getInput("visible_objects", visible_objects);

    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Publish the object locations as transforms in the TF tree (with respect to the map frame).
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here

    // Use the robot's current pose as a proxy for each visible object,
    // since the robot cannot occupy the object's own location.
    // Do not publish anything if the robot pose is unavailable, since a
    // static transform is latched and an invalid (0,0) pose would persist.
    if (!this->get_current_robot_pose())
    {
        return NodeStatus::FAILURE;
    }

    const auto stamp = this->node->now();
    for (const auto& obj : visible_objects)
    {
        geometry_msgs::msg::TransformStamped t;
        t.header.stamp = stamp;
        t.header.frame_id = "map";
        t.child_frame_id = "object_" + obj.name;

        t.transform.translation.x = this->current_robot_pose.position.x;
        t.transform.translation.y = this->current_robot_pose.position.y;
        t.transform.translation.z = 0.0;
        t.transform.rotation = this->current_robot_pose.orientation;

        this->tf_broadcaster->sendTransform(t);
    }


    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    return NodeStatus::SUCCESS;
}

bool StoreObjectPosesBehaviour::get_current_robot_pose()
{
    try
    {
        this->transform_stamped = this->tf_buffer->lookupTransform("map", "base_link", tf2::TimePointZero);
        this->current_robot_pose.position.x = this->transform_stamped.transform.translation.x;
        this->current_robot_pose.position.y = this->transform_stamped.transform.translation.y;
        this->current_robot_pose.orientation = this->transform_stamped.transform.rotation;
        return true;
    }
    catch (const tf2::TransformException & ex)
    {
        RCLCPP_INFO( this->node->get_logger(), "Could not transform base_link to map: %s", ex.what());
        return false;
    }
}

CreateRosNodePlugin(StoreObjectPosesBehaviour, "StoreObjectPosesBehaviour");