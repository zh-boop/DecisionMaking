#include "world_symbolic_perception/behaviours/calculate_symbol_values_behaviour.hpp"
#include <behaviortree_ros2/plugins.hpp>

CalculateSymbolValuesBehaviour::CalculateSymbolValuesBehaviour(const std::string& name, const NodeConfig& conf, const RosNodeParams& params)
: SyncActionNode(name, conf), node(params.nh)
{}

PortsList CalculateSymbolValuesBehaviour::providedPorts()
{
    return { InputPort<std::vector<world_symbolic_perception::msg::Object>>("visible_objects"),
             OutputPort<std::vector<robot_swiss_knife_msgs::msg::Fluent>>("scene_symbols") };
}

NodeStatus CalculateSymbolValuesBehaviour::tick()
{
    std::vector<world_symbolic_perception::msg::Object> visible_objects;
    this->getInput("visible_objects", visible_objects);

    std::vector<robot_swiss_knife_msgs::msg::Fluent> scene_symbols;

    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Calculate the predicate values for all pairs of visible objects, and add all predicates that hold to scene_symbols
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here 
    for (size_t i = 0; i < visible_objects.size(); i++){
        for (size_t j = 0; j < visible_objects.size(); j++){
            if(i == j){
                continue;
            }

            robot_swiss_knife_msgs::msg::KnowledgeItem param;
            param.name = "Object";
            param.value = visible_objects[i].name;
            //check on
            if(SymbolLibrary::on(visible_objects[i], visible_objects[j], node)){
                robot_swiss_knife_msgs::msg::Fluent symbol;
                symbol.name = "on";
                symbol.params.push_back(param);
                symbol.value = visible_objects[j].name;
                scene_symbols.push_back(symbol);
            }//check leftof
            if(SymbolLibrary::leftOf(visible_objects[i], visible_objects[j], node)){
                robot_swiss_knife_msgs::msg::Fluent symbol;
                symbol.name = "leftOf";
                symbol.params.push_back(param);
                symbol.value = visible_objects[j].name;
                scene_symbols.push_back(symbol);
            }
            //check rightof
            if(SymbolLibrary::rightOf(visible_objects[i], visible_objects[j], node)){
                robot_swiss_knife_msgs::msg::Fluent symbol;
                symbol.name = "rightOf";
                symbol.params.push_back(param);
                symbol.value = visible_objects[j].name;
                scene_symbols.push_back(symbol);
            }

        }
    }


    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    if (scene_symbols.size() == 0)
    {
        return NodeStatus::FAILURE;
    }

    this->setOutput("scene_symbols", scene_symbols);
    return NodeStatus::SUCCESS;
}

CreateRosNodePlugin(CalculateSymbolValuesBehaviour, "CalculateSymbolValuesBehaviour");
