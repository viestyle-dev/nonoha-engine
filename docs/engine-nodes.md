# Engine-side nodes: what they are given when they are made

Most nodes only know their ports. A few nodes of the engine work on something
the engine owns:

| Node | Works on | Is given |
| --- | --- | --- |
| `GraphControl` (`nodes/flow_nodes.py`) | the flow: its state, its graphs' definitions, start and stop | `flow: NodeFlow` |
| `DataFileWrite`, `DataFileRead` (`nodes/data_nodes.py`) | the data folder of the node's graph | `data_storage_of: DataStorageOf` |

The rule: **the engine hands such a node what it works on when it makes the
node.** The node does not walk up from its graph to find it.

## Why (the shape before, and what happened with it)

Before, a node found the engine's objects through core's base classes and then
by the name of an attribute:

- `GraphControlNode` took `self.parent_graph.parent_flow` in `activate` and
  kept it only when `hasattr` found a `put_graph_definition` on it.
- The data file nodes read `data_storage` from `self.parent_graph` with
  `getattr` and a default of `None`.

```mermaid
classDiagram
    direction LR
    class BaseNode {
        +parent_graph: BaseNodeGraph or None
    }
    class BaseNodeGraph {
        +parent_flow: BaseNodeFlow or None
    }
    class BaseNodeFlow
    class NodeFlow {
        +status()
        +graph_definition(name)
        +put_graph_definition(name, definition)
        +start_graph(name)
        +stop_graph(name)
    }
    class NodeGraph {
        +data_storage: DataStorage or None
    }
    class GraphControlNode {
        -_flow: not typed, found in activate
        -_node_flow() asks for put_graph_definition by name
    }
    class _DataFileNode {
        -_target() asks for data_storage by name
    }
    BaseNode <|-- GraphControlNode
    BaseNode <|-- _DataFileNode
    BaseNodeFlow <|-- NodeFlow
    BaseNodeGraph <|-- NodeGraph
    BaseNode --> BaseNodeGraph : parent_graph
    BaseNodeGraph --> BaseNodeFlow : parent_flow
    GraphControlNode ..> NodeFlow : by the name of a method
    _DataFileNode ..> NodeGraph : by the name of an attribute
```

What this did:

- **The type checker saw nothing.** `parent_flow` is a `BaseNodeFlow` (core).
  It has no `status()`, no `put_graph_definition()`. pyright (standard)
  reported 13 errors in `flow_nodes.py`, one for each use, and could not tell
  a real mistake from these. Core cannot name the engine's flow: core does not
  know the engine.
- **A wrong registration was found late, or not at all.** A `GraphControl`
  registered where there is no engine flow was made without an error and then
  answered every request with 409. Nothing said so when it was registered.
- **A renamed method would switch the node off silently.** The question
  "has the flow a `put_graph_definition`?" turns false, and the node behaves
  as if there were no flow.
- **The property setter read the type of a default value at run time**
  (`type(desc["default_value"])(value)`), so the checker did not know that
  `folder` is a text (7 errors in `data_nodes.py`).

## The shape now

```mermaid
classDiagram
    direction LR
    class NodeFlow {
        -_stopping: dict of name to NodeGraph
        +data_storage_of(graph) DataStorage or None
        +status()
        +put_graph_definition(name, definition)
    }
    class GraphControlNode {
        -_flow: NodeFlow
        +GraphControlNode(name, flow)
    }
    class _DataFileNode {
        -_data_storage_of: DataStorageOf
        -_set_own_properties(properties)
    }
    class DataFileWriteNode {
        +DataFileWriteNode(name, data_storage_of)
    }
    class DataFileReadNode {
        +DataFileReadNode(name, data_storage_of)
    }
    class DataStorageOf {
        <<callable>>
        (graph: BaseNodeGraph) DataStorage or None
    }
    class NodeRegistry {
        +register_node(type_name, factory)
    }
    _DataFileNode <|-- DataFileWriteNode
    _DataFileNode <|-- DataFileReadNode
    GraphControlNode --> NodeFlow : given when made
    _DataFileNode --> DataStorageOf : given when made
    NodeFlow ..|> DataStorageOf : data_storage_of
    NodeRegistry ..> GraphControlNode : factory that holds the flow
    NodeRegistry ..> _DataFileNode : factory that holds data_storage_of
```

- `GraphControlNode(name, flow)` keeps `self._flow: NodeFlow`. It is the same
  flow for as long as the node lives. Whether the node runs is told by
  `self._loop` (set in `activate`, cleared in `finalize`), not by the flow
  being there.
- `DataFileWriteNode(name, data_storage_of)` and `DataFileReadNode(name,
  data_storage_of)` keep a function of the type
  `DataStorageOf = Callable[[BaseNodeGraph], DataStorage | None]`. The data
  nodes do not know `NodeFlow`; the engine passes `node_flow.data_storage_of`.
- `NodeRegistry.register_node(type_name, factory)` is unchanged (core is
  unchanged). The factory still takes the node's name only; the flow is held
  by the factory:

  ```python
  node_registry.register_node("GraphControl", lambda name: flow_nodes.GraphControlNode(name, node_flow))
  ```

- `_register_all_nodes(node_registry, node_flow, plugin_host, runtime_config,
  plugins_path)` takes the flow. `catalog` makes a flow that loads nothing, so
  the catalog lists these nodes too.
- Each property is set with its own type (`folder` and `mode`: text,
  `max_bytes`: integer). A subclass sets its own properties in
  `_set_own_properties`.

In a language with static types, this is a reference member that the
constructor takes (`NodeFlow& flow_`) and a factory that captures the flow.
The shape before has no such form: it is reflection.

### `NodeFlow.data_storage_of(graph)`

Answers the data folder of `graph` while it is one of this flow's graphs,
**running or ending**, and `None` for any other graph (one still being built,
one of another flow, one without a folder).

A node may write while its graph ends: nodes are finalized after the graph has
been taken out of the flow, and a node may send a last value then. So the flow
keeps the graphs it is ending as `_stopping: dict[str, NodeGraph]` (it was a
set of names) and answers for them too.
`tests/test_flow_and_data_nodes.py::test_a_text_sent_while_the_graph_ends_is_written`
holds this, for a stop and for a replaced definition.

### What happens when a node is put in the wrong place

| When | Before | Now |
| --- | --- | --- |
| Type check: the class registered without a flow, or made with the name only | no error | error |
| Made or registered without a flow | made | `TypeError: ... missing 1 required positional argument` |
| File request in a graph that is not one of the flow's | `error`: "the graph has no data folder" | the same text |

### Removed

- `NodeFactory` in `nonoha_engine/node_flow/node_flow.py`: a class nothing
  used. (`nonoha_core.node_registry.NodeFactory`, the type of a factory, is
  another thing and stays.)
- `GraphControlNode._node_flow()` and the `None` state of `_flow`.

## Adding an engine-side node

1. Give the constructor what the node works on, with its type
   (`def __init__(self, name: str, flow: NodeFlow)`), after `name`.
2. Register it in `_register_all_nodes()` with a function that holds it.
3. Hand over the narrowest thing that does the work: a function such as
   `data_storage_of` when the node needs one answer, the flow when it drives
   the flow.
4. Do not reach for it through `parent_graph` / `parent_flow`, and do not use
   `hasattr`, `getattr` with a name, or an `isinstance` that goes down from a
   core base class to an engine class.

Plugin nodes are made the same way as before: a plugin registers a class or a
function that takes the name.
