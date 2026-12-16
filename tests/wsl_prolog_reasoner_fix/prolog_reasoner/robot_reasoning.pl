
% on_top_of(Obj, Surface): Obj was observed on top of Surface.
%   Fact asserted at runtime from the KB fluent "on".

% has_type(Obj, Type): Obj belongs to class Type (e.g. bowl, coke_can).
%   Fact asserted at runtime using the object name from perception.

% near_to(A, B): A was observed spatially near B (from nearTo).
%   Fact asserted at runtime from the KB fluent "nearTo".

% located_at(Entity, Place): where an entity currently is (from locatedAt).
%   Fact asserted at runtime from the KB fluent "locatedAt".

likely_found(Type, Location) :-
    on_top_of(Obj, Location),
    has_type(Obj, Type).

% suggested_location(Type, Location): location recommended by the T02
% learning node. The fact is asserted at runtime from /learned_decision.
suggested_location(Type, Location) :-
    learned_location(Type, Location).
