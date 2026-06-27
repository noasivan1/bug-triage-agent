# Builds and compiles the graph.
# preprocess -> classify -> router -> (request_info | escalate_human | auto_assign) -> END

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from nodes import (
    TriageState,
    auto_assign,
    classify,
    escalate_human,
    preprocess,
    request_info,
    route_decision,
    router,
)


def build_graph():
    g = StateGraph(TriageState)

    g.add_node("preprocess", preprocess)
    g.add_node("classify", classify)
    g.add_node("router", router)
    g.add_node("request_info", request_info)
    g.add_node("auto_assign", auto_assign)
    g.add_node("escalate_human", escalate_human)

    # straight line up to the router
    g.add_edge(START, "preprocess")
    g.add_edge("preprocess", "classify")
    g.add_edge("classify", "router")

    # the conditional edges: route_decision returns one of these keys
    g.add_conditional_edges(
        "router",
        route_decision,
        {
            "request_info": "request_info",
            "escalate_human": "escalate_human",
            "auto_assign": "auto_assign",
        },
    )

    g.add_edge("request_info", END)
    g.add_edge("auto_assign", END)
    g.add_edge("escalate_human", END)

    # MemorySaver checkpointer is what lets the escalate_human interrupt
    # pause and then resume later
    return g.compile(checkpointer=MemorySaver())
