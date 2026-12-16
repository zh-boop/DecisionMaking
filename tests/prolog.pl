
% on_top_of(Obj, Surface): Obj is on top of Surface (from onTopOf)
on_top_of(bowl_1, big_table).
on_top_of(coke_can_1, cafe_table).

% near_to(A, B): A is spatially near B (from nearTo)
near_to(bowl_1, coke_can_1).

% has_type(Obj, Type): Obj belongs to class Type (from hasType)
% With hierarchy inheritance: a Bowl is also a Vessel, and an Item.
has_type(bowl_1, bowl).
has_type(bowl_1, vessel).
has_type(bowl_1, item).
has_type(coke_can_1, coke_can).
has_type(coke_can_1, beverage).
has_type(coke_can_1, item).

has_type(big_table, big_table).
has_type(big_table, table).
has_type(big_table, furniture).

% located_at(Entity, Place): where an entity currently is (from locatedAt)
located_at(robot, big_table).

% likely_found(Type, Location):
%   If an object of Type was observed on a Location, then objects of
%   that Type are likely to be found at that Location.
likely_found(Type, Location) :-
    on_top_of(Obj, Location),
    has_type(Obj, Type).