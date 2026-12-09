"""Data schemas for the figure tools (0007 L3 PR D): plain dicts the model output is checked on.

They import nothing, so the application layer can use FIGURE_SCHEMA without the drawing libraries.
"""

PLAN_KINDS = {  # kind: (label in the legend, fill colour, DXF layer, ACI colour)
    "building": ("Bino", "#d9d9d9", "BINO", 8),
    "green": ("Yashil zona", "#8fd18f", "YASHIL", 3),
    "parking": ("Avtoturargoh", "#b3b3b3", "TURARGOH", 9),
    "plaza": ("Maydon", "#f3e3b5", "MAYDON", 2),
    "water": ("Suv", "#9ecae1", "SUV", 5),
    "sport": ("Sport maydoni", "#f4a582", "SPORT", 30),
    "other": ("Boshqa", "#efefef", "BOSHQA", 7),
}


PLAN_ROADS = {  # kind: (legend, colour, edge layer, ACI)
    "road": ("Avtomobil yo'li", "#6e6e6e", "YOL", 251),
    "fire": ("Yong'in yo'li", "#9a9a9a", "YONGIN_YOLI", 1),
    "path": ("Piyoda yo'lagi", "#d8b98a", "TROTUAR", 42),
}


XY_POINTS = {"type": "array", "items": {"type": "array", "items": {"type": "number"}}}


PLAN_SCHEMA = {
    "type": "object",
    "required": ["boundary", "items", "roads"],
    "properties": {
        "boundary": XY_POINTS,
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "label", "points", "cx", "cy", "r"],
                "properties": {
                    "kind": {"type": "string", "enum": list(PLAN_KINDS)},
                    "label": {"type": "string"},
                    "points": XY_POINTS,
                    "cx": {"type": "number"},
                    "cy": {"type": "number"},
                    "r": {"type": "number"},
                },
            },
        },
        "roads": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "width", "points", "label"],
                "properties": {
                    "kind": {"type": "string", "enum": list(PLAN_ROADS)},
                    "width": {"type": "number"},
                    "points": XY_POINTS,
                    "label": {"type": "string"},
                },
            },
        },
    },
}


SCHEME_NODE = {
    "type": "object",
    "required": ["top", "big", "sub", "role"],
    "properties": {
        "top": {"type": "string"},
        "big": {"type": "string"},
        "sub": {"type": "string"},
        "role": {"type": "string"},
    },
}


SCHEME_SCHEMA = {
    "type": "object",
    "required": ["kind", "rows", "nodes", "sets", "line"],
    "properties": {
        "kind": {"type": "string"},
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["nodes", "arrows", "note", "fan"],
                "properties": {
                    "nodes": {"type": "array", "items": SCHEME_NODE},
                    "arrows": {"type": "array", "items": {"type": "string"}},
                    "note": {"type": "string"},
                    "fan": {"type": "boolean"},
                },
            },
        },
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "parent", "label", "edge", "role"],
                "properties": {
                    "id": {"type": "string"},
                    "parent": {"type": "string"},
                    "label": {"type": "string"},
                    "edge": {"type": "string"},
                    "role": {"type": "string"},
                },
            },
        },
        "sets": {
            "type": "object",
            "required": ["names", "regions"],
            "properties": {
                "names": {"type": "array", "items": {"type": "string"}},
                "regions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["in", "text"],
                        "properties": {"in": {"type": "string"}, "text": {"type": "string"}},
                    },
                },
            },
        },
        "line": {
            "type": "object",
            "required": ["x_min", "x_max", "ticks", "points", "spans"],
            "properties": {
                "x_min": {"type": "number"},
                "x_max": {"type": "number"},
                "ticks": {"type": "array", "items": {"type": "number"}},
                "points": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["x", "label", "open"],
                        "properties": {
                            "x": {"type": "number"},
                            "label": {"type": "string"},
                            "open": {"type": "boolean"},
                        },
                    },
                },
                "spans": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["a", "b", "a_inf", "b_inf", "open_a", "open_b", "label"],
                        "properties": {
                            "a": {"type": "number"},
                            "b": {"type": "number"},
                            "a_inf": {"type": "boolean"},
                            "b_inf": {"type": "boolean"},
                            "open_a": {"type": "boolean"},
                            "open_b": {"type": "boolean"},
                            "label": {"type": "string"},
                        },
                    },
                },
            },
        },
        # optional, so the specs of the other kinds stay as they were
        "vessels": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["label", "amount", "role", "adds", "gas"],
                "properties": {
                    "label": {"type": "string"},
                    "amount": {"type": "string"},
                    "role": {"type": "string"},
                    "adds": {"type": "string"},
                    "gas": {"type": "string"},
                },
            },
        },
    },
}


