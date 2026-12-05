import pytest
from fastapi.testclient import TestClient
import sys
import os

# Ajustar path para importar app
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app.main import app

client = TestClient(app)

def test_get_personas():
    response = client.get("/api/personas")
    assert response.status_code == 200
    assert isinstance(response.json(), list)

def test_get_persona_not_found():
    response = client.get("/api/personas/nonexistent")
    assert response.status_code == 404
