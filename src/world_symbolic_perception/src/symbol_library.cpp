#include "world_symbolic_perception/symbol_library.hpp"

std::vector<std::string> symbol_names = {"on", "leftOf", "rightOf"};

bool SymbolLibrary::on(world_symbolic_perception::msg::Object obj1, world_symbolic_perception::msg::Object obj2, rclcpp::Node::SharedPtr)
{
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Implement the on predicate
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here
    const auto& a = obj1.bbox;
    const auto& b = obj2.bbox;

    //height difference
    double dz = ((a.center.position.z - a.size.z/2.0) - (b.center.position.z + b.size.z/2.0));
    bool z_close = std::abs(dz) < 0.1;

    double dx = a.center.position.x - b.center.position.x;
    double dy = a.center.position.y - b.center.position.y;

    //check overlap
    bool x_overlap = std::abs(dx) < (a.size.x + b.size.x) / 2.0;
    bool y_overlap = std::abs(dy) < (a.size.y + b.size.y) / 2.0;
    return z_close && x_overlap && y_overlap;
    ////////////////////////////////////////////////////////////////////////// /////////////////////////////////////////////////
}

bool SymbolLibrary::leftOf(world_symbolic_perception::msg::Object obj1, world_symbolic_perception::msg::Object obj2, rclcpp::Node::SharedPtr)
{
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Implement the leftOf predicate
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here
    double a_min = obj1.bbox.center.position.y - obj1.bbox.size.y / 2.0;
    double b_max = obj2.bbox.center.position.y + obj2.bbox.size.y / 2.0;
    if(a_min > b_max){
        return true;
    }
    else{
        return false;
    }
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
}

bool SymbolLibrary::rightOf(world_symbolic_perception::msg::Object obj1, world_symbolic_perception::msg::Object obj2, rclcpp::Node::SharedPtr)
{
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
    // TODO: Implement the rightOf predicate
    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////

    // Add your code here
    double a_max = obj1.bbox.center.position.y + obj1.bbox.size.y / 2.0;
    double b_min = obj2.bbox.center.position.y - obj2.bbox.size.y / 2.0;
    if(b_min > a_max){
        return true;
    }
    else{
        return false;
    }

    ///////////////////////////////////////////////////////////////////////////////////////////////////////////////////////////
}