GRAPH_SCHEMA = {
    "type": "object",
    "required": [
        "functions",
        "curves",
        "x_min",
        "x_max",
        "y_min",
        "y_max",
        "equal",
        "marks",
        "lines",
        "fills",
    ],
    "properties": {
        "curves": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "kind",
                    "x_expr",
                    "y_expr",
                    "r_expr",
                    "t_min",
                    "t_max",
                    "label",
                    "dashed",
                    "fill",
                ],
                "properties": {
                    "kind": {"type": "string", "enum": ["parametric", "polar"]},
                    "x_expr": {"type": "string"},
                    "y_expr": {"type": "string"},
                    "r_expr": {"type": "string"},
                    "t_min": {"type": "number"},
                    "t_max": {"type": "number"},
                    "label": {"type": "string"},
                    "dashed": {"type": "boolean"},
                    "fill": {"type": "boolean"},
                },
            },
        },
        "functions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["expr", "label", "x_min", "x_max", "dashed"],
                "properties": {
                    "expr": {"type": "string"},
                    "label": {"type": "string"},
                    "x_min": {"type": "number"},
                    "x_max": {"type": "number"},
                    "dashed": {"type": "boolean"},
                },
            },
        },
        "x_min": {"type": "number"},
        "x_max": {"type": "number"},
        "y_min": {"type": "number"},
        "y_max": {"type": "number"},
        "equal": {"type": "boolean"},
        "marks": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["x", "y", "label", "open"],
                "properties": {
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "label": {"type": "string"},
                    "open": {"type": "boolean"},
                },
            },
        },
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["axis", "value", "label"],
                "properties": {
                    "axis": {"type": "string", "enum": ["x", "y"]},
                    "value": {"type": "number"},
                    "label": {"type": "string"},
                },
            },
        },
        "fills": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["function", "to_function", "x_from", "x_to"],
                "properties": {
                    "function": {"type": "integer"},
                    "to_function": {"type": "integer"},
                    "x_from": {"type": "number"},
                    "x_to": {"type": "number"},
                },
            },
        },
    },
}


FLOW_SCHEMA = {
    "type": "object",
    "required": ["sections", "durations", "workers"],
    "properties": {
        "sections": {"type": "array", "items": {"type": "string"}},
        "durations": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
        "workers": {"type": "array", "items": {"type": "number"}},
    },
}


FIGURE_SCHEMA = {
    "type": "object",
    "required": [
        "needed",
        "title",
        "points",
        "segments",
        "circles",
        "faces",
        "surfaces",
        "angles",
        "graph",
        "flow",
        "plan",
        "scheme",
        "source_image",
        "source_points",
    ],
    "properties": {
        "needed": {"type": "boolean"},
        "title": {"type": "string"},
        "points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "x", "y", "z", "show"],
                "properties": {
                    "name": {"type": "string"},
                    "x": {"type": "number"},
                    "y": {"type": "number"},
                    "z": {"type": "number"},
                    "show": {"type": "boolean"},
                },
            },
        },
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["a", "b", "dashed", "arrow", "label"],
                "properties": {
                    "a": {"type": "string"},
                    "b": {"type": "string"},
                    "dashed": {"type": "boolean"},
                    "arrow": {"type": "boolean"},
                    "label": {"type": "string"},
                },
            },
        },
        "circles": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["center", "radius", "normal", "dashed", "sphere"],
                "properties": {
                    "center": {"type": "string"},
                    "radius": {"type": "number"},
                    "normal": {"type": "array", "items": {"type": "number"}},
                    "dashed": {"type": "boolean"},
                    "sphere": {"type": "boolean"},
                },
            },
        },
        "faces": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
        "surfaces": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["from", "to"],
                "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
            },
        },
        "angles": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["at", "from", "to", "label", "right"],
                "properties": {
                    "at": {"type": "string"},
                    "from": {"type": "string"},
                    "to": {"type": "string"},
                    "label": {"type": "string"},
                    "right": {"type": "boolean"},
                },
            },
        },
        "graph": GRAPH_SCHEMA,
        "flow": FLOW_SCHEMA,
        "plan": PLAN_SCHEMA,
        "scheme": SCHEME_SCHEMA,
        "source_image": {"type": "integer"},
        "source_points": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "u", "v"],
                "properties": {
                    "name": {"type": "string"},
                    "u": {"type": "number"},
                    "v": {"type": "number"},
                },
            },
        },
    },
}
