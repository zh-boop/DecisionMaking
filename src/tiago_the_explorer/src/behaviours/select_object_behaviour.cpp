#include "tiago_the_explorer/behaviours/select_object_behaviour.hpp"
#include <behaviortree_ros2/plugins.hpp>

using namespace std::chrono_literals;

SelectObjectBehaviour::SelectObjectBehaviour(const std::string& name,
                                             const NodeConfig& conf,
                                             const RosNodeParams& params)
: SyncActionNode(name, conf), node(params.nh)
{
    this->tf_buffer = std::make_unique<tf2_ros::Buffer>(this->node->get_clock());
    this->tf_listener = std::make_shared<tf2_ros::TransformListener>(*this->tf_buffer);
}

PortsList SelectObjectBehaviour::providedPorts()
{
    return { InputPort<std::string>("objects_to_find"),
            InputPort<std::string>("object_frame_prefix", std::string("object_"),
                                    "Prefix of stored object TF frames"),
            OutputPort<std::string>("selected_object"),
            OutputPort<geometry_msgs::msg::PoseStamped>("goal_pose") };

}



std::vector<std::string> SelectObjectBehaviour::split(const std::string& s)
{
    std::vector<std::string> out;
    size_t start = 0;
    while (start <= s.size())
    {
        size_t pos = s.find(';', start);
        if (pos == std::string::npos)
        {
            if (start < s.size()) out.push_back(s.substr(start));
            break;
        }
        if (pos > start) out.push_back(s.substr(start, pos - start));
        start = pos + 1;
    }
    return out;
}

NodeStatus SelectObjectBehaviour::tick()
{
    std::string objects_str, prefix;
    this->getInput("objects_to_find", objects_str);
    this->getInput("object_frame_prefix", prefix);

    auto objects = split(objects_str);
    if (objects.empty()) return NodeStatus::FAILURE;

    // Round-robin over the target objects; skip those without a stored frame.
    for (size_t k = 0; k < objects.size(); ++k)
    {
        size_t idx = (this->next_index + k) % objects.size();
        std::string frame = prefix + objects[idx];

        try
        {
            auto t = this->tf_buffer->lookupTransform(
                "map", frame, tf2::TimePointZero, 200ms);

            geometry_msgs::msg::PoseStamped goal;
            goal.header.stamp = this->node->now();
            goal.header.frame_id = "map";
            goal.pose.position.x = t.transform.translation.x;
            goal.pose.position.y = t.transform.translation.y;
            goal.pose.position.z = 0.0;
            // Use a neutral orientation so Nav2 does not force the robot to
            // match the arbitrary heading stored with the object frame.
            goal.pose.orientation.x = 0.0;
            goal.pose.orientation.y = 0.0;
            goal.pose.orientation.z = 0.0;
            goal.pose.orientation.w = 1.0;


            this->next_index = (idx + 1) % objects.size();
            this->setOutput("selected_object", objects[idx]);
            this->setOutput("goal_pose", goal);

            RCLCPP_INFO(this->node->get_logger(), "Patrol target: %s", objects[idx].c_str());
            return NodeStatus::SUCCESS;
        }
        catch (const tf2::TransformException&)
        {
            continue;
        }
    }
    return NodeStatus::FAILURE;
}

CreateRosNodePlugin(SelectObjectBehaviour, "SelectObjectBehaviour");
