"""Uploading one file to a graph's data folder (PUT .../data/{file_path}, multipart).

The route takes the form's "file" field only when it is an uploaded file: a text
field of the same name, or no field, is refused with 400 and writes nothing.
"""

import asyncio
import json
import pathlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nonoha_core.node_registry import NodeRegistry

from nonoha_engine.node_flow.node_flow import NodeFlow
from nonoha_engine.node_flow.router import generate_router

GRAPH = {"properties": {}, "nodes": {}, "inputs": {}, "outputs": {}, "edges": []}
URL = "/node-flow/graphs/main/data/reports/a.txt"


@pytest.fixture
def served(tmp_path):
    vnf = tmp_path / "default.vnf"
    graph_dir = vnf / "graphs" / "main.vng"
    (graph_dir / "data").mkdir(parents=True)
    (graph_dir / "graph.json").write_text(json.dumps(GRAPH), encoding="utf-8")
    (vnf / "flow.json").write_text(json.dumps({"graphs": ["main"]}), encoding="utf-8")
    node_flow = NodeFlow(NodeRegistry())
    asyncio.run(node_flow.load_node_flow_from_path(vnf))
    app = FastAPI()
    app.include_router(generate_router(node_flow))
    with TestClient(app) as client:
        yield client, graph_dir / "data"


def test_an_uploaded_file_is_written(served):
    client, data = served
    response = client.put(URL, files={"file": ("a.txt", b"hello")})
    assert response.status_code == 201, response.text
    assert (data / "reports" / "a.txt").read_bytes() == b"hello"
    response = client.put(URL, params={"overwrite": "true"}, files={"file": ("a.txt", b"again")})
    assert response.status_code == 200, response.text
    assert (data / "reports" / "a.txt").read_bytes() == b"again"


@pytest.mark.parametrize("form", [{"file": "not a file"}, {"other": "x"}], ids=["text field", "no field"])
def test_a_form_without_an_uploaded_file_is_refused(served, form):
    client, data = served
    response = client.put(URL, data=form)
    assert response.status_code == 400, response.text
    assert not pathlib.Path(data / "reports" / "a.txt").exists()
