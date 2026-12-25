# -*- coding: utf-8 -*-
"""Tests for WebSocket endpoints (/api/v1/ws)."""
import pytest
from starlette.websockets import WebSocketDisconnect


class TestAnalysisWebSocket:
    """WS /api/v1/ws/analysis/{contract_id}"""

    def test_connect_invalid_token(self, client):
        """No auth message within timeout → error."""
        with client.websocket_connect(
            "/api/v1/ws/analysis/fake-contract"
        ) as ws:
            # Send invalid auth message
            ws.send_text('{"type": "auth", "token": "invalid.token"}')
            data = ws.receive_json()
            assert data["type"] == "error"
            assert "Authentication failed" in data["message"]

    def test_connect_valid_token_contract_not_found(self, client, auth_headers):
        """Valid token but contract doesn't exist → close 1008."""
        token = auth_headers['Authorization'].split(' ', 1)[1]
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect('/api/v1/ws/analysis/nonexistent-id') as ws:
                ws.send_json({'type': 'auth', 'token': token})
                ws.receive_json()
        assert error.value.code == 1008
        assert error.value.reason == 'Contract not found'


class TestNotificationsWebSocket:
    """WS /api/v1/ws/notifications"""

    def test_connect_invalid_token(self, client):
        """Invalid auth message → error."""
        with client.websocket_connect(
            "/api/v1/ws/notifications"
        ) as ws:
            ws.send_text('{"type": "auth", "token": "bad-token"}')
            data = ws.receive_json()
            assert data["type"] == "error"
            assert "Authentication failed" in data["message"]

    def test_connect_valid_token(self, client, auth_headers, test_user):
        """Valid token → receive 'connected' message."""
        token = auth_headers['Authorization'].split(' ', 1)[1]
        with client.websocket_connect('/api/v1/ws/notifications') as ws:
            ws.send_json({'type': 'auth', 'token': token})
            data = ws.receive_json()
            assert data['type'] == 'connected'
            assert data['user_id'] == test_user.id
